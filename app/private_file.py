"""Files only the server's account reads: the secrets key and its copies."""

import csv
import logging
import os
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

# Without it Windows opens the descriptor in text mode and writes 0x0A as 0x0D 0x0A.
_O_BINARY = getattr(os, "O_BINARY", 0)
# Well-known SIDs, whatever the language of Windows: SYSTEM and Administrators.
_WINDOWS_TRUSTED_SIDS = ("S-1-5-18", "S-1-5-32-544")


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


def _restrict_on_windows(path: Path) -> None:
    """Replace the inherited access list with this account, SYSTEM and Administrators.

    The mode given to ``os.open`` means nothing on Windows. Best effort: the folder's own
    access list still applies when this fails."""
    try:
        rows = list(
            csv.reader(_run_system32("whoami.exe", "/user", "/fo", "csv", "/nh").split("\n"))
        )
        sids = dict.fromkeys((rows[0][1].strip(), *_WINDOWS_TRUSTED_SIDS))
        grants = [f"*{sid}:F" for sid in sids]
        # First flag what comes from the folder as inherited: some folders' entries are not,
        # and "/inheritance:r" would then keep them.
        _run_system32("icacls.exe", str(path), "/reset", "/q")
        _run_system32("icacls.exe", str(path), "/inheritance:r", "/grant:r", *grants, "/q")
    except (OSError, subprocess.SubprocessError, IndexError) as exc:
        logger.warning("Could not restrict access to %s (%s)", path.name, type(exc).__name__)


def write_private(path: Path, data: bytes) -> None:
    """A new file holding exactly ``data``, mode ``0600`` from its first byte (on
    Windows, an access list set before the first byte). ``FileExistsError`` when there
    is one already."""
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
