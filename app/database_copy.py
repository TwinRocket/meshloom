"""The copy of the database taken before the first migration, and the two refusals.

Migrations are one way: an older release that opens a migrated database does not
refuse it and misreads what changed. So ``Database.connect`` calls
``prepare_for_migrations()`` before it opens the database for writing:

- **Schema newer than the code**: ``SchemaTooNewError``, nothing touched.
- **Pending migrations on a populated database**: a consistent copy beside it
  (SQLite backup API, ``secrets.key`` included when there is one).
- **Copy impossible** (no disk space, I/O error): ``CopyFailedError``, the start is
  refused and the database stays as it was. A refused start is fixed by freeing
  space; a migrated database without a copy has no way back.

The file names are a contract with the return to stable in ``install.sh``::

    <db>.schema<source schema>.before-<version doing the upgrade>.db
    <db>.schema<source schema>.before-<version doing the upgrade>.secrets.key

A database does not record the release that last wrote it, so the source is named
by its schema: a release reads the copy when its highest migration is at least
that number (87 for 4.18.0 to 4.18.2, 95 for 4.18.3; 4.x never refuses a newer schema).

Three copies stay, four when in doubt, the new one included:

- the one with the lowest source schema, the way back to the oldest release;
- the one taken when leaving the last final release, the way back for a host that
  follows release candidates: the lowest of those the candidates of this X.Y.Z made;
- the next lowest one a candidate made, or taken at the recorded schema, since the last
  final release on record. It is nearly always the previous one. It differs when a line
  of candidates had no final, or when the record is missing or too low;
- the new one.

The others are removed before a new copy is written, only once the disk check passed. A
copy with the same source schema is superseded: the database still at that schema is
the fresher of the two.

``<db>.last-final-schema`` is that record. Only a final release writes it, once its
migrations ran, so what was taken when leaving the previous one stays until then. The
releases before 5.2 write none, so a final that finds no usable record first records the
schema it copied: the last final left it, and its copy must stay if the migrations never
finish. Unless a candidate of 5.2 or later made a copy at a lower schema: no final finished
since, or it would have left a record, so that copy is the way back. A candidate of 5.0 or
5.1 proves nothing: one of their finals may have run since. A record above the database's schema means an older
database was put back: it is removed, or it would look right again once the migrations
went past it. With no record every candidate's copy counts: a doubt keeps one more copy,
within the limit of four. An ``:edge`` build carries the version of the last release, so
it counts as that release.

A marker file (``<db>.migration-in-progress``, naming the copy) stays for the length
of the migrations. A start that finds it with the database past that copy's schema
continues an interrupted run: the database is partly migrated, the copy already
taken is the good one, and none is taken. At the copy's schema, the marker's second
line, read from the copy itself, tells the two other cases apart: a hash of each table
up to ``FINGERPRINT_MAX_ROWS`` rows (settings, contacts, channels, accounts, fanouts), the
highest rowid of the larger ones (a hash of everything takes tens of seconds on a Pi).
Unchanged: the first migration failed, and a service manager is restarting us every few
seconds, so a large database must not be rewritten each time: no copy, and the copy
stays free of the tables ``SCHEMA_TABLES`` added since. Changed, or anything wrong with
the check, or below that schema: an older database was put back and used, the live one
is the fresher, and the copy is made again under the same name. A row only updated in a
large table does not count as a change.

A first start on a new database leaves ``fresh`` in the marker: if it is interrupted
there is nothing to protect, and the next start takes no copy, as long as the tables of
``USER_DATA_TABLES`` read empty. Anything else is a real database put there.

``<db>.copy-in-progress.lock`` keeps a second process off the temporary file (where
``flock`` exists: not Windows). That second process is refused, not made to wait.
Under that lock, what an interrupted copy left (``<db>.copy-in-progress`` and its
``-journal``, ``-wal``, ``-shm``, ``.key``) is removed before the disk check, so it never
counts against the free space.

Copies are ``0600``, and carry every secret of the database, unscrubbed. The full
backup is built from database sections and never reads the data folder; the Home
Assistant add-on excludes them through ``backup_exclude`` (``meshloom/config.yaml``).
"""

import errno
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

logger = logging.getLogger(__name__)

MIB = 1024 * 1024
# On top of the copy, room for the migrations themselves to run.
MIN_HEADROOM_BYTES = 64 * MIB
HEADROOM_DIVISOR = 4
_BACKUP_STEP_PAGES = 16384
_FRESH_MARKER = "fresh"
_FINAL_VERSION = re.compile(r"\d+\.\d+\.\d+")
_FIRST_RECORDING_RELEASE = (5, 2, 0)
FINGERPRINT_MAX_ROWS = 20_000
USER_DATA_TABLES = ("messages", "raw_packets", "contacts", "fanout_configs", "users", "plugins")
DOCS_URL = "https://meshloom.app/en/docs/deep/install-paths/#going-back-to-an-older-version"
# The size rule and "If the copy fails": what a refused copy needs.
COPY_DOCS_URL = "https://meshloom.app/en/docs/deep/install-paths/#the-copy-made-before-an-upgrade"
_TEMPORARY_SUFFIXES = ("", "-wal", "-shm", "-journal", ".key")


class StartupRefused(RuntimeError):
    """A start refused on purpose. The message is the whole story: no traceback."""


class SchemaTooNewError(StartupRefused):
    """The database was migrated by a newer release than this one."""


class CopyFailedError(StartupRefused):
    """The copy before the migrations could not be made."""


@dataclass(frozen=True)
class DatabaseCopy:
    path: Path
    source_schema: int
    mtime: float
    made_by: str


def copy_name(db_name: str, source_schema: int, version: str) -> str:
    safe_version = re.sub(r"[^0-9A-Za-z.+-]", "_", version) or "unknown"
    return f"{db_name}.schema{source_schema}.before-{safe_version}.db"


def key_copy_path(copy: Path) -> Path:
    return copy.with_name(copy.name.removesuffix(".db") + ".secrets.key")


def marker_path(db_path: Path) -> Path:
    return db_path.with_name(f"{db_path.name}.migration-in-progress")


def last_final_path(db_path: Path) -> Path:
    return db_path.with_name(f"{db_path.name}.last-final-schema")


def _temporary_path(db_path: Path) -> Path:
    return db_path.with_name(f"{db_path.name}.copy-in-progress")


def list_copies(db_path: Path) -> list[DatabaseCopy]:
    """The finished copies beside ``db_path``, in no particular order."""
    pattern = re.compile(re.escape(db_path.name) + r"\.schema(\d+)\.before-(.+)\.db")
    copies = []
    try:
        entries = list(os.scandir(db_path.parent))
    except OSError:
        return []
    for entry in entries:
        match = pattern.fullmatch(entry.name)
        if match is None or entry.is_symlink() or not entry.is_file():
            continue
        copies.append(
            DatabaseCopy(Path(entry.path), int(match[1]), entry.stat().st_mtime, match[2])
        )
    return copies


def _remove_copy(copy: Path) -> None:
    for path in (copy, key_copy_path(copy)):
        path.unlink(missing_ok=True)


def _remove_temporary(temporary: Path) -> None:
    for suffix in _TEMPORARY_SUFFIXES:
        temporary.with_name(temporary.name + suffix).unlink(missing_ok=True)


def _remove_leftover_temporary(db_path: Path) -> Path | None:
    """Remove what an interrupted copy left (power cut, kill), before the disk check.

    Called under ``_copy_lock``, so no other process is writing it. Returns the
    temporary's path when something could not be removed, for the refusal to name.
    """
    temporary = _temporary_path(db_path)
    leftover = []
    for suffix in _TEMPORARY_SUFFIXES:
        path = temporary.with_name(temporary.name + suffix)
        try:
            leftover.append((path, path.stat().st_size))
        except OSError:
            continue
    if not leftover:
        return None
    logger.info(
        "Removing %s, left by an interrupted copy (%d MB)",
        temporary.name,
        sum(size for _path, size in leftover) // MIB,
    )
    try:
        for path, _size in leftover:
            path.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("The leftover %s could not be removed: %s", temporary.name, exc)
        return temporary
    return None


def _start_again_hint() -> str:
    """How to start again once fixed: systemd stops restarting after StartLimitBurst."""
    under_systemd = bool(os.environ.get("INVOCATION_ID"))
    if not under_systemd:
        try:
            from app.services.install_kind import detect_install_kind

            under_systemd = detect_install_kind()[0] == "package"
        except Exception:  # noqa: BLE001 - a hint never stops the refusal
            under_systemd = False
    if not under_systemd:
        return "start again"
    return (
        "start again (as a service: sudo systemctl reset-failed meshloom && "
        "sudo systemctl start meshloom)"
    )


def _lowest(copies: list[DatabaseCopy]) -> DatabaseCopy | None:
    """The lowest source schema, freshest among equals."""
    return min(copies, key=lambda c: (c.source_schema, -c.mtime), default=None)


def _recorded_last_final(db_path: Path) -> int | None:
    try:
        return int(last_final_path(db_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _candidate_copies(copies: list[DatabaseCopy], source_schema: int) -> list[DatabaseCopy]:
    """Those release candidates made, up to the database's schema.

    Above it: from before an older database was put back.
    """
    return [
        c
        for c in copies
        if c.source_schema <= source_schema and not _FINAL_VERSION.fullmatch(c.made_by)
    ]


def _left_by_the_last_final(copies: list[DatabaseCopy], source_schema: int) -> bool:
    """With no record: the last final release left this schema, not a candidate.

    A copy at this very schema is superseded by the new one and does not count, nor does
    one made by a candidate older than the record (module doc).
    """
    for copy in _candidate_copies(copies, source_schema - 1):
        line = _FINAL_VERSION.match(copy.made_by)
        if line is None or tuple(map(int, line[0].split("."))) >= _FIRST_RECORDING_RELEASE:
            return False
    return True


def _protected_copies(
    copies: list[DatabaseCopy], source_schema: int, version: str, recorded: int | None
) -> list[DatabaseCopy]:
    """The copies retention keeps beside the new one, three at most (module doc)."""
    oldest = _lowest(copies)
    by_candidates = _candidate_copies(copies, source_schema)
    line = _FINAL_VERSION.match(version)
    entering_line = _lowest(
        [c for c in by_candidates if line and re.match(re.escape(line[0]) + r"[^0-9]", c.made_by)]
    )
    since_final = _lowest(
        [
            c
            for c in copies
            if c != oldest
            and (c.source_schema == recorded or c in by_candidates)
            and c.source_schema >= (recorded or 0)
        ]
    )
    return [c for c in copies if c in (oldest, entering_line, since_final)]


def _record_last_final(db_path: Path, schema: int) -> None:
    """Best effort: without it, the names of the copies decide which ones stay."""
    path = last_final_path(db_path)
    content = str(schema).encode("utf-8")
    try:
        if path.is_file() and path.read_bytes() == content:
            return
        path.unlink(missing_ok=True)
        _write_private(path, content)
    except OSError as exc:
        logger.warning("The schema of this final release could not be recorded: %s", exc)


def _fsync_path(path: Path) -> None:
    """Best effort: SQLite already synced the copy, and Windows cannot do this."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_private(path: Path, data: bytes) -> None:
    """A new file holding ``data``, mode ``0600`` from its first byte."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        remaining = memoryview(data)
        while remaining:
            remaining = remaining[os.write(fd, remaining) :]
        os.fsync(fd)
    finally:
        os.close(fd)


def _read_only_connection(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=30)


def _state_connection(db_path: Path) -> sqlite3.Connection:
    """A connection that creates nothing beside a database with no ``-wal``.

    A read-only connection to a WAL database would create ``-wal`` and ``-shm`` and
    leave them; removing them afterwards could take them from another process. With
    no ``-wal`` the file alone is the whole database, so ``immutable`` reads it as is.
    """
    if db_path.with_name(f"{db_path.name}-wal").exists():
        return _read_only_connection(db_path)
    return sqlite3.connect(f"{db_path.resolve().as_uri()}?immutable=1", uri=True, timeout=30)


def _read_state(db_path: Path) -> tuple[int, int, int]:
    """Schema, number of schema objects and size in bytes."""
    with closing(_state_connection(db_path)) as conn:
        schema = conn.execute("PRAGMA user_version").fetchone()[0]
        objects = conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
        size = conn.execute("PRAGMA page_count").fetchone()[0]
        size *= conn.execute("PRAGMA page_size").fetchone()[0]
    return schema, objects, size


def _is_interrupted_first_start(db_path: Path) -> bool:
    """Every table that holds what a person would miss reads empty. Any error: no."""
    try:
        with closing(_state_connection(db_path)) as conn:
            return not any(
                conn.execute(f'SELECT 1 FROM "{table}" LIMIT 1').fetchone()
                for table in USER_DATA_TABLES
            )
    except sqlite3.Error:
        return False


def _table_fingerprint(conn: sqlite3.Connection, quoted: str) -> str:
    rows = conn.execute(
        f'SELECT count(*) FROM (SELECT 1 FROM "{quoted}" LIMIT {FINGERPRINT_MAX_ROWS + 1})'
    ).fetchone()[0]
    if rows > FINGERPRINT_MAX_ROWS:
        highest = conn.execute(f'SELECT max(rowid) FROM "{quoted}"').fetchone()[0]
        return f"rowid:{highest}"
    digest = hashlib.sha256()
    for row in conn.execute(f'SELECT * FROM "{quoted}"'):
        digest.update(repr(tuple(row)).encode("utf-8", "surrogatepass"))
    return f"rows:{rows}:{digest.hexdigest()}"


def _fingerprint(db_path: Path) -> dict[str, str]:
    """What the module doc calls the marker's second line, per table."""
    with closing(_state_connection(db_path)) as conn:
        names = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        return {name: _table_fingerprint(conn, name.replace('"', '""')) for (name,) in names}


def _marker_content(copy: Path) -> str:
    """The copy's name and fingerprint. With no fingerprint, the next start copies again."""
    try:
        return f"{copy.name}\n{json.dumps(_fingerprint(copy))}"
    except Exception as exc:
        logger.warning("Could not read the database copy to compare it later: %s", exc)
        return copy.name


def _read_marker(marker: Path) -> tuple[str, dict[str, str]]:
    """The name in the marker and the fingerprint stored with it; empty when unusable."""
    try:
        name, _, stored = marker.read_text(encoding="utf-8").partition("\n")
        fingerprint = json.loads(stored) if stored else {}
    except (OSError, UnicodeDecodeError, ValueError):
        return "", {}
    return name.strip(), fingerprint if isinstance(fingerprint, dict) else {}


def _unchanged_since_copy(db_path: Path, fingerprint: dict[str, str]) -> bool:
    """Tables created after the copy do not count: ``SCHEMA_TABLES`` adds them.

    Any failure says "changed": a needless copy costs little, a stale one costs data.
    """
    if not fingerprint:
        return False
    try:
        current = _fingerprint(db_path)
        return all(current.get(name) == value for name, value in fingerprint.items())
    except Exception as exc:
        logger.warning("Could not compare the database with its copy, copying it: %s", exc)
        return False


def _mark_fresh(db_path: Path) -> None:
    """Best effort: without it, an interrupted first start only makes a needless copy."""
    marker = marker_path(db_path)
    try:
        marker.unlink(missing_ok=True)
        _write_private(marker, _FRESH_MARKER.encode("utf-8"))
    except OSError as exc:
        logger.debug("The first-start marker could not be written: %s", exc)


@contextmanager
def _copy_lock(db_path: Path) -> Iterator[None]:
    """Held while the temporary file is in use. Released by the kernel if killed."""
    if fcntl is None:
        yield
        return
    path = db_path.with_name(f"{_temporary_path(db_path).name}.lock")
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as exc:
        raise CopyFailedError(
            f"The database could not be copied before migrating it: {exc}. Nothing was "
            f"migrated and Meshloom will not start. Fix the cause and {_start_again_hint()}. "
            f"{COPY_DOCS_URL}"
        ) from exc
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EWOULDBLOCK, errno.EACCES):
                logger.debug("No lock on the database copy: %s", exc)  # Such as NFS.
            else:
                raise CopyFailedError(
                    "Another Meshloom process is copying this database. Nothing was migrated "
                    f"and this one will not start. {COPY_DOCS_URL}"
                ) from exc
        yield
    finally:
        os.close(fd)


def _run_backup(db_path: Path, temporary: Path, source_schema: int, total_bytes: int) -> None:
    # The file exists first so that its mode is never wider than 0600.
    os.close(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))

    def progress(_status: int, remaining: int, total: int) -> None:
        if total and remaining:
            logger.info("Copying the database: %d%%", 100 * (total - remaining) // total)

    with closing(_read_only_connection(db_path)) as source:
        with closing(sqlite3.connect(temporary)) as target:
            pages = _BACKUP_STEP_PAGES if total_bytes > 256 * MIB else -1
            source.backup(target, pages=pages, progress=progress)
            copied = target.execute("PRAGMA user_version").fetchone()[0]
            tables = target.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
    if copied != source_schema or not tables:
        raise sqlite3.DatabaseError(f"the copy reads schema {copied} with {tables} objects")
    _fsync_path(temporary)


def _make_copy(
    db_path: Path, key_file: Path, source_schema: int, latest: int, version: str, total_bytes: int
) -> Path:
    copy = db_path.with_name(copy_name(db_path.name, source_schema, version))
    temporary = _temporary_path(db_path)
    logger.info(
        "Copying the database (%d MB) to %s before migrating it from schema %d to %d",
        total_bytes // MIB,
        copy,
        source_schema,
        latest,
    )
    started = time.monotonic()
    temporary_key = temporary.with_name(temporary.name + ".key")
    try:
        _remove_temporary(temporary)
        _run_backup(db_path, temporary, source_schema, total_bytes)
        # The key lands first: a copy that exists under its final name is complete.
        key = key_copy_path(copy)
        if key_file.is_file():
            _write_private(temporary_key, key_file.read_bytes())
            os.replace(temporary_key, key)
        else:
            key.unlink(missing_ok=True)
        os.replace(temporary, copy)
        _fsync_path(copy.parent)
    except (sqlite3.Error, OSError) as exc:
        try:
            _remove_temporary(temporary)
        except OSError:
            pass
        raise CopyFailedError(
            f"The database could not be copied before migrating it from schema {source_schema} "
            f"to {latest}: {exc}. Nothing was migrated and Meshloom will not start, because "
            f"migrating is one way. Fix the cause and {_start_again_hint()}. {COPY_DOCS_URL}"
        ) from exc
    finally:
        # A leftover -wal or -shm next to a temporary that was renamed.
        for suffix in ("-wal", "-shm", "-journal"):
            temporary.with_name(temporary.name + suffix).unlink(missing_ok=True)
    logger.info("Database copied to %s in %.1f s", copy, time.monotonic() - started)
    return copy


def _check_disk_space(
    db_path: Path,
    total_bytes: int,
    removable: list[DatabaseCopy],
    kept: list[DatabaseCopy],
    leftover: Path | None = None,
) -> None:
    needed = total_bytes + max(MIN_HEADROOM_BYTES, total_bytes // HEADROOM_DIVISOR)
    try:
        free = shutil.disk_usage(db_path.parent).free
        free += sum(c.path.stat().st_size for c in removable)
    except OSError:
        return  # Unknown: the copy itself reports a full disk.
    if free >= needed:
        return
    hint = ""
    if leftover is not None:
        hint += f" {leftover.name} is left from an interrupted copy and can be deleted."
    for copy in kept:
        hint += (
            f" The older copy {copy.path.name} can be deleted if you no longer need to go "
            "back to that version."
        )
    raise CopyFailedError(
        f"Not enough free disk space to copy the database before migrating it: {needed // MIB} MB "
        f"needed, {free // MIB} MB free in {db_path.parent}. Nothing was changed and Meshloom "
        f"will not start, because migrating is one way. Free some space and "
        f"{_start_again_hint()}.{hint} {COPY_DOCS_URL}"
    )


def prepare_for_migrations(db_path_text: str) -> Path | None:
    """Refuse a newer schema, copy a populated database with pending migrations.

    Returns the path of the copy made, if any. Runs before the database is opened
    for writing; raises a ``StartupRefused`` to stop the start.
    """
    if db_path_text == ":memory:":
        return None
    db_path = Path(db_path_text)
    if not db_path.is_file() or db_path.stat().st_size == 0:
        _mark_fresh(db_path)
        return None

    from app.migrations import latest_known_version

    latest = latest_known_version()
    source_schema, objects, total_bytes = _read_state(db_path)

    if source_schema > latest:
        raise SchemaTooNewError(
            f"This database is at schema {source_schema}, newer than this version of Meshloom "
            f"knows (schema {latest}). Nothing was changed. Run the version that last used it, "
            f"or put back the copy made before the upgrade. {DOCS_URL}"
        )
    if source_schema == latest:
        return None
    if objects == 0:
        _mark_fresh(db_path)
        return None

    marker = marker_path(db_path)
    copies = list_copies(db_path)
    marked, fingerprint = _read_marker(marker)
    if marked == _FRESH_MARKER and _is_interrupted_first_start(db_path):
        logger.info("An earlier first start did not finish: carrying on, no copy needed")
        return None
    if any(c.path.name == marked and source_schema > c.source_schema for c in copies):
        logger.warning(
            "An earlier migration did not finish (schema %d now): carrying on, the copy made "
            "before it is %s",
            source_schema,
            marked,
        )
        return None
    same_schema = any(c.path.name == marked and source_schema == c.source_schema for c in copies)
    if same_schema and _unchanged_since_copy(db_path, fingerprint):
        logger.warning(
            "An earlier migration failed. Same small tables and same last row in the large "
            "ones as the copy %s: keeping it",
            marked,
        )
        return None

    with _copy_lock(db_path):
        return _copy_with_retention(db_path, source_schema, latest, total_bytes, copies)


def _copy_with_retention(
    db_path: Path, source_schema: int, latest: int, total_bytes: int, copies: list[DatabaseCopy]
) -> Path:
    from app.secret_store import KEY_FILENAME
    from app.version_info import get_app_build_info

    marker = marker_path(db_path)
    version = get_app_build_info().version
    recorded = _recorded_last_final(db_path)
    stale_record = recorded is not None and recorded > source_schema
    if stale_record:
        recorded = None
    kept = _protected_copies(copies, source_schema, version, recorded)
    removable = [copy for copy in copies if copy not in kept]
    leftover = _remove_leftover_temporary(db_path)
    _check_disk_space(db_path, total_bytes, removable, kept, leftover)
    try:
        if stale_record:
            last_final_path(db_path).unlink(missing_ok=True)
        for old in removable:
            logger.info("Removing the older database copy %s", old.path.name)
            _remove_copy(old.path)
    except OSError as exc:
        logger.warning("An older database copy or its record could not be removed: %s", exc)

    copy = _make_copy(
        db_path,
        db_path.with_name(KEY_FILENAME),
        source_schema,
        latest,
        version,
        total_bytes,
    )
    for old in kept:
        if old.source_schema == source_schema and old.path != copy:
            _remove_copy(old.path)
    if (
        recorded is None
        and _FINAL_VERSION.fullmatch(version)
        and _left_by_the_last_final(copies, source_schema)
    ):
        _record_last_final(db_path, source_schema)
    try:
        marker.unlink(missing_ok=True)
        _write_private(marker, _marker_content(copy).encode("utf-8"))
        _fsync_path(marker.parent)
    except OSError as exc:
        raise CopyFailedError(
            f"The marker of the migration could not be written ({exc}). Nothing was migrated "
            f"and Meshloom will not start. Fix the cause and {_start_again_hint()}. "
            f"{COPY_DOCS_URL}"
        ) from exc
    return copy


def migrations_finished(db_path_text: str) -> None:
    """The migrations ran to the end: the next start is not an interrupted one."""
    if db_path_text == ":memory:":
        return
    from app.migrations import latest_known_version
    from app.version_info import get_app_build_info

    db_path = Path(db_path_text)
    if _FINAL_VERSION.fullmatch(get_app_build_info().version):
        _record_last_final(db_path, latest_known_version())
    try:
        marker_path(db_path).unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("The migration marker could not be removed: %s", exc)
