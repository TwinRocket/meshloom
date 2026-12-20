"""Which releases this install follows (stable or beta), and the request to change it.

The channel belongs to the machine, never to the database: the package source
(``install_kind.package_channel()``) for a package, the root helper's ``channel.json``
for Docker and Windows. Same trust boundary as ``update_apply.py``: the app touches an empty trigger
file, root reads nothing from it and publishes ``channel.json``, which the app only reads.
A switch installs nothing and never goes back to an older version.

What the app remembers lives in its own ``update-channel.json``, next to
``update-attempt.json``: the last request, and whether an administrator chose the beta in
the app. Nothing installs on its own on the beta without that choice, because a machine
can be there for another reason (the pre-release installer, a source edited by hand).
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Literal

from app.services import install_kind, update_apply, windows_services

logger = logging.getLogger(__name__)

UpdateChannel = Literal["stable", "beta"]
ChannelUnavailableReason = Literal[
    "install_kind",
    "helper_disabled",
    "helper_outdated",
    "armhf",
    "custom_source",
    "unsigned_source",
    "no_source",
    "unknown",
]
ChannelFailure = Literal["start_failed", "refused", "timeout"]

CHANNELS: tuple[UpdateChannel, ...] = ("stable", "beta")
# What the root helpers write in ``reason``; anything else reads as "unknown".
_HELPER_REASONS: dict[str, ChannelUnavailableReason] = {
    "armhf": "armhf",
    "custom_source": "custom_source",
    "unsigned_source": "unsigned_source",
    "no_source": "no_source",
}
CHANNEL_FILE_NAME = "channel.json"
RECORD_FILE_NAME = "update-channel.json"
# A helper waits up to 20 s for a running update before it refuses.
CHANGE_TIMEOUT_SECONDS = 45
# A failed request is shown this long, then forgotten.
FAILURE_SHOWN_SECONDS = 600
MAX_ERROR_CHARS = 300
TIMEOUT_MESSAGE = (
    "The update helper did not answer. This channel may be locked on the machine, "
    "or the channel units are not running."
)


class ChannelNotSupported(Exception):
    """This install offers no channel choice."""


class ChannelChangeBusy(Exception):
    """A channel change is already pending."""


@dataclass(frozen=True)
class HostChannel:
    """``channel.json``, once checked."""

    channel: UpdateChannel | None
    supported: bool
    reason: ChannelUnavailableReason | None
    error: str | None
    updated_at: int | None


@dataclass(frozen=True)
class ChannelView:
    channel: UpdateChannel | None
    choice_supported: bool
    unavailable_reason: ChannelUnavailableReason | None


@dataclass(frozen=True)
class ChannelRecord:
    """The app's own memory. ``seen_*`` is what ``channel.json`` said at the request."""

    beta_confirmed: bool = False
    requested: UpdateChannel | None = None
    requested_at: int | None = None
    error: str | None = None
    code: update_apply.UpdateErrorCode | None = None
    seen_error: str | None = None
    seen_updated_at: int | None = None


@dataclass(frozen=True)
class ChannelChange:
    state: Literal["idle", "pending", "failed"] = "idle"
    channel: UpdateChannel | None = None
    failure: ChannelFailure | None = None
    message: str | None = None
    code: update_apply.UpdateErrorCode | None = None


def _as_channel(value: Any) -> UpdateChannel | None:
    return next((channel for channel in CHANNELS if channel == value), None)


def _as_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _as_error(value: Any) -> str | None:
    return value.strip()[:MAX_ERROR_CHARS] or None if isinstance(value, str) else None


def host_channel_path() -> Path:
    """Next to ``status.json``, in the directory only root writes."""
    return update_apply.status_path().with_name(CHANNEL_FILE_NAME)


def record_path() -> Path:
    return update_apply.attempt_path().with_name(RECORD_FILE_NAME)


def read_host_channel() -> HostChannel | None:
    """None when the helper is too old to publish it, or the file cannot be read."""
    data = update_apply.read_json_object(host_channel_path())
    if data is None or _as_int(data.get("schema")) != 1:
        return None
    channel = _as_channel(data.get("channel"))
    supported = data.get("supported") is True and channel is not None
    reason: ChannelUnavailableReason | None = None
    if not supported:
        told = data.get("reason")
        reason = _HELPER_REASONS.get(told, "unknown") if isinstance(told, str) else "unknown"
    return HostChannel(
        channel=channel,
        supported=supported,
        reason=reason,
        error=_as_error(data.get("error")),
        updated_at=_as_int(data.get("updated_at")),
    )


def channel_view() -> ChannelView:
    kind, helper = install_kind.detect_install_kind()
    if kind not in ("package", "compose", "windows"):
        return ChannelView(None, False, "install_kind")
    host = read_host_channel()
    if kind == "package":
        suite = install_kind.package_channel()
        channel: UpdateChannel | None = "beta" if suite == "testing" else suite
    else:
        channel = host.channel if host is not None else None
    if not helper:
        if install_kind.helper_disabled():
            return ChannelView(channel, False, "helper_disabled")
        # On Windows the services are part of the installation: the installer puts them back.
        return ChannelView(
            channel, False, "helper_outdated" if kind == "windows" else "install_kind"
        )
    if host is None:
        return ChannelView(channel, False, "helper_outdated")
    if not host.supported:
        return ChannelView(channel, False, host.reason)
    if channel is None:
        return ChannelView(None, False, "no_source")
    return ChannelView(channel, True, None)


def effective_channel() -> UpdateChannel | None:
    return channel_view().channel


def read_record() -> ChannelRecord:
    """An unreadable or malformed file is an empty record: the beta is not confirmed."""
    data = update_apply.read_json_object(record_path()) or {}
    requested = _as_channel(data.get("requested"))
    requested_at = _as_int(data.get("requested_at"))
    confirmed = data.get("beta_confirmed") is True
    if requested is None or requested_at is None:
        return ChannelRecord(beta_confirmed=confirmed)
    return ChannelRecord(
        beta_confirmed=confirmed,
        requested=requested,
        requested_at=requested_at,
        error=_as_error(data.get("error")),
        code=update_apply.as_error_code(data.get("code")),
        seen_error=_as_error(data.get("seen_error")),
        seen_updated_at=_as_int(data.get("seen_updated_at")),
    )


def _write_record(record: ChannelRecord) -> None:
    update_apply.write_app_file(record_path(), json.dumps(asdict(record)))


def _change(record: ChannelRecord, channel: UpdateChannel | None) -> ChannelChange:
    if record.requested is None or record.requested_at is None or record.requested == channel:
        return ChannelChange()
    age = int(time.time()) - record.requested_at
    # A clock set back after the request must not leave it pending for ever.
    if not 0 <= age < CHANGE_TIMEOUT_SECONDS + FAILURE_SHOWN_SECONDS:
        return ChannelChange()
    if record.error is not None:
        return ChannelChange("failed", record.requested, "start_failed", record.error, record.code)
    host = read_host_channel()
    # Only an error about this request: an older one stays in the file for a while.
    if (
        host is not None
        and host.error is not None
        and host.updated_at is not None
        and host.updated_at >= record.requested_at - update_apply.STATUS_CLOCK_SKEW_SECONDS
        and (host.updated_at, host.error) != (record.seen_updated_at, record.seen_error)
    ):
        return ChannelChange("failed", record.requested, "refused", host.error)
    if age < CHANGE_TIMEOUT_SECONDS:
        return ChannelChange("pending", record.requested)
    return ChannelChange("failed", record.requested, "timeout", TIMEOUT_MESSAGE)


def settle() -> tuple[ChannelChange, bool]:
    """The state of the last request, and whether the beta was confirmed in the app.

    Forgets a request that is over, and the confirmation once the machine is back on
    stable: a later return to the beta outside the app has to be confirmed again.
    """
    record = read_record()
    channel = effective_channel()
    change = _change(record, channel)
    kept = record
    if change.state == "idle" and record.requested is not None:
        kept = ChannelRecord(beta_confirmed=record.beta_confirmed)
    if channel == "stable" and (change.state != "pending" or change.channel != "beta"):
        kept = replace(kept, beta_confirmed=False)
    if kept != record:
        try:
            _write_record(kept)
        except OSError:
            logger.warning("Could not write %s", record_path())
    return change, kept.beta_confirmed


async def request_channel(channel: UpdateChannel) -> bool:
    """Ask the root helper to follow ``channel``. False when the machine already does.

    Choosing the beta is also what confirms it. Raises ``ChannelNotSupported``,
    ``ChannelChangeBusy`` or ``UpdateApplyBusy``.
    """
    async with update_apply.apply_lock:
        if update_apply.job_is_applying(update_apply.expire_stale_applying_job()):
            raise update_apply.UpdateApplyBusy()
        view = channel_view()
        if not view.choice_supported:
            raise ChannelNotSupported()
        if settle()[0].state == "pending":
            raise ChannelChangeBusy()
        confirmed = channel == "beta"
        if view.channel == channel:
            _write_record(ChannelRecord(beta_confirmed=confirmed))
            return False
        host = read_host_channel()
        record = ChannelRecord(
            beta_confirmed=confirmed,
            requested=channel,
            requested_at=int(time.time()),
            seen_error=host.error if host else None,
            seen_updated_at=host.updated_at if host else None,
        )
        _write_record(record)
        try:
            kind = install_kind.detect_install_kind()[0]
            if kind == "package":
                await update_apply.start_package_channel_helper(channel)
            elif kind == "windows":
                await update_apply.start_windows_channel_helper(channel)
            else:
                update_apply.write_request_file(
                    update_apply.request_path().with_name(
                        update_apply.CHANNEL_REQUEST_NAMES[channel]
                    ),
                    "",
                )
        except Exception as exc:
            # A refused unit (an administrator masked it) is an answer, not a bug: no traceback.
            refused = isinstance(exc, RuntimeError)
            logger.log(
                logging.WARNING if refused else logging.ERROR,
                "Failed to request the %s update channel: %s",
                channel,
                exc,
                exc_info=not refused,
            )
            _write_record(
                replace(
                    record,
                    error=str(exc)[:MAX_ERROR_CHARS] or "unknown error",
                    code=exc.code if isinstance(exc, windows_services.ServiceError) else None,
                )
            )
        return True
