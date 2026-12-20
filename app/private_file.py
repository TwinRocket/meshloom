"""Files only the server's account reads: the secrets key and its copies."""

import contextlib
import csv
import errno
import logging
import os
import re
import secrets
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

# Without it Windows opens the descriptor in text mode and writes 0x0A as 0x0D 0x0A.
_O_BINARY = getattr(os, "O_BINARY", 0)
# Well-known SIDs, whatever the language of Windows: SYSTEM and Administrators.
_WINDOWS_TRUSTED_SIDS = ("S-1-5-18", "S-1-5-32-544")
# How an access list in SDDL names them, and the two other service accounts.
_SDDL_ALIASES = {"S-1-5-18": "SY", "S-1-5-32-544": "BA", "S-1-5-19": "LS", "S-1-5-20": "NS"}
# What a missing, failing or unreadable system tool raises.
_WINDOWS_ERRORS = (OSError, subprocess.SubprocessError, IndexError, UnicodeError)


def _run_system32(tool: str, *args: str) -> str:
    """Output of a tool of System32, found by its full path and run without a console."""
    folder = Path(os.environ.get("SYSTEMROOT") or r"C:\Windows") / "System32"
    done = subprocess.run(
        [str(folder / tool), *args],
        check=True,
        capture_output=True,
        timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return done.stdout.decode("ascii", "replace")


def _trusted_sids() -> list[str]:
    """This account, SYSTEM and Administrators."""
    rows = list(csv.reader(_run_system32("whoami.exe", "/user", "/fo", "csv", "/nh").split("\n")))
    return list(dict.fromkeys((rows[0][1].strip(), *_WINDOWS_TRUSTED_SIDS)))


def _set_access_list(path: Path, sids: list[str]) -> None:
    # First flag what comes from the folder as inherited: some folders' entries are not,
    # and "/inheritance:r" would then keep them.
    _run_system32("icacls.exe", str(path), "/reset", "/q")
    grants = [f"*{sid}:F" for sid in sids]
    _run_system32("icacls.exe", str(path), "/inheritance:r", "/grant:r", *grants, "/q")


def _restrict_on_windows(path: Path) -> None:
    """Replace the inherited access list with this account, SYSTEM and Administrators.

    The mode given to ``os.open`` means nothing on Windows. Best effort: the folder's own
    access list still applies when this fails."""
    try:
        _set_access_list(path, _trusted_sids())
    except _WINDOWS_ERRORS as exc:
        logger.warning("Could not restrict access to %s (%s)", path.name, type(exc).__name__)


def _open_to_others(sddl: str, sids: list[str]) -> bool:
    """Whether an access list, in SDDL, gives any right to an account outside ``sids``."""
    if "NO_ACCESS_CONTROL" in sddl:
        return True
    # The last field of an entry is its account; the types that allow end with A.
    allowed = re.findall(r"\(\w*A;[^;]*;[^;]*;[^;]*;[^;]*;([^;)]+)", sddl)
    trusted = set(sids)
    for sid in sids:
        # SDDL abbreviates the well-known accounts.
        alias = _SDDL_ALIASES.get(sid)
        if alias is None and sid.startswith("S-1-5-21-") and sid.endswith("-500"):
            alias = "LA"
        if alias is not None:
            trusted.add(alias)
    return not trusted.issuperset(allowed)


def tighten_on_windows(path: Path) -> None:
    """Restrict an existing private file that other accounts may open. Best effort.

    An access list that is already narrow enough is left as it is."""
    try:
        sids = _trusted_sids()
        with tempfile.TemporaryDirectory() as folder:
            saved = Path(folder) / "acl"
            _run_system32("icacls.exe", str(path), "/save", str(saved), "/q")
            # Two lines: the name of the file, then its access list.
            sddl = saved.read_text(encoding="utf-16-le").splitlines()[1]
        if not _open_to_others(sddl, sids):
            return
        _set_access_list(path, sids)
    except _WINDOWS_ERRORS as exc:
        logger.warning(
            "Could not check or restrict access to %s (%s)", path.name, type(exc).__name__
        )
        return
    logger.warning("Other accounts had access to %s: access restricted", path.name)


def _write_new(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_BINARY, 0o600)
    try:
        if os.name == "nt":
            _restrict_on_windows(path)
        remaining = memoryview(data)
        while remaining:
            remaining = remaining[os.write(fd, remaining) :]
        os.fsync(fd)
    finally:
        os.close(fd)


def write_private(path: Path, data: bytes) -> None:
    """A new file holding exactly ``data``, mode ``0600`` from its first byte (on
    Windows, an access list set before the first byte). ``FileExistsError`` when there
    is one already.

    Setting the access list takes a moment, so on Windows the file is prepared under a
    temporary name and appears under its own only once complete."""
    if os.name != "nt":
        _write_new(path, data)
        return
    if os.path.lexists(path):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(path))
    temporary = path.with_name(f"{path.name}.{secrets.token_hex(8)}.tmp")
    try:
        _write_new(temporary, data)
        # On Windows a rename never replaces a file: it raises FileExistsError.
        os.rename(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)
        raise
