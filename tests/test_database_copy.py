"""The copy made before migrating, and the refusals at startup."""

import asyncio
import hashlib
import os
import re
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path, PurePath

import pytest
import yaml

import app.database_copy as database_copy
import app.migrations as migrations
from app.database import Database
from app.database_copy import (
    CopyFailedError,
    SchemaTooNewError,
    copy_name,
    key_copy_path,
    list_copies,
    marker_path,
    prepare_for_migrations,
)
from app.private_file import write_private
from tests.platform_support import POSIX_MODES, WINDOWS, not_on_windows

ROOT = Path(__file__).resolve().parents[1]
LATEST = migrations.latest_known_version()


def _make_db(path: Path, schema: int, rows: int = 3) -> None:
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, value TEXT)")
    conn.executemany("INSERT INTO items (value) VALUES (?)", [(f"row {i}",) for i in range(rows)])
    conn.execute(f"PRAGMA user_version = {schema}")
    conn.commit()
    conn.close()


def _rows(path: Path) -> list[str]:
    conn = sqlite3.connect(path)
    try:
        return [row[0] for row in conn.execute("SELECT value FROM items ORDER BY id")]
    finally:
        conn.close()


def _schema(path: Path) -> int:
    conn = sqlite3.connect(path)
    try:
        return conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _names(directory: Path) -> set[str]:
    return {entry.name for entry in directory.iterdir()}


def _version(monkeypatch, version: str = "5.0.0") -> None:
    class Info:
        pass

    info = Info()
    info.version = version  # type: ignore[attr-defined]
    monkeypatch.setattr("app.version_info.get_app_build_info", lambda: info)


@pytest.fixture
def db_path(tmp_path, monkeypatch) -> Path:
    _version(monkeypatch)
    return tmp_path / "meshcore.db"


async def _connected(path: Path) -> Database:
    database = Database(str(path))
    await database.connect()
    return database


async def _fully_migrated_then_one_behind(path: Path) -> None:
    """A real database with exactly one migration pending."""
    database = await _connected(path)
    async with database.tx() as conn:
        await conn.execute("CREATE TABLE user_data (value TEXT)")
        await conn.execute("INSERT INTO user_data VALUES ('kept')")
    await database.disconnect()
    conn = sqlite3.connect(path)
    conn.execute(f"PRAGMA user_version = {LATEST - 1}")
    conn.commit()
    conn.close()


# ---------------------------------------------------------------- the real start path


@pytest.mark.asyncio
async def test_pending_migrations_on_a_populated_database_make_a_copy_first(db_path) -> None:
    await _fully_migrated_then_one_behind(db_path)
    (db_path.parent / "secrets.key").write_bytes(b"k" * 32)

    database = await _connected(db_path)
    await database.disconnect()

    copy = db_path.with_name(f"meshcore.db.schema{LATEST - 1}.before-5.0.0.db")
    assert _schema(copy) == LATEST - 1
    assert _schema(db_path) == LATEST
    conn = sqlite3.connect(copy)
    assert conn.execute("SELECT value FROM user_data").fetchall() == [("kept",)]
    assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    conn.close()
    assert key_copy_path(copy).read_bytes() == b"k" * 32
    for path in (copy, key_copy_path(copy)):
        if not WINDOWS:
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not marker_path(db_path).exists()
    leftovers = [
        n for n in _names(db_path.parent) if "copy-in-progress" in n and not n.endswith(".lock")
    ]
    assert leftovers == []


@pytest.mark.asyncio
async def test_a_fresh_database_gets_no_copy(db_path) -> None:
    database = await _connected(db_path)
    await database.disconnect()
    assert list_copies(db_path) == []
    assert not marker_path(db_path).exists()


@pytest.mark.asyncio
async def test_no_pending_migration_makes_no_copy(db_path) -> None:
    await (await _connected(db_path)).disconnect()
    await (await _connected(db_path)).disconnect()
    assert list_copies(db_path) == []


@pytest.mark.asyncio
async def test_a_newer_schema_stops_the_start_before_touching_anything(db_path) -> None:
    _make_db(db_path, LATEST + 1)
    before = _digest(db_path)
    names = _names(db_path.parent)

    database = Database(str(db_path))
    with pytest.raises(SchemaTooNewError, match=rf"schema {LATEST + 1}.*schema {LATEST}"):
        await database.connect()

    assert _digest(db_path) == before
    assert _names(db_path.parent) == names
    assert database._connection is None


@pytest.mark.asyncio
async def test_a_failed_copy_stops_the_start_and_migrates_nothing(db_path, monkeypatch) -> None:
    await _fully_migrated_then_one_behind(db_path)

    def full_disk(*_args, **_kwargs) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(database_copy, "_run_backup", full_disk)
    with pytest.raises(CopyFailedError, match="disk is full"):
        await Database(str(db_path)).connect()

    assert _schema(db_path) == LATEST - 1
    assert list_copies(db_path) == []
    assert not marker_path(db_path).exists()
    assert [
        name
        for name in _names(db_path.parent)
        if "copy-in-progress" in name and not name.endswith(".lock")
    ] == []


@pytest.mark.asyncio
async def test_a_start_interrupted_past_the_copy_reuses_it(db_path, monkeypatch) -> None:
    await _fully_migrated_then_one_behind(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute(f"PRAGMA user_version = {LATEST - 2}")
    conn.commit()
    conn.close()
    real = migrations.run_migrations

    async def failing(conn) -> int:
        await migrations.set_version(conn, LATEST - 1)
        await conn.commit()
        raise RuntimeError("migration failed")

    monkeypatch.setattr(migrations, "run_migrations", failing)
    with pytest.raises(RuntimeError, match="migration failed"):
        database = Database(str(db_path))
        try:
            await database.connect()
        finally:
            await database.disconnect()
    copies = list_copies(db_path)
    assert len(copies) == 1
    assert marker_path(db_path).read_text().split("\n")[0] == copies[0].path.name
    taken = copies[0].path.stat().st_mtime_ns

    monkeypatch.setattr(migrations, "run_migrations", real)
    await (await _connected(db_path)).disconnect()

    assert [c.path.stat().st_mtime_ns for c in list_copies(db_path)] == [taken]
    assert not marker_path(db_path).exists()
    assert _schema(db_path) == LATEST


FAILING_MIGRATION = f"""
import importlib
import pkgutil

import uvicorn

import app.migrations


async def boom(conn):
    raise RuntimeError("migration boom")


for module in pkgutil.iter_modules(app.migrations.__path__):
    if module.name.startswith("_{LATEST:03d}_"):
        importlib.import_module(f"app.migrations.{{module.name}}").migrate = boom
uvicorn.run("app.main:app", port=0)
"""


def _start_with_failing_migration(database_path: Path) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "MESHCORE_DATABASE_PATH": str(database_path),
        "MESHCORE_DISABLE_PLUGINS": "true",
    }
    return subprocess.run(
        [sys.executable, "-c", FAILING_MIGRATION],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.asyncio
async def test_a_failed_migration_ends_the_process_and_the_next_one_does_not_recopy(
    db_path,
) -> None:
    """Exit non-zero with the cause, so a service manager restarts it; no rewrite each time."""
    await _fully_migrated_then_one_behind(db_path)

    first = await asyncio.to_thread(_start_with_failing_migration, db_path)
    assert first.returncode != 0
    assert "migration boom" in first.stdout + first.stderr
    copies = list_copies(db_path)
    assert len(copies) == 1
    taken = copies[0].path.stat().st_mtime_ns

    second = await asyncio.to_thread(_start_with_failing_migration, db_path)
    assert second.returncode != 0
    assert "keeping it" in second.stdout + second.stderr
    assert [c.path.stat().st_mtime_ns for c in list_copies(db_path)] == [taken]
    assert _schema(db_path) == LATEST - 1


def test_rows_received_after_a_failure_make_a_new_copy_and_tables_added_since_do_not(
    db_path,
) -> None:
    _make_db(db_path, 87)
    first = prepare_for_migrations(str(db_path))
    taken = first.stat().st_mtime_ns

    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE added_by_schema_tables (id INTEGER PRIMARY KEY)")
    conn.execute("INSERT INTO added_by_schema_tables DEFAULT VALUES")
    conn.commit()
    conn.close()
    assert prepare_for_migrations(str(db_path)) is None
    assert first.stat().st_mtime_ns == taken

    conn = sqlite3.connect(db_path)
    conn.execute("INSERT INTO items (value) VALUES ('received')")
    conn.commit()
    conn.close()
    assert prepare_for_migrations(str(db_path)) == first
    assert "received" in _rows(first)
    assert len(list_copies(db_path)) == 1


def test_going_back_after_an_interrupted_migration_then_upgrading_copies_again(db_path) -> None:
    """The marker survives a return: what was received since must get into a new copy."""
    _make_db(db_path, 87)
    first = prepare_for_migrations(str(db_path))
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA user_version = 100")  # Killed in the middle of the migrations.
    conn.commit()
    conn.close()
    assert prepare_for_migrations(str(db_path)) is None  # A plain restart carries on.

    shutil.copy2(first, db_path)  # Back to 4.18, the marker left behind.
    for suffix in ("-wal", "-shm"):
        Path(f"{db_path}{suffix}").unlink(missing_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT INTO items (value) VALUES ('received after going back')")
    conn.commit()
    conn.close()

    again = prepare_for_migrations(str(db_path))
    assert again == first
    assert "received after going back" in _rows(again)
    assert marker_path(db_path).read_text().split("\n")[0] == again.name


def test_an_interrupted_first_start_takes_no_copy(db_path) -> None:
    assert prepare_for_migrations(str(db_path)) is None
    assert marker_path(db_path).read_text() == "fresh"
    conn = sqlite3.connect(db_path)
    for table in database_copy.USER_DATA_TABLES:
        conn.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)")
    conn.execute("PRAGMA user_version = 99")
    conn.commit()
    conn.close()
    assert prepare_for_migrations(str(db_path)) is None
    assert list_copies(db_path) == []


@pytest.mark.parametrize("holding_data", database_copy.USER_DATA_TABLES)
def test_a_database_put_over_an_interrupted_first_start_is_copied(db_path, holding_data) -> None:
    assert prepare_for_migrations(str(db_path)) is None
    conn = sqlite3.connect(db_path)
    for table in database_copy.USER_DATA_TABLES:
        conn.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)")
    conn.execute(f"INSERT INTO {holding_data} DEFAULT VALUES")
    conn.execute("PRAGMA user_version = 87")
    conn.commit()
    conn.close()
    assert prepare_for_migrations(str(db_path)) is not None


def test_a_418_database_with_contacts_and_no_message_is_copied(db_path) -> None:
    """No ``users`` table in 4.18: a table that cannot be read is not an empty one."""
    assert prepare_for_migrations(str(db_path)) is None
    conn = sqlite3.connect(db_path)
    for table in ("messages", "raw_packets", "contacts", "fanout_configs"):
        conn.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)")
    conn.execute("PRAGMA user_version = 87")
    conn.commit()
    conn.close()
    assert prepare_for_migrations(str(db_path)) is not None


def test_reading_the_state_creates_and_deletes_no_side_file(db_path) -> None:
    _make_db(db_path, LATEST)
    names = _names(db_path.parent)

    def no_unlink(self, missing_ok=False):
        raise AssertionError(f"{self} removed: it may be another process's")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Path, "unlink", no_unlink)
        assert prepare_for_migrations(str(db_path)) is None
    assert _names(db_path.parent) == names
    # A -wal already there is read, and left alone.
    writer = sqlite3.connect(db_path)
    writer.execute("PRAGMA wal_autocheckpoint = 0")
    writer.execute("INSERT INTO items (value) VALUES ('in the wal')")
    writer.execute(f"PRAGMA user_version = {LATEST + 1}")
    writer.commit()
    wal = Path(f"{db_path}-wal").read_bytes()
    with pytest.raises(SchemaTooNewError):
        prepare_for_migrations(str(db_path))
    assert Path(f"{db_path}-wal").read_bytes() == wal
    writer.close()


@pytest.mark.skipif(database_copy.fcntl is None, reason="no flock")
def test_a_second_process_is_refused_and_leaves_the_temporary_alone(db_path) -> None:
    _make_db(db_path, 87)
    temporary = db_path.with_name("meshcore.db.copy-in-progress")
    temporary.write_bytes(b"being written")
    holder = os.open(db_path.with_name("meshcore.db.copy-in-progress.lock"), os.O_CREAT | os.O_RDWR)
    try:
        database_copy.fcntl.flock(holder, database_copy.fcntl.LOCK_EX)
        with pytest.raises(CopyFailedError, match="Another Meshloom process"):
            prepare_for_migrations(str(db_path))
        assert temporary.read_bytes() == b"being written"
    finally:
        os.close(holder)
    assert prepare_for_migrations(str(db_path)) is not None


def test_a_partial_write_is_finished(tmp_path, monkeypatch) -> None:
    real = os.write
    monkeypatch.setattr(os, "write", lambda fd, data: real(fd, bytes(data)[:1]))
    path = tmp_path / "file"
    write_private(path, b"abcd")
    assert path.read_bytes() == b"abcd"


# ---------------------------------------------------------------- prepare_for_migrations


def test_the_copy_holds_what_is_still_in_the_wal(db_path) -> None:
    _make_db(db_path, LATEST - 5)
    writer = sqlite3.connect(db_path)
    writer.execute("PRAGMA wal_autocheckpoint = 0")
    writer.execute("INSERT INTO items (value) VALUES ('only in the wal')")
    writer.commit()
    assert Path(f"{db_path}-wal").stat().st_size > 0
    copy = prepare_for_migrations(str(db_path))
    writer.close()
    assert copy is not None
    assert "only in the wal" in _rows(copy)


def test_no_key_file_means_no_key_copy(db_path) -> None:
    _make_db(db_path, 87)
    copy = prepare_for_migrations(str(db_path))
    assert copy == db_path.with_name("meshcore.db.schema87.before-5.0.0.db")
    assert not key_copy_path(copy).exists()


def test_an_old_database_with_no_table_is_not_populated(db_path) -> None:
    db_path.write_bytes(b"")
    assert prepare_for_migrations(str(db_path)) is None
    sqlite3.connect(db_path).close()
    assert prepare_for_migrations(str(db_path)) is None
    assert prepare_for_migrations(":memory:") is None
    assert prepare_for_migrations(str(db_path.with_name("absent.db"))) is None


@pytest.mark.parametrize(
    ("version", "expected"),
    [("5.0.0", "5.0.0"), ("5.0.0-rc.1", "5.0.0-rc.1"), ("1.0+a/b c", "1.0+a_b_c"), ("", "unknown")],
)
def test_copy_name_stays_one_safe_file_name(version, expected) -> None:
    assert copy_name("meshcore.db", 87, version) == f"meshcore.db.schema87.before-{expected}.db"


def test_too_little_disk_space_refuses_with_the_numbers(db_path, monkeypatch) -> None:
    _make_db(db_path, 87)
    usage = database_copy.shutil.disk_usage(db_path.parent)._replace(free=1024 * 1024)
    monkeypatch.setattr(database_copy.shutil, "disk_usage", lambda _path: usage)
    before = _digest(db_path)
    with pytest.raises(CopyFailedError, match=r"64 MB needed, 1 MB free") as refused:
        prepare_for_migrations(str(db_path))
    assert str(db_path.parent) in str(refused.value)
    assert _digest(db_path) == before
    assert list_copies(db_path) == []


def test_refusal_for_disk_space_names_the_older_copy_and_keeps_it(db_path, monkeypatch) -> None:
    monkeypatch.setattr(migrations, "latest_known_version", lambda: 1000)
    old = db_path.with_name("meshcore.db.schema87.before-5.0.0.db")
    _make_db(old, 87)
    _make_db(db_path, 144)
    usage = database_copy.shutil.disk_usage(db_path.parent)._replace(free=0)
    monkeypatch.setattr(database_copy.shutil, "disk_usage", lambda _path: usage)
    with pytest.raises(CopyFailedError, match=re.escape(old.name)):
        prepare_for_migrations(str(db_path))
    assert old.exists()


def test_disk_space_counts_the_copy_that_will_be_removed(db_path, monkeypatch) -> None:
    way_back = db_path.with_name("meshcore.db.schema87.before-5.0.0.db")
    middle = db_path.with_name("meshcore.db.schema100.before-5.1.0.db")
    _make_db(way_back, 87)
    _make_db(middle, 100)
    with open(middle, "ab") as fh:
        fh.truncate(70 * 1024 * 1024)
    _make_db(db_path, 120)
    usage = database_copy.shutil.disk_usage(db_path.parent)._replace(free=0)
    monkeypatch.setattr(database_copy.shutil, "disk_usage", lambda _path: usage)
    assert prepare_for_migrations(str(db_path)) is not None


def test_a_leftover_temporary_is_removed_before_the_disk_check(
    db_path, monkeypatch, caplog
) -> None:
    """A copy killed half way left 0.9 GB that the check counted, on every start."""
    _make_db(db_path, 87)
    temporary = db_path.with_name("meshcore.db.copy-in-progress")
    leftovers = [temporary] + [
        temporary.with_name(temporary.name + suffix) for suffix in ("-journal", "-wal", ".key")
    ]
    for path in leftovers:
        path.write_bytes(b"x" * 1024)
    real_usage = database_copy.shutil.disk_usage

    def usage(path):
        assert not any(p.exists() for p in leftovers), "the leftover is still there"
        return real_usage(path)

    monkeypatch.setattr(database_copy.shutil, "disk_usage", usage)
    with caplog.at_level("INFO", logger="app.database_copy"):
        copy = prepare_for_migrations(str(db_path))
    assert copy is not None
    assert "left by an interrupted copy" in caplog.text
    assert not any(p.exists() for p in leftovers)


def test_a_leftover_that_cannot_be_removed_is_named(db_path, monkeypatch) -> None:
    _make_db(db_path, 87)
    temporary = db_path.with_name("meshcore.db.copy-in-progress")
    temporary.write_bytes(b"half a copy")
    real_unlink = Path.unlink

    def unlink(self, missing_ok=False):
        if self.name == temporary.name:
            raise PermissionError("read-only")
        return real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    usage = database_copy.shutil.disk_usage(db_path.parent)._replace(free=0)
    monkeypatch.setattr(database_copy.shutil, "disk_usage", lambda _path: usage)
    with pytest.raises(CopyFailedError, match=re.escape(f"{temporary.name} is left")):
        prepare_for_migrations(str(db_path))


@pytest.mark.parametrize("systemd", [True, False])
def test_disk_refusal_links_the_copy_section_and_says_how_to_start_again(
    db_path, monkeypatch, systemd
) -> None:
    _make_db(db_path, 87)
    monkeypatch.delenv("MESHLOOM_INSTALL_KIND", raising=False)
    monkeypatch.setattr("app.services.install_kind.detect_install_kind", lambda: ("source", False))
    if systemd:
        monkeypatch.setenv("INVOCATION_ID", "0123456789abcdef")
    else:
        monkeypatch.delenv("INVOCATION_ID", raising=False)
    usage = database_copy.shutil.disk_usage(db_path.parent)._replace(free=0)
    monkeypatch.setattr(database_copy.shutil, "disk_usage", lambda _path: usage)
    with pytest.raises(CopyFailedError) as refused:
        prepare_for_migrations(str(db_path))
    message = str(refused.value)
    assert message.endswith("/deep/install-paths/#the-copy-made-before-an-upgrade")
    assert ("systemctl reset-failed meshloom" in message) is systemd


def test_a_package_install_is_told_to_reset_the_unit(db_path, monkeypatch) -> None:
    _make_db(db_path, 87)
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.setattr("app.services.install_kind.detect_install_kind", lambda: ("package", True))
    usage = database_copy.shutil.disk_usage(db_path.parent)._replace(free=0)
    monkeypatch.setattr(database_copy.shutil, "disk_usage", lambda _path: usage)
    with pytest.raises(CopyFailedError, match="sudo systemctl reset-failed meshloom"):
        prepare_for_migrations(str(db_path))


def test_retention_keeps_the_way_back_and_the_newest(db_path, monkeypatch) -> None:
    monkeypatch.setattr(migrations, "latest_known_version", lambda: 1000)
    _make_db(db_path, 87)
    first = prepare_for_migrations(str(db_path))
    database_copy.migrations_finished(str(db_path))
    key_of_second = None
    for schema, version in ((144, "5.1.0"), (150, "5.2.0"), (155, "5.3.0")):
        conn = sqlite3.connect(db_path)
        conn.execute(f"PRAGMA user_version = {schema}")
        conn.commit()
        conn.close()
        _version(monkeypatch, version)
        (db_path.parent / "secrets.key").write_bytes(b"k" * 32)
        made = prepare_for_migrations(str(db_path))
        database_copy.migrations_finished(str(db_path))
        if schema == 144:
            key_of_second = key_copy_path(made)
            assert key_of_second.exists()
    assert {c.path.name for c in list_copies(db_path)} == {
        first.name,
        "meshcore.db.schema155.before-5.3.0.db",
    }
    assert not key_of_second.exists()


def _upgrade(
    monkeypatch, db_path: Path, version: str, latest: int, stops_at: int | None = None
) -> Path | None:
    """One start of ``version``; ``stops_at``: killed during its migrations, at that schema."""
    _version(monkeypatch, version)
    monkeypatch.setattr(migrations, "latest_known_version", lambda: latest)
    copy = prepare_for_migrations(str(db_path))
    conn = sqlite3.connect(db_path)
    conn.execute(f"PRAGMA user_version = {stops_at or latest}")
    conn.commit()
    conn.close()
    if stops_at is None:
        database_copy.migrations_finished(str(db_path))
    return copy


def _kept(db_path: Path) -> list[str]:
    copies = sorted(list_copies(db_path), key=lambda c: c.source_schema)
    return [f"{c.source_schema} {c.made_by}" for c in copies]


@pytest.mark.parametrize("recorded", [True, False])
@pytest.mark.parametrize("interrupted", [True, False])
def test_the_copy_of_the_last_final_stays_until_the_next_final_ran(
    db_path, monkeypatch, recorded, interrupted
) -> None:
    """4.18 -> 5.1 -> three migrating candidates -> 5.2.0 -> the candidates of 5.3."""
    stable = "147 5.2.0-rc.1"
    _make_db(db_path, 95)
    for version, latest, kept in (
        ("5.1.0", 147, ["95 5.1.0"]),
        ("5.2.0-rc.1", 149, ["95 5.1.0", stable]),
        ("5.2.0-rc.2", 151, ["95 5.1.0", stable, "149 5.2.0-rc.2"]),
        ("5.2.0-rc.3", 153, ["95 5.1.0", stable, "151 5.2.0-rc.3"]),
        ("5.2.0", 155, ["95 5.1.0", stable, "153 5.2.0"]),
        ("5.3.0-rc.1", 157, ["95 5.1.0", "155 5.3.0-rc.1"]),
        ("5.3.0-rc.2", 159, ["95 5.1.0", "155 5.3.0-rc.1", "157 5.3.0-rc.2"]),
        ("5.3.0-rc.3", 161, ["95 5.1.0", "155 5.3.0-rc.1", "159 5.3.0-rc.3"]),
    ):
        if interrupted:
            assert _upgrade(monkeypatch, db_path, version, latest, stops_at=latest - 1)
            assert _upgrade(monkeypatch, db_path, version, latest) is None
        else:
            assert _upgrade(monkeypatch, db_path, version, latest)
        assert _kept(db_path) == kept
        # 5.0 and 5.1 record nothing, and the file can be lost within a line.
        if version == "5.1.0" or (not recorded and "-rc" in version):
            database_copy.last_final_path(db_path).unlink(missing_ok=True)


def test_a_record_too_low_does_not_lose_the_copy_of_the_last_final(db_path, monkeypatch) -> None:
    """An older database put back, then 5.1.0, which writes no record; 5.2 has no final."""
    _make_db(db_path, 95)
    _upgrade(monkeypatch, db_path, "5.1.0", 147)
    stable = "147 5.2.0-rc.1"
    for version, latest, kept in (
        ("5.2.0-rc.1", 149, ["95 5.1.0", stable]),
        ("5.2.0-rc.2", 151, ["95 5.1.0", stable, "149 5.2.0-rc.2"]),
        ("5.2.0-rc.3", 153, ["95 5.1.0", stable, "151 5.2.0-rc.3"]),
        ("5.3.0-rc.1", 155, ["95 5.1.0", stable, "153 5.3.0-rc.1"]),
        ("5.3.0-rc.2", 157, ["95 5.1.0", stable, "153 5.3.0-rc.1", "155 5.3.0-rc.2"]),
    ):
        database_copy.last_final_path(db_path).write_text("95")
        _upgrade(monkeypatch, db_path, version, latest)
        assert _kept(db_path) == kept


def test_a_final_whose_record_failed_does_not_lose_its_copy(db_path, monkeypatch) -> None:
    """The record still names 5.1: the copies of both lines stay, whichever is right."""
    _make_db(db_path, 95)
    _upgrade(monkeypatch, db_path, "5.1.0", 147)
    _upgrade(monkeypatch, db_path, "5.2.0-rc.1", 149)
    _upgrade(monkeypatch, db_path, "5.2.0", 151)
    database_copy.last_final_path(db_path).write_text("147")
    for version, latest in (("5.3.0-rc.1", 153), ("5.3.0-rc.2", 155), ("5.3.0-rc.3", 157)):
        _upgrade(monkeypatch, db_path, version, latest)
    assert _kept(db_path) == ["95 5.1.0", "147 5.2.0-rc.1", "151 5.3.0-rc.1", "155 5.3.0-rc.3"]


def test_a_record_lost_between_two_lines_of_candidates_keeps_more(db_path, monkeypatch) -> None:
    """5.2 never had a final: 5.1 is still the last one. The next final releases the copies."""
    _make_db(db_path, 95)
    stable = "147 5.2.0-rc.1"
    for version, latest, kept in (
        ("5.1.0", 147, ["95 5.1.0"]),
        ("5.2.0-rc.1", 149, ["95 5.1.0", stable]),
        ("5.2.0-rc.2", 151, ["95 5.1.0", stable, "149 5.2.0-rc.2"]),
        ("5.3.0-rc.1", 153, ["95 5.1.0", stable, "151 5.3.0-rc.1"]),
        ("5.3.0-rc.2", 155, ["95 5.1.0", stable, "151 5.3.0-rc.1", "153 5.3.0-rc.2"]),
        ("5.3.0-rc.3", 157, ["95 5.1.0", stable, "151 5.3.0-rc.1", "155 5.3.0-rc.3"]),
        ("5.4.0-rc.1", 159, ["95 5.1.0", stable, "157 5.4.0-rc.1"]),
        ("5.4.0-rc.2", 161, ["95 5.1.0", stable, "157 5.4.0-rc.1", "159 5.4.0-rc.2"]),
        ("5.4.0", 163, ["95 5.1.0", stable, "157 5.4.0-rc.1", "161 5.4.0"]),
        ("5.5.0-rc.1", 165, ["95 5.1.0", "163 5.5.0-rc.1"]),
    ):
        if version == "5.3.0-rc.1":
            database_copy.last_final_path(db_path).unlink()
        _upgrade(monkeypatch, db_path, version, latest)
        assert _kept(db_path) == kept


def test_a_final_that_never_finished_does_not_release_the_stable_copy(db_path, monkeypatch) -> None:
    _make_db(db_path, 95)
    _upgrade(monkeypatch, db_path, "5.1.0", 147)
    _upgrade(monkeypatch, db_path, "5.2.0-rc.1", 149)
    _upgrade(monkeypatch, db_path, "5.2.0", 152, stops_at=150)
    assert _upgrade(monkeypatch, db_path, "5.3.0-rc.1", 154) is None  # Carries on.
    _upgrade(monkeypatch, db_path, "5.3.0-rc.2", 156)
    assert _kept(db_path) == ["95 5.1.0", "147 5.2.0-rc.1", "154 5.3.0-rc.2"]


@pytest.mark.parametrize("stale_record", [False, True])
@pytest.mark.parametrize(
    ("earlier", "oldest"),
    [((("5.1.0", 147),), "95 5.1.0"), ((("5.0.0", 120), ("5.1.0", 147)), "95 5.0.0")],
)
def test_the_copy_of_a_final_that_never_finished_stays_with_no_record(
    db_path, monkeypatch, earlier, oldest, stale_record
) -> None:
    """5.0 and 5.1 record nothing, and no candidate made the copy taken when leaving 5.1."""
    _make_db(db_path, 95)
    for version, latest in earlier:
        _upgrade(monkeypatch, db_path, version, latest)
    record = database_copy.last_final_path(db_path)
    record.unlink(missing_ok=True)
    if stale_record:
        record.write_text("160")
    stable = "147 5.2.0"
    _upgrade(monkeypatch, db_path, "5.2.0", 152, stops_at=150)
    assert _upgrade(monkeypatch, db_path, "5.2.1-rc.1", 154) is None  # Carries on.
    _upgrade(monkeypatch, db_path, "5.2.1-rc.2", 156)
    assert _kept(db_path) == [oldest, stable, "154 5.2.1-rc.2"]
    _upgrade(monkeypatch, db_path, "5.3.0-rc.1", 158)
    assert _kept(db_path) == [oldest, stable, "156 5.3.0-rc.1"]
    _upgrade(monkeypatch, db_path, "5.3.0", 160)
    _upgrade(monkeypatch, db_path, "5.4.0-rc.1", 162)
    assert _kept(db_path) == [oldest, "160 5.4.0-rc.1"]


@pytest.mark.parametrize("final", ["5.1.1", "5.2.0"])
def test_an_unfinished_final_with_no_record_keeps_the_copy_a_candidate_made(
    db_path, monkeypatch, final
) -> None:
    """The schema that final leaves is the candidate's: it must not be recorded."""
    _make_db(db_path, 95)
    _upgrade(monkeypatch, db_path, "5.1.0", 147)
    database_copy.last_final_path(db_path).unlink()
    _upgrade(monkeypatch, db_path, f"{final}-rc.1", 149)
    _upgrade(monkeypatch, db_path, final, 152, stops_at=150)
    assert not database_copy.last_final_path(db_path).exists()
    _upgrade(monkeypatch, db_path, "5.2.1-rc.1", 154)
    _upgrade(monkeypatch, db_path, "5.2.1-rc.2", 156)
    assert _kept(db_path) == ["95 5.1.0", f"147 {final}-rc.1", "154 5.2.1-rc.2"]


def _unfinished_final_then_candidates(monkeypatch, db_path: Path) -> None:
    _upgrade(monkeypatch, db_path, "5.2.0", 152, stops_at=150)
    assert _upgrade(monkeypatch, db_path, "5.2.1-rc.1", 154) is None  # Carries on.
    _upgrade(monkeypatch, db_path, "5.2.1-rc.2", 156)


@pytest.mark.parametrize("candidates", [1, 2])
def test_back_to_stable_then_an_unfinished_final_keeps_the_stable_copy(
    db_path, monkeypatch, candidates
) -> None:
    """The final supersedes the candidate's copy of the same schema: its own must stay."""
    _make_db(db_path, 95)
    _upgrade(monkeypatch, db_path, "5.1.0", 147)
    database_copy.last_final_path(db_path).unlink()
    for number in range(1, candidates + 1):
        _upgrade(monkeypatch, db_path, f"5.2.0-rc.{number}", 147 + number)
    stable = next(c for c in list_copies(db_path) if c.source_schema == 147)
    shutil.copyfile(stable.path, db_path)
    assert _upgrade(monkeypatch, db_path, "5.1.0", 147) is None
    database_copy.last_final_path(db_path).unlink()
    _unfinished_final_then_candidates(monkeypatch, db_path)
    assert _kept(db_path) == ["95 5.1.0", "147 5.2.0", "154 5.2.1-rc.2"]


@pytest.mark.parametrize(
    "earlier",
    [
        (("5.0.0-rc.1", 144),),
        (("5.0.0-rc.1", 120), ("5.0.0-rc.2", 144)),
        (("5.0.0-rc.1", 120), ("5.0.0", 144), ("5.1.0-rc.1", 146)),
    ],
)
def test_a_host_that_followed_the_5_0_candidates_keeps_the_copy_of_an_unfinished_final(
    db_path, monkeypatch, earlier
) -> None:
    """Their copies say nothing about 5.1.0, which ran since and recorded nothing."""
    _make_db(db_path, 95)
    for version, latest in (*earlier, ("5.1.0", 147)):
        _upgrade(monkeypatch, db_path, version, latest)
        database_copy.last_final_path(db_path).unlink(missing_ok=True)
    _unfinished_final_then_candidates(monkeypatch, db_path)
    assert _kept(db_path) == ["95 5.0.0-rc.1", "147 5.2.0", "154 5.2.1-rc.2"]


def test_a_final_with_no_migration_releases_the_stable_copy(db_path, monkeypatch) -> None:
    _make_db(db_path, 95)
    _upgrade(monkeypatch, db_path, "5.1.0", 147)
    _upgrade(monkeypatch, db_path, "5.2.0-rc.1", 149)
    assert _upgrade(monkeypatch, db_path, "5.2.0", 149) is None
    assert _kept(db_path) == ["95 5.1.0", "147 5.2.0-rc.1"]
    _upgrade(monkeypatch, db_path, "5.3.0-rc.1", 151)
    _upgrade(monkeypatch, db_path, "5.3.0-rc.2", 153)
    assert _kept(db_path) == ["95 5.1.0", "149 5.3.0-rc.1", "151 5.3.0-rc.2"]


def test_going_back_to_the_stable_copy_then_trying_the_candidates_again(
    db_path, monkeypatch
) -> None:
    """The release put back (5.1) records nothing: the value left is above its schema."""
    _make_db(db_path, 95)
    _upgrade(monkeypatch, db_path, "5.1.0", 147)
    _upgrade(monkeypatch, db_path, "5.2.0", 150)
    stable = next(c for c in list_copies(db_path) if c.source_schema == 147)
    shutil.copyfile(stable.path, db_path)
    _upgrade(monkeypatch, db_path, "5.3.0-rc.1", 152)
    _upgrade(monkeypatch, db_path, "5.3.0-rc.2", 154)
    _upgrade(monkeypatch, db_path, "5.3.0-rc.3", 156)
    assert _kept(db_path) == ["95 5.1.0", "147 5.3.0-rc.1", "154 5.3.0-rc.3"]
    assert not database_copy.last_final_path(db_path).exists()


@pytest.mark.parametrize("content", [b"", b"\xff\xfe", b"not a number"])
def test_an_unusable_record_falls_back_to_the_copies_names(db_path, monkeypatch, content) -> None:
    _make_db(db_path, 95)
    for version, latest in (("5.1.0", 147), ("5.2.0rc1", 149), ("5.2.0rc2", 151)):
        _upgrade(monkeypatch, db_path, version, latest)
    database_copy.last_final_path(db_path).write_bytes(content)
    _upgrade(monkeypatch, db_path, "5.2.0rc3", 153)
    assert _kept(db_path) == ["95 5.1.0", "147 5.2.0rc1", "151 5.2.0rc3"]


def test_disk_space_counts_only_what_is_removed_and_names_both_kept_copies(
    db_path, monkeypatch
) -> None:
    _make_db(db_path, 95)
    for version, latest in (("5.1.0", 147), ("5.2.0-rc.1", 149), ("5.2.0-rc.2", 151)):
        _upgrade(monkeypatch, db_path, version, latest)
    stable = next(c for c in list_copies(db_path) if c.source_schema == 147)
    os.truncate(stable.path, 70 * 1024 * 1024)
    usage = database_copy.shutil.disk_usage(db_path.parent)._replace(free=0)
    monkeypatch.setattr(database_copy.shutil, "disk_usage", lambda _path: usage)
    with pytest.raises(CopyFailedError) as refused:
        _upgrade(monkeypatch, db_path, "5.2.0-rc.3", 153)
    assert "schema95.before-5.1.0.db can" in str(refused.value)
    assert f"{stable.path.name} can" in str(refused.value)
    assert _kept(db_path) == ["95 5.1.0", "147 5.2.0-rc.1", "149 5.2.0-rc.2"]


def test_a_later_copy_of_the_same_schema_supersedes_the_older_one(db_path, monkeypatch) -> None:
    """Went back to 4.18, used it, upgraded again: the older copy has less."""
    _make_db(db_path, 87)
    first = prepare_for_migrations(str(db_path))
    database_copy.migrations_finished(str(db_path))
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT INTO items (value) VALUES ('after going back')")
    conn.commit()
    conn.close()
    _version(monkeypatch, "5.0.1")
    second = prepare_for_migrations(str(db_path))
    assert not first.exists()
    assert "after going back" in _rows(second)
    assert [c.path for c in list_copies(db_path)] == [second]


def test_same_version_again_replaces_the_copy(db_path) -> None:
    _make_db(db_path, 87)
    first = prepare_for_migrations(str(db_path))
    database_copy.migrations_finished(str(db_path))
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT INTO items (value) VALUES ('newer')")
    conn.commit()
    conn.close()
    second = prepare_for_migrations(str(db_path))
    assert second == first
    assert "newer" in _rows(second)
    assert len(list_copies(db_path)) == 1


def test_a_stale_temporary_is_replaced(db_path) -> None:
    _make_db(db_path, 87)
    db_path.with_name("meshcore.db.copy-in-progress").write_bytes(b"half a copy")
    copy = prepare_for_migrations(str(db_path))
    assert _rows(copy) == _rows(db_path)
    assert not db_path.with_name("meshcore.db.copy-in-progress").exists()


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE items SET value = 'renamed' WHERE id = 1",
        "DELETE FROM items WHERE id = 3; INSERT INTO items (id, value) VALUES (3, 'other')",
    ],
)
def test_updates_with_no_new_row_make_a_new_copy(db_path, change) -> None:
    _make_db(db_path, 87)
    first = prepare_for_migrations(str(db_path))
    conn = sqlite3.connect(db_path)
    conn.executescript(change)
    conn.close()
    assert prepare_for_migrations(str(db_path)) == first
    assert _rows(first) == _rows(db_path)


def test_a_large_table_is_compared_by_its_last_row(db_path, monkeypatch) -> None:
    monkeypatch.setattr(database_copy, "FINGERPRINT_MAX_ROWS", 2)
    _make_db(db_path, 87)
    first = prepare_for_migrations(str(db_path))
    taken = first.stat().st_mtime_ns
    assert prepare_for_migrations(str(db_path)) is None
    assert first.stat().st_mtime_ns == taken
    conn = sqlite3.connect(db_path)
    conn.execute("INSERT INTO items (value) VALUES ('new')")
    conn.commit()
    conn.close()
    assert prepare_for_migrations(str(db_path)) == first


@pytest.mark.parametrize("line", ["not json", "[1, 2]", "3", '"text"', "null"])
def test_an_unusable_second_line_in_the_marker_makes_a_copy(db_path, line) -> None:
    _make_db(db_path, 87)
    first = prepare_for_migrations(str(db_path))
    marker_path(db_path).write_text(f"{first.name}\n{line}")
    assert prepare_for_migrations(str(db_path)) == first


def _corrupt_table(path: Path, table: str) -> None:
    """Garbage over the first page of the table: the file opens, reading the table fails."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    root = conn.execute("SELECT rootpage FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0]
    page_size = conn.execute("PRAGMA page_size").fetchone()[0]
    conn.close()
    with open(path, "r+b") as fh:
        fh.seek((root - 1) * page_size)
        fh.write(b"\xff" * page_size)


def test_a_corrupt_page_does_not_refuse_the_start_and_is_copied_again(db_path) -> None:
    _make_db(db_path, 87, rows=500)
    _corrupt_table(db_path, "items")
    with pytest.raises(sqlite3.DatabaseError):
        _rows(db_path)

    copy = prepare_for_migrations(str(db_path))

    assert copy is not None
    assert marker_path(db_path).read_text() == copy.name
    assert prepare_for_migrations(str(db_path)) == copy
    assert len(list_copies(db_path)) == 1


def test_a_large_without_rowid_table_falls_back_the_same_way(db_path, monkeypatch) -> None:
    monkeypatch.setattr(database_copy, "FINGERPRINT_MAX_ROWS", 1)
    _make_db(db_path, 87)
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE keyed (id INTEGER PRIMARY KEY) WITHOUT ROWID")
    conn.executemany("INSERT INTO keyed VALUES (?)", [(1,), (2,), (3,)])
    conn.commit()
    conn.close()
    copy = prepare_for_migrations(str(db_path))
    assert marker_path(db_path).read_text() == copy.name


def test_any_failure_of_the_comparison_makes_a_copy(db_path, monkeypatch) -> None:
    _make_db(db_path, 87)
    first = prepare_for_migrations(str(db_path))

    def broken(_path):
        raise sqlite3.DatabaseError("database disk image is malformed")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(database_copy, "_fingerprint", broken)
        assert database_copy._unchanged_since_copy(db_path, {"items": "x"}) is False
    assert first.exists()


def test_the_fingerprint_is_the_copys_not_the_live_databases(db_path, monkeypatch) -> None:
    """A row written just after the copy must make the next start copy again."""
    _make_db(db_path, 87)
    real = database_copy._make_copy

    def copy_then_write(*args, **kwargs):
        made = real(*args, **kwargs)
        conn = sqlite3.connect(db_path)
        conn.execute("INSERT INTO items (value) VALUES ('just after')")
        conn.commit()
        conn.close()
        return made

    monkeypatch.setattr(database_copy, "_make_copy", copy_then_write)
    first = prepare_for_migrations(str(db_path))
    monkeypatch.setattr(database_copy, "_make_copy", real)
    assert prepare_for_migrations(str(db_path)) == first
    assert "just after" in _rows(first)


def test_a_marker_naming_no_copy_is_ignored(db_path) -> None:
    _make_db(db_path, 87)
    marker_path(db_path).write_text("../../etc/passwd")
    assert prepare_for_migrations(str(db_path)) is not None


@not_on_windows(POSIX_MODES)
def test_the_copy_is_never_wider_than_0600_even_with_an_open_umask(db_path) -> None:
    _make_db(db_path, 87)
    (db_path.parent / "secrets.key").write_bytes(b"k" * 32)
    previous = os.umask(0)
    try:
        copy = prepare_for_migrations(str(db_path))
    finally:
        os.umask(previous)
    assert stat.S_IMODE(copy.stat().st_mode) == 0o600
    assert stat.S_IMODE(key_copy_path(copy).stat().st_mode) == 0o600
    assert stat.S_IMODE(marker_path(db_path).stat().st_mode) == 0o600


def test_the_addon_keeps_copies_out_of_home_assistant_backups() -> None:
    manifest = yaml.safe_load((ROOT / "meshloom" / "config.yaml").read_text(encoding="utf-8"))
    patterns = manifest["backup_exclude"]
    name = copy_name("meshcore.db", 87, "5.0.0")
    for candidate in (
        name,
        key_copy_path(Path(name)).name,
        "meshcore.db.copy-in-progress",
        "meshcore.db.copy-in-progress-wal",
        "meshcore.db.copy-in-progress.key",
        "meshcore.db.copy-in-progress.lock",
        "meshcore.db.migration-in-progress",
    ):
        assert any(PurePath("data", candidate).match(pattern) for pattern in patterns)
    assert not any(PurePath("data", "meshcore.db").match(pattern) for pattern in patterns)


# ---------------------------------------------------------------- what the log says (R-04)


def _start_uvicorn(database_path: Path) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "MESHCORE_DATABASE_PATH": str(database_path),
        "MESHCORE_DISABLE_PLUGINS": "true",
        "MESHCORE_LOG_LEVEL": "INFO",
    }
    return subprocess.run(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", "0", "--no-proxy-headers"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_a_failed_start_logs_the_cause_in_full(tmp_path) -> None:
    # A folder where the database should be: sqlite3 cannot open it.
    path = tmp_path / "meshcore.db"
    path.mkdir()
    result = _start_uvicorn(path)
    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "unable to open database file" in output
    assert "[truncated:" not in output


STUCK_STARTS = {
    "blocked_thread": """
    import threading
    asyncio.ensure_future(asyncio.to_thread(threading.Event().wait))
    await asyncio.sleep(0.2)
    raise RuntimeError("late boom")
""",
    "busy_connection": """
    from app.database import db
    asyncio.ensure_future(db.conn.execute(
        "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT count(*) FROM c"
    ))
    await asyncio.sleep(0.2)
    raise RuntimeError("late boom")
""",
    "cancelled": """
    raise asyncio.CancelledError()
""",
}


@pytest.mark.parametrize("case", sorted(STUCK_STARTS))
def test_a_start_that_fails_and_stays_stuck_still_ends(tmp_path, case) -> None:
    script = f"""
import asyncio
import uvicorn
import app.main as main
import app.plugins.lifecycle as lifecycle

main._FAILED_START_EXIT_SECONDS = 3.0
main._FAILED_START_CLOSE_SECONDS = 1.0


async def boom(*args, **kwargs):{STUCK_STARTS[case]}

lifecycle.start = boom
uvicorn.run(main.app, port=0)
"""
    env = {**os.environ, "MESHCORE_DATABASE_PATH": str(tmp_path / "meshcore.db")}
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 3, result.stderr[-500:]


@not_on_windows("terminate() ends the process at once there")
def test_a_normal_shutdown_does_not_arm_the_forced_exit(tmp_path) -> None:
    script = """
import uvicorn
import app.main as main

main._FAILED_START_EXIT_SECONDS = 0.1
real = main._arm_failed_start_exit
main._arm_failed_start_exit = lambda: print("ARMED", flush=True) or real()
uvicorn.run(main.app, port=0)
"""
    env = {
        **os.environ,
        "MESHCORE_DATABASE_PATH": str(tmp_path / "meshcore.db"),
        "MESHCORE_DISABLE_PLUGINS": "true",
    }
    process = subprocess.Popen(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    assert process.stdout is not None
    guard = threading.Timer(60, process.kill)
    guard.start()
    try:
        for line in process.stdout:
            if "Radio connection monitor started" in line:
                break
        time.sleep(1)  # Past the yield of the lifespan.
        process.send_signal(signal.SIGTERM)
    finally:
        guard.cancel()
    output, _ = process.communicate(timeout=60)
    # uvicorn raises the signal it caught again once it has shut down.
    assert process.returncode in (0, -signal.SIGTERM)
    assert "ARMED" not in output


def test_a_newer_schema_logs_one_clear_line_and_no_traceback(tmp_path) -> None:
    path = tmp_path / "meshcore.db"
    _make_db(path, LATEST + 1)
    before = _digest(path)
    result = _start_uvicorn(path)
    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert f"at schema {LATEST + 1}, newer than this version" in output
    assert "Traceback" not in output
    assert _digest(path) == before


def test_the_docker_image_never_syncs_and_works_for_any_uid() -> None:
    """R-01, R-06: ``uv run`` would install the dev group, and needs a cache it can create."""
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    final = dockerfile[dockerfile.rindex("\nFROM ") :]
    assert "ENV UV_NO_SYNC=1" in final
    assert re.search(r"ENV UV_CACHE_DIR=/tmp/", final)


def test_prepare_runs_off_the_event_loop_thread(db_path, monkeypatch) -> None:
    _make_db(db_path, LATEST)
    seen: list[int] = []
    real = database_copy.prepare_for_migrations

    def spy(path: str):
        seen.append(threading.get_ident())
        return real(path)

    monkeypatch.setattr("app.database.prepare_for_migrations", spy)

    async def run() -> None:
        database = Database(str(db_path))
        await database.connect()
        await database.disconnect()
        seen.append(threading.get_ident())

    asyncio.run(run())
    assert seen[0] != seen[1]
