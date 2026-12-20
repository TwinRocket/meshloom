"""Which isolation backend this server gives its plugin children.

| Server | Backend |
|---|---|
| Linux, root holding what `root_can_switch_uid()` lists, `meshloom-plugin` exists | `setuid` |
| Linux, not root but `CAP_SETUID` and `CAP_SETGID` effective (Docker with `MESHLOOM_RUN_AS_USER`), `meshloom-plugin` exists | `setuid` |
| Linux, root, no such account or without those capabilities (`--cap-drop ALL`) | `bwrap` if its self-test passes, else `none` |
| Linux, not root without those capabilities (deb/rpm, RPi image, source) | `bwrap` if its self-test passes, else `none` |
| not Linux (macOS: development only) | `none` |

Detected once per process (`current()`), never silently: the level is logged at
INFO, every fallback at WARNING with its reason, and `none` with one warning
that plugins run with hooks only, naming the cause (`Selection.reason`: bubblewrap
missing, or installed but refused by the system), which `/api/health` reports as
`plugins_isolation_reason`.
"""

import logging
import os
import shutil
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from app.plugins.isolation import bwrap as bwrap_backend
from app.plugins.isolation.base import ACCOUNT, IsolationBackend
from app.plugins.isolation.none import NoneBackend

if TYPE_CHECKING:
    from pwd import struct_passwd

logger = logging.getLogger(__name__)

# Why the level is `none`, as `/api/health` reports it (`plugins_isolation_reason`):
# Settings → Extensions maps it to one sentence. None for any other level.
NoneReason = Literal["not_linux", "bwrap_missing", "bwrap_refused"]


@dataclass(frozen=True)
class Selection:
    backend: IsolationBackend
    # Why each better backend was not taken, in the order they were tried.
    fallbacks: tuple[str, ...] = field(default_factory=tuple)
    # Hardening the chosen backend runs without, and why (bwrap too old for
    # `--disable-userns`, no seccomp table): logged at WARNING too.
    warnings: tuple[str, ...] = field(default_factory=tuple)
    # Level `none` only: bubblewrap missing, or installed but refused by the system.
    reason: NoneReason | None = None

    @property
    def level(self) -> str:
        return self.backend.level


# `pwd`, `os.geteuid` and the `setuid` module do not exist on Windows, where this module
# is imported all the same: they are looked up once the platform is known to be Linux.


def _geteuid() -> int:
    return os.geteuid()


def _getpwnam(name: str) -> "struct_passwd":
    import pwd

    return pwd.getpwnam(name)


def _setuid_backend(uid: int, gid: int) -> IsolationBackend:
    from app.plugins.isolation.setuid import SetuidBackend

    return SetuidBackend(uid, gid)


def _account(getpwnam: "Callable[[str], struct_passwd]") -> tuple[int, int] | None:
    try:
        entry = getpwnam(ACCOUNT)
    except KeyError:
        return None
    if entry.pw_uid == 0 or entry.pw_gid == 0:
        return None
    return entry.pw_uid, entry.pw_gid


CAP_CHOWN = 0
CAP_DAC_OVERRIDE = 1
CAP_FOWNER = 3
CAP_KILL = 5
CAP_SETGID = 6
CAP_SETUID = 7


def effective_capabilities(status_path: str = "/proc/self/status") -> int:
    """This process's effective capability mask (0 when unreadable)."""
    try:
        with open(status_path, encoding="ascii") as fh:
            for line in fh:
                if line.startswith("CapEff:"):
                    return int(line.split()[1], 16)
    except (OSError, ValueError, IndexError):
        pass
    return 0


def can_switch_uid(caps: int) -> bool:
    """Enough to run children under other uids. No `CAP_KILL`: a helper running as
    the instance uid signals its children (`SetuidBackend.signal_group`)."""
    return all(caps >> bit & 1 for bit in (CAP_SETUID, CAP_SETGID))


def root_can_switch_uid(caps: int) -> bool:
    """What `SetuidBackend` uses when the server runs as root: it chowns the work
    directory, removes what the child left and signals it itself, with no helper.
    Root without them (`--cap-drop ALL`) would announce a level it cannot run."""
    needed = (CAP_CHOWN, CAP_DAC_OVERRIDE, CAP_FOWNER, CAP_KILL, CAP_SETGID, CAP_SETUID)
    return all(caps >> bit & 1 for bit in needed)


def detect(
    *,
    platform: str = sys.platform,
    geteuid: Callable[[], int] = _geteuid,
    capabilities: Callable[[], int] = effective_capabilities,
    getpwnam: "Callable[[str], struct_passwd]" = _getpwnam,
    which: Callable[[str], str | None] = shutil.which,
    bwrap_probe: Callable[
        [str], tuple[IsolationBackend | None, tuple[str, ...]]
    ] = bwrap_backend.probe,
) -> Selection:
    """Pick the backend for this machine. Every probe is injectable for the tests."""
    if not platform.startswith("linux"):
        return Selection(NoneBackend(), ("OS isolation needs Linux",), reason="not_linux")
    fallbacks: list[str] = []
    if geteuid() == 0:
        account = _account(getpwnam)
        if account is None:
            fallbacks.append(f"running as root but the account {ACCOUNT} does not exist")
        elif root_can_switch_uid(capabilities()):
            return Selection(_setuid_backend(*account))
        else:
            fallbacks.append(
                "running as root without the capabilities to run plugins under other uids "
                "(CAP_CHOWN, CAP_DAC_OVERRIDE, CAP_FOWNER, CAP_KILL, CAP_SETGID, CAP_SETUID)"
            )
    elif can_switch_uid(capabilities()):
        account = _account(getpwnam)
        if account is not None and account[0] != geteuid():
            return Selection(_setuid_backend(*account))
        fallbacks.append(
            f"CAP_SETUID and CAP_SETGID held but the account {ACCOUNT} does not exist "
            "or is the server's own"
        )
    path = which("bwrap")
    if path is None:
        fallbacks.append("bwrap is not installed")
        return Selection(NoneBackend(), tuple(fallbacks), reason="bwrap_missing")
    backend, notes = bwrap_probe(path)
    if backend is not None:
        return Selection(backend, tuple(fallbacks), notes)
    fallbacks.extend(notes)
    return Selection(NoneBackend(), tuple(fallbacks), reason="bwrap_refused")


_NONE_HINTS: dict[NoneReason | None, str] = {
    "not_linux": "OS isolation needs Linux",
    "bwrap_missing": "Install bubblewrap, or run the image as root with the {account} account, "
    "to isolate them",
    "bwrap_refused": "bubblewrap is installed but the system refused its sandbox (user "
    "namespaces restricted, as by AppArmor on Ubuntu 24.04 and later, or disabled in the "
    "kernel; the line above has its own error)",
}


def log_selection(selection: Selection) -> None:
    for reason in selection.fallbacks:
        logger.warning("Plugin isolation fallback: %s", reason)
    for reason in selection.warnings:
        logger.warning("Plugin isolation hardening: %s", reason)
    if selection.level == "none":
        hint = _NONE_HINTS.get(selection.reason, _NONE_HINTS["bwrap_missing"])
        logger.warning(
            "Plugin isolation: none (hooks only, no OS isolation): a hostile plugin could "
            "read the database and the code. %s (docs/user/en/deep/plugins.md).",
            hint.format(account=ACCOUNT),
        )
    else:
        logger.info("Plugin isolation: %s (%s)", selection.level, selection.backend.label)


_lock = threading.Lock()
_current: Selection | None = None


def current() -> Selection:
    """The process-wide selection: detected and logged on the first call, then cached."""
    global _current
    with _lock:
        if _current is None:
            _current = detect()
            log_selection(_current)
        return _current


def reset_for_tests() -> None:
    global _current
    with _lock:
        _current = None
