"""What the tests skip on Windows, and why: the one place to look for it.

``not_on_windows(reason)`` marks a test, a class or a module (``pytestmark``).
``skip_module_on_windows(reason)`` is for a module that cannot even be imported there;
call it under ``if WINDOWS:`` before the POSIX-only imports. Only for what Windows really
lacks: a test that fails there for another reason has found a bug.
"""

import os
import sys
from typing import NoReturn

import pytest

WINDOWS = sys.platform == "win32"

NO_PLUGINS = "no plugins on Windows"
POSIX_MODES = "POSIX file modes"
LINUX_SCRIPTS = "runs the Linux install, packaging or release scripts"


def not_on_windows(reason: str) -> pytest.MarkDecorator:
    return pytest.mark.skipif(WINDOWS, reason=reason)


def skip_module_on_windows(reason: str) -> NoReturn:
    pytest.skip(reason, allow_module_level=True)


def is_root() -> bool:
    """Root ignores the permission bits. Never true on Windows, which has none."""
    return hasattr(os, "geteuid") and os.geteuid() == 0
