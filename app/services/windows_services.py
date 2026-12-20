"""The services the Windows installer adds, seen from the app: are they there, start one.

The app runs as ``NT SERVICE\\Meshloom`` and may only query and start them. Starting one is
the whole message: no argument is passed, and what each does is fixed in its own command
line. Calls go straight to the service manager (advapi32): no shell and no ``sc.exe``,
whose output depends on the language of Windows.
"""

from __future__ import annotations

import sys
from typing import Literal

UPDATE_SERVICE = "MeshloomUpdate"
# Constant names, looked up: a requested channel never builds a service name.
CHANNEL_SERVICES = {"stable": "MeshloomChannelStable", "beta": "MeshloomChannelBeta"}

ServiceErrorCode = Literal[
    "updater_missing",
    "updater_disabled",
    "updater_refused",
    "updater_failed",
    "already_running",
    "blocked_by_windows",
]

# winerror.h
_ERROR_ACCESS_DENIED = 5
_ERROR_SERVICE_ALREADY_RUNNING = 1056
_ERROR_SERVICE_DOES_NOT_EXIST = 1060
_SERVICE_STOPPED = 1

_CODES: dict[int, ServiceErrorCode] = {
    2: "updater_missing",  # the program of the service is gone
    3: "updater_missing",
    _ERROR_SERVICE_DOES_NOT_EXIST: "updater_missing",
    1072: "updater_missing",  # marked for deletion
    1058: "updater_disabled",
    _ERROR_ACCESS_DENIED: "updater_refused",
    _ERROR_SERVICE_ALREADY_RUNNING: "already_running",
    225: "blocked_by_windows",  # antivirus
    226: "blocked_by_windows",
    577: "blocked_by_windows",  # no valid signature
    1260: "blocked_by_windows",  # group policy
    4551: "blocked_by_windows",  # Smart App Control and other application control
    4556: "blocked_by_windows",
    4557: "blocked_by_windows",
    4558: "blocked_by_windows",
    4559: "blocked_by_windows",
}
_DETAILS: dict[ServiceErrorCode, str] = {
    "updater_missing": "the service {name} is missing; run Meshloom-Setup.exe again",
    "updater_disabled": "the service {name} is disabled on this computer",
    "updater_refused": "Windows does not let Meshloom start the service {name}",
    "updater_failed": "the service {name} did not start",
    "already_running": "the service {name} is already running",
    "blocked_by_windows": "Windows blocked the program of the service {name}",
}


class ServiceError(RuntimeError):
    """``code`` is what the interface translates; the text is the English detail."""

    def __init__(self, name: str, code: ServiceErrorCode, error: int | None = None) -> None:
        detail = _DETAILS[code].format(name=name)
        super().__init__(detail if error is None else f"{detail} (Windows error {error})")
        self.code: ServiceErrorCode = code


def updater_present() -> bool:
    """True when the three services exist, whether or not they would start."""
    return all(
        _query(name)[0] not in (_ERROR_SERVICE_DOES_NOT_EXIST, 1072)
        for name in (UPDATE_SERVICE, *CHANNEL_SERVICES.values())
    )


def start(name: str) -> None:
    """Start a service. Can take 30 seconds: call it from a thread."""
    error = _start(name)
    if error:
        raise ServiceError(name, _CODES.get(error, "updater_failed"), error)


def stopped(name: str) -> bool:
    """True only when Windows says so: an unreadable state is not a stopped service."""
    error, state = _query(name)
    return error == 0 and state == _SERVICE_STOPPED


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _SC_MANAGER_CONNECT = 0x0001
    _SERVICE_QUERY_STATUS = 0x0004
    _SERVICE_START = 0x0010

    class _ServiceStatus(ctypes.Structure):
        _fields_ = [
            ("dwServiceType", wintypes.DWORD),
            ("dwCurrentState", wintypes.DWORD),
            ("dwControlsAccepted", wintypes.DWORD),
            ("dwWin32ExitCode", wintypes.DWORD),
            ("dwServiceSpecificExitCode", wintypes.DWORD),
            ("dwCheckPoint", wintypes.DWORD),
            ("dwWaitHint", wintypes.DWORD),
        ]

    # By name: ctypes looks for a system DLL in System32 only with this flag.
    _LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x0800
    _advapi32 = ctypes.WinDLL(
        "advapi32.dll", use_last_error=True, winmode=_LOAD_LIBRARY_SEARCH_SYSTEM32
    )
    _advapi32.OpenSCManagerW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
    _advapi32.OpenSCManagerW.restype = wintypes.HANDLE
    _advapi32.OpenServiceW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD]
    _advapi32.OpenServiceW.restype = wintypes.HANDLE
    _advapi32.StartServiceW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID]
    _advapi32.StartServiceW.restype = wintypes.BOOL
    _advapi32.QueryServiceStatus.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ServiceStatus)]
    _advapi32.QueryServiceStatus.restype = wintypes.BOOL
    _advapi32.CloseServiceHandle.argtypes = [wintypes.HANDLE]
    _advapi32.CloseServiceHandle.restype = wintypes.BOOL

    def _on_service(name: str, access: int, status: _ServiceStatus | None) -> int:
        """Query the service into ``status``, or start it. Returns the Windows error, 0 if none."""
        manager = _advapi32.OpenSCManagerW(None, None, _SC_MANAGER_CONNECT)
        if not manager:
            return ctypes.get_last_error()
        try:
            service = _advapi32.OpenServiceW(manager, name, access)
            if not service:
                return ctypes.get_last_error()
            try:
                if status is None:
                    done = _advapi32.StartServiceW(service, 0, None)
                else:
                    done = _advapi32.QueryServiceStatus(service, ctypes.byref(status))
                return 0 if done else ctypes.get_last_error()
            finally:
                _advapi32.CloseServiceHandle(service)
        finally:
            _advapi32.CloseServiceHandle(manager)

    def _query(name: str) -> tuple[int, int]:
        """``(Windows error, state)``."""
        status = _ServiceStatus()
        error = _on_service(name, _SERVICE_QUERY_STATUS, status)
        return error, status.dwCurrentState

    def _start(name: str) -> int:
        return _on_service(name, _SERVICE_START, None)

else:

    def _query(name: str) -> tuple[int, int]:
        return _ERROR_SERVICE_DOES_NOT_EXIST, 0

    def _start(name: str) -> int:
        return _ERROR_SERVICE_DOES_NOT_EXIST
