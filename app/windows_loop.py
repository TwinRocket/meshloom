"""The asyncio event loop on Windows: which one runs, and how to start with the right one.

MQTT (aiomqtt, paho-mqtt) needs a selector event loop; uvicorn starts a
``ProactorEventLoop`` on Windows. ``--loop asyncio:SelectorEventLoop`` is the supported
way to get the other one (uvicorn takes any ``module:factory``; its older
``--loop none`` keeps the Proactor loop since 0.36). A selector loop cannot run asyncio
subprocesses on Windows: only the Linux package updater uses them
(``app/services/update_apply.py``), behind a check for its systemd unit.
"""

import asyncio
import logging
import sys

logger = logging.getLogger(__name__)

SELECTOR_LOOP_OPTION = "--loop asyncio:SelectorEventLoop"


def running_on_proactor() -> bool:
    """Whether the running loop is the Windows one that MQTT cannot use."""
    if sys.platform != "win32":
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    return isinstance(loop, asyncio.ProactorEventLoop)


def warn_if_mqtt_cannot_run() -> None:
    """Called at startup: uvicorn imports the app before its loop runs."""
    if running_on_proactor():
        logger.warning(
            "MQTT cannot run with the event loop uvicorn uses by default on Windows. "
            "If you use MQTT, restart with: uv run uvicorn app.main:app %s",
            SELECTOR_LOOP_OPTION,
        )
