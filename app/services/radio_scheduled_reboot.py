"""Scheduled daily radio reboot (Settings → Radio → Advanced).

Off by default (``app_settings.radio_scheduled_reboot_enabled``). When on, the radio
is rebooted once a day at ``radio_scheduled_reboot_time`` (host local ``HH:MM``,
DST-correct through ``update_window.local_wall_clock``). It helps a radio whose
firmware or Wi-Fi link degrades after days of uptime: a fresh boot rejoins the
network and starts clean.

The reboot is a planned one (``note_expected_reboot("scheduled")``): for
``EXPECTED_REBOOT_GRACE_SECONDS`` reconnect errors stay quiet, no ``radio_offline``
notification is sent, health says ``radio_state: "rebooting"``, and setup runs
again once the radio is back.

It is sent only while the radio is connected with setup complete, connection
wanted and no other planned reboot running. The loop wakes every
``CHECK_INTERVAL_SECONDS``; the reboot is due from the configured minute for
``DUE_WINDOW`` and at most once per local calendar day (kept in memory). Only a
slot that starts after the loop armed counts: it arms when it first sees the
option on with a given time, so turning the option on, changing the time or
restarting Meshloom inside a window never reboots at once, and a restart right
after the reboot never sends a second one. A time missed because the radio was
away, busy or Meshloom was down is skipped, never caught up later in the day.
The window is cut at midnight for a time just before it. A radio that has
dropped off the network cannot be reached: this does not bring back a radio
that is already unreachable.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta

from app.services.radio_lifecycle import expected_reboot_reason
from app.services.update_window import local_wall_clock, parse_hhmm

logger = logging.getLogger(__name__)

CHECK_INTERVAL_SECONDS = 30
# How long after the configured minute the reboot may still be sent (a busy radio
# lock or a slow pass must not skip the day).
DUE_WINDOW = timedelta(minutes=10)
RADIO_LOCK_TIMEOUT_SECONDS = 30

_task: asyncio.Task | None = None
_last_reboot_day: date | None = None
# (time, instant) the loop armed at: a slot that started before it is not due.
_armed: tuple[str, datetime] | None = None


def due_day(
    now: datetime, hhmm: str, last_day: date | None, armed_at: datetime | None = None
) -> date | None:
    """The local calendar day whose reboot is due at ``now``, or None.

    ``now`` may be naive (host wall clock) or aware. Due from ``hhmm`` that day for
    ``DUE_WINDOW``, unless that day already had its reboot (``last_day``) or the
    slot started before ``armed_at``.
    """
    local = now.astimezone()
    hour, minute = parse_hhmm(hhmm)
    target = local_wall_clock(local, hour, minute)
    if not target <= local < target + DUE_WINDOW:
        return None
    if armed_at is not None and target < armed_at.astimezone():
        return None
    if last_day == local.date():
        return None
    return local.date()


def _manager():
    from app.services.radio_runtime import radio_runtime

    return radio_runtime.manager


def _skip_reason(manager) -> str | None:
    if not getattr(manager, "connection_desired", True):
        return "the connection is paused"
    if expected_reboot_reason(manager) is not None:
        return "another planned reboot is running"
    if not manager.is_connected:
        return "the radio is not connected"
    if not manager.is_setup_complete:
        return "the radio setup is not complete"
    return None


async def reboot_now(hhmm: str) -> bool:
    """Send the scheduled reboot if the radio can take it; True when sent."""
    manager = _manager()
    if (reason := _skip_reason(manager)) is not None:
        logger.info("Scheduled radio reboot at %s skipped: %s", hhmm, reason)
        return False
    try:
        async with asyncio.timeout(RADIO_LOCK_TIMEOUT_SECONDS):
            async with manager.radio_operation("scheduled_reboot") as mc:
                # Checked again under the lock: a reconnect or a clock fix may have
                # run while we waited for it.
                if (reason := _skip_reason(manager)) is not None:
                    logger.info("Scheduled radio reboot at %s skipped: %s", hhmm, reason)
                    return False
                logger.info("Rebooting the radio for its daily schedule (%s)", hhmm)
                await mc.commands.reboot()
                manager.note_expected_reboot("scheduled")
    except TimeoutError:
        logger.warning("Scheduled radio reboot at %s skipped: the radio stayed busy", hhmm)
        return False
    except Exception as exc:
        logger.warning("Scheduled radio reboot at %s failed: %s", hhmm, exc)
        return False
    return True


async def check_once(now: datetime | None = None) -> bool:
    """One pass of the loop: reboot if it is due. True when a reboot was sent."""
    global _last_reboot_day, _armed
    from app.repository import AppSettingsRepository

    settings = await AppSettingsRepository.get()
    if not settings.radio_scheduled_reboot_enabled:
        _armed = None
        return False
    hhmm = settings.radio_scheduled_reboot_time
    now = now or datetime.now()
    if _armed is None or _armed[0] != hhmm:
        _armed = (hhmm, now.astimezone())
    day = due_day(now, hhmm, _last_reboot_day, _armed[1])
    if day is None:
        return False
    sent = await reboot_now(hhmm)
    if sent:
        _last_reboot_day = day
    return sent


async def _loop() -> None:
    while True:
        try:
            await check_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Scheduled radio reboot check failed")
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)


def start_scheduled_reboot() -> None:
    global _task
    if _task is None or _task.done():
        _task = asyncio.create_task(_loop())
        logger.info("Started scheduled radio reboot check (every %ds)", CHECK_INTERVAL_SECONDS)


async def stop_scheduled_reboot() -> None:
    global _task
    if _task is None:
        return
    _task.cancel()
    try:
        await _task
    except asyncio.CancelledError:
        pass
    _task = None
