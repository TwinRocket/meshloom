"""Shared send/resend orchestration for outgoing messages."""

import asyncio
import logging
import time as _time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any, NamedTuple

from fastapi import HTTPException
from meshcore import EventType

from app.background_tasks import spawn
from app.data.meshcore_channels import channel_log_label
from app.loop_lock import LoopBoundLock
from app.message_limits import ensure_channel_text_fits, ensure_direct_text_fits
from app.models import ResendChannelMessageResponse
from app.radio import RadioOperationBusyError
from app.region_scope import is_unscoped, normalize_region_scope
from app.repository import (
    AppSettingsRepository,
    ChannelRepository,
    ContactRepository,
    MessageRepository,
)
from app.services import dm_ack_tracker
from app.services.channel_slots import write_channel_slot
from app.services.contact_routes import routes_off_radio
from app.services.flood_scope import set_radio_flood_scope
from app.services.messages import (
    BroadcastFn,
    acknowledge_direct_message,
    broadcast_message,
    build_stored_outgoing_channel_message,
    claim_echo_as_outgoing,
    create_outgoing_channel_message,
    create_outgoing_direct_message,
)

logger = logging.getLogger(__name__)


class _ScopeUnset:
    """Sentinel for "no per-send flood-scope override supplied".

    Distinguishes "caller did not request a per-send scope, so use the channel's
    persisted ``flood_scope_override``" from "caller explicitly requested unscoped
    flood (empty string)". A bare ``None``/``""`` cannot express both states.
    """

    __slots__ = ()


SCOPE_UNSET = _ScopeUnset()

NO_RADIO_RESPONSE_AFTER_SEND_MESSAGE = (
    "Send command was issued to the radio, but no response was heard back. "
    "The message may or may not have sent successfully."
)
NO_RADIO_RESPONSE_AFTER_SEND_DETAIL = {
    "code": "radio_no_response_after_send",
    "message": NO_RADIO_RESPONSE_AFTER_SEND_MESSAGE,
}
# What meshcore puts in the ERROR event it makes itself when the radio did not answer.
_NO_ANSWER_REASONS = ("no_event_received", "timeout")
# The radio refused a direct message and nothing left (``_nothing_was_sent``).
RADIO_REFUSED_MESSAGE_DETAIL = {
    "code": "radio_refused_message",
    "message": "The radio refused this message. It was not sent.",
}
# How CMD_SEND_TXT_MSG is refused: unknown contact (2), no packet could be made (3), and from a
# Meshloom radio proxy text too long (6). Not code 1: that proxy answers it when it cannot tell
# what happened to the message, and an older one whatever happened.
_SEND_REFUSED_CODES = (2, 3, 6)
TrackAckFn = Callable[[str, int, int], bool]
NowFn = Callable[[], float]
OutgoingReservationKey = tuple[str, str, str]
RetryTaskScheduler = Callable[[Any], Any]
# Called just before the radio is asked to transmit (``app/services/send_once.py``): from
# then on the message may be on air, whatever the radio answers.
OnTransmitFn = Callable[[], None]

# Channel echo watchdog: delay before checking for echoes
ECHO_WATCHDOG_DELAY_SECONDS = 2.0

# Byte-perfect resend window (must match router's RESEND_WINDOW_SECONDS)
RESEND_WINDOW_SECONDS = 30

# Temp radio slot used by the router for channel sends
WATCHDOG_TEMP_RADIO_SLOT = 0

_pending_outgoing_timestamp_reservations: dict[OutgoingReservationKey, set[int]] = {}
_outgoing_timestamp_reservations_lock = LoopBoundLock()

DM_SEND_MAX_ATTEMPTS = 3
DEFAULT_DM_ACK_TIMEOUT_MS = 10000
DM_RETRY_WAIT_MARGIN = 1.2


def _radio_did_not_answer(result: Any) -> bool:
    """Whether meshcore gave up waiting: the message may or may not be on air."""
    payload = result.payload
    return (
        result.type == EventType.ERROR
        and isinstance(payload, dict)
        and payload.get("reason") in _NO_ANSWER_REASONS
    )


async def allocate_outgoing_sender_timestamp(
    *,
    message_repository,
    msg_type: str,
    conversation_key: str,
    text: str,
    requested_timestamp: int,
) -> int:
    """Pick a sender timestamp that will not collide with an existing stored message."""
    reservation_key = (msg_type, conversation_key, text)
    candidate = requested_timestamp
    while True:
        async with _outgoing_timestamp_reservations_lock:
            reserved = _pending_outgoing_timestamp_reservations.get(reservation_key, set())
            is_reserved = candidate in reserved

        if is_reserved:
            candidate += 1
            continue

        existing = await message_repository.get_by_content(
            msg_type=msg_type,
            conversation_key=conversation_key,
            text=text,
            sender_timestamp=candidate,
        )
        if existing is not None:
            candidate += 1
            continue

        async with _outgoing_timestamp_reservations_lock:
            reserved = _pending_outgoing_timestamp_reservations.setdefault(reservation_key, set())
            if candidate in reserved:
                candidate += 1
                continue
            reserved.add(candidate)
            break

    if candidate != requested_timestamp:
        logger.info(
            "Bumped outgoing %s timestamp for %s from %d to %d to avoid same-content collision",
            msg_type,
            conversation_key[:12],
            requested_timestamp,
            candidate,
        )

    return candidate


async def release_outgoing_sender_timestamp(
    *,
    msg_type: str,
    conversation_key: str,
    text: str,
    sender_timestamp: int,
) -> None:
    reservation_key = (msg_type, conversation_key, text)
    async with _outgoing_timestamp_reservations_lock:
        reserved = _pending_outgoing_timestamp_reservations.get(reservation_key)
        if not reserved:
            return
        reserved.discard(sender_timestamp)
        if not reserved:
            _pending_outgoing_timestamp_reservations.pop(reservation_key, None)


async def send_channel_message_with_effective_scope(
    *,
    mc,
    channel,
    channel_key: str,
    key_bytes: bytes,
    text: str,
    timestamp_bytes: bytes,
    action_label: str,
    radio_manager,
    temp_radio_slot: int,
    error_broadcast_fn: BroadcastFn,
    flood_scope_override: str | _ScopeUnset = SCOPE_UNSET,
    register_slot: bool = True,
    force_scope: bool = False,
    app_settings_repository=AppSettingsRepository,
    on_transmit: OnTransmitFn | None = None,
) -> Any:
    """Send a channel message, temporarily overriding flood scope and/or path hash mode.

    ``flood_scope_override`` lets a single send override the channel's persisted
    ``flood_scope_override``: pass a region name to scope this send, an empty
    string to force unscoped/plain flood, or leave it ``SCOPE_UNSET`` to fall
    back to the channel's persisted override.

    ``register_slot=False`` sends from ``temp_radio_slot`` without touching the
    send-slot cache. It is for channels that have no database row: the cache
    audit resolves each cached key against ``channels``, so registering one
    would be reported as a radio inconsistency. The caller owns the slot and is
    responsible for clearing it afterwards.

    ``force_scope=True`` applies an explicit scope even when it equals the saved
    standing scope: that setting may never have reached the radio.
    """
    if isinstance(flood_scope_override, _ScopeUnset):
        # Fall back to the channel's persisted override, which is tri-state:
        #   None -> inherit the global scope (leave radio untouched)
        #   unscoped marker ("*") -> force unscoped even over a scoped global
        #   region name -> scope this channel
        channel_override = channel.flood_scope_override
        if channel_override is None:
            desired_scope = ""
            scope_explicit = False
        elif is_unscoped(channel_override):
            desired_scope = ""
            scope_explicit = True
        else:
            desired_scope = normalize_region_scope(channel_override)
            scope_explicit = True
    else:
        desired_scope = normalize_region_scope(flood_scope_override)
        scope_explicit = True

    # Fetch the radio's standing scope as the restore target whenever we might
    # change it: a non-empty desired scope, or an explicit request to go unscoped.
    baseline_scope = ""
    if desired_scope or scope_explicit:
        settings = await app_settings_repository.get()
        baseline_scope = normalize_region_scope(settings.flood_scope)

    # Apply only when the desired scope differs from the radio's baseline. A blank
    # desired scope forces unscoped only when explicitly requested; the implicit
    # (channel-default) path leaves the radio untouched when no override is set.
    apply_scope = (force_scope or desired_scope != baseline_scope) and (
        bool(desired_scope) or scope_explicit
    )

    # Path hash mode per-channel override
    override_phm = channel.path_hash_mode_override
    baseline_phm = radio_manager.path_hash_mode
    apply_phm = (
        override_phm is not None
        and radio_manager.path_hash_mode_supported
        and override_phm != baseline_phm
    )

    # Apply the temporary overrides and send inside the try so the finally below
    # always restores the radio's baseline scope/hash-mode -- even when applying an
    # override raises (e.g. the radio rejects the scope, or the path-hash-mode apply
    # fails) or the send itself throws. ``apply_scope``/``apply_phm`` are computed
    # above so the finally can reference them regardless of where we fail, and
    # restoring to baseline is idempotent, so forcing baseline back after an apply
    # whose effect on the radio is unknown is safe.
    try:
        if apply_scope:
            logger.info(
                "Temporarily applying flood_scope %s for %s",
                desired_scope or "(unscoped)",
                channel.name,
            )
            override_result = await set_radio_flood_scope(
                mc, desired_scope, fw_ver=radio_manager.firmware_ver_code
            )
            if override_result is not None and override_result.type == EventType.ERROR:
                logger.warning(
                    "Failed to apply flood_scope %r for %s: %s",
                    desired_scope,
                    channel.name,
                    override_result.payload,
                )
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"Failed to apply regional override {desired_scope!r} before {action_label}: "
                        f"{override_result.payload}"
                    ),
                )

        if apply_phm:
            logger.info(
                "Temporarily applying channel path_hash_mode override for %s: %d",
                channel.name,
                override_phm,
            )
            phm_result = await mc.commands.set_path_hash_mode(override_phm)
            if phm_result is not None and phm_result.type == EventType.ERROR:
                logger.warning(
                    "Failed to apply channel path_hash_mode override for %s: %s",
                    channel.name,
                    phm_result.payload,
                )
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"Failed to apply path hash mode override before {action_label}: "
                        f"{phm_result.payload}"
                    ),
                )

        if register_slot:
            channel_slot, needs_configure, evicted_channel_key = (
                radio_manager.plan_channel_send_slot(
                    channel_key,
                    preferred_slot=temp_radio_slot,
                )
            )
        else:
            channel_slot, needs_configure, evicted_channel_key = temp_radio_slot, True, None
        if needs_configure:
            logger.debug(
                "Loading channel %s into radio slot %d before %s%s",
                channel.name,
                channel_slot,
                action_label,
                (
                    f" (evicting cached {evicted_channel_key[:8]})"
                    if evicted_channel_key is not None
                    else ""
                ),
            )
            try:
                set_result = await write_channel_slot(mc, channel_slot, channel.name, key_bytes)
            except Exception:
                if evicted_channel_key is not None:
                    radio_manager.invalidate_cached_channel_slot(evicted_channel_key)
                raise
            if set_result.type == EventType.ERROR:
                if evicted_channel_key is not None:
                    radio_manager.invalidate_cached_channel_slot(evicted_channel_key)
                logger.warning(
                    "Failed to set channel on radio slot %d before %s: %s",
                    channel_slot,
                    action_label,
                    set_result.payload,
                )
                raise HTTPException(
                    status_code=422,
                    detail=f"Failed to configure channel on radio before {action_label}",
                )
            if register_slot:
                radio_manager.note_channel_slot_loaded(channel_key, channel_slot)
        else:
            logger.debug(
                "Reusing cached radio slot %d for channel %s before %s",
                channel_slot,
                channel.name,
                action_label,
            )

        if on_transmit is not None:
            on_transmit()
        send_result = await mc.commands.send_chan_msg(
            chan=channel_slot,
            msg=text,
            timestamp=timestamp_bytes,
        )
        if send_result is None or _radio_did_not_answer(send_result):
            if register_slot:
                radio_manager.invalidate_cached_channel_slot(channel_key)
            logger.warning(
                "No response from radio after %s for channel %s; send outcome is unknown",
                action_label,
                channel.name,
            )
            raise HTTPException(status_code=422, detail=NO_RADIO_RESPONSE_AFTER_SEND_DETAIL)
        if send_result.type == EventType.ERROR:
            logger.error(
                "Radio returned error during %s for channel %s: %s",
                action_label,
                channel.name,
                send_result.payload,
            )
            if register_slot:
                radio_manager.invalidate_cached_channel_slot(channel_key)
        else:
            logger.debug(
                "Radio send result for %s (%s): %r",
                channel.name,
                action_label,
                send_result.payload,
            )
            if register_slot:
                radio_manager.note_channel_slot_used(channel_key)
        return send_result
    finally:
        if apply_scope:
            restored = False
            for attempt in range(3):
                try:
                    restore_result = await set_radio_flood_scope(
                        mc, baseline_scope, fw_ver=radio_manager.firmware_ver_code
                    )
                    if restore_result is not None and restore_result.type == EventType.ERROR:
                        logger.warning(
                            "Attempt %d/3: failed to restore flood_scope after sending to %s: %s",
                            attempt + 1,
                            channel.name,
                            restore_result.payload,
                        )
                    else:
                        logger.debug(
                            "Restored baseline flood_scope after channel send: %r",
                            baseline_scope or "(disabled)",
                        )
                        restored = True
                        break
                except Exception:
                    logger.exception(
                        "Attempt %d/3: exception restoring flood_scope after sending to %s",
                        attempt + 1,
                        channel.name,
                    )
            if not restored:
                logger.error(
                    "All 3 attempts to restore flood_scope failed for %s",
                    channel.name,
                )
                error_broadcast_fn(
                    "Regional override restore failed",
                    (
                        f"Sent to {channel.name}, but restoring flood scope failed "
                        f"after 3 attempts. The radio may still be region-scoped. "
                        f"Consider rebooting the radio."
                    ),
                    audience="send",
                )

        if apply_phm:
            restored = False
            for attempt in range(3):
                try:
                    restore_phm = await mc.commands.set_path_hash_mode(baseline_phm)
                    if restore_phm is not None and restore_phm.type == EventType.ERROR:
                        logger.warning(
                            "Attempt %d/3: failed to restore path_hash_mode after sending to %s: %s",
                            attempt + 1,
                            channel.name,
                            restore_phm.payload,
                        )
                    else:
                        radio_manager.path_hash_mode = baseline_phm
                        logger.debug(
                            "Restored baseline path_hash_mode after channel send: %d",
                            baseline_phm,
                        )
                        restored = True
                        break
                except Exception:
                    logger.exception(
                        "Attempt %d/3: exception restoring path_hash_mode after sending to %s",
                        attempt + 1,
                        channel.name,
                    )
            if not restored:
                logger.error(
                    "All 3 attempts to restore path_hash_mode failed for %s",
                    channel.name,
                )
                error_broadcast_fn(
                    "Path hash mode restore failed",
                    (
                        f"Sent to {channel.name}, but restoring path hash mode failed "
                        f"after 3 attempts. The radio is still using a non-default hop "
                        f"width. Set it back manually in Radio settings."
                    ),
                    audience="send",
                )


def _extract_expected_ack_code(result: Any) -> str | None:
    if result is None or result.type == EventType.ERROR:
        return None
    payload = result.payload or {}
    expected_ack = payload.get("expected_ack")
    if not expected_ack:
        return None
    return expected_ack.hex() if isinstance(expected_ack, bytes) else expected_ack


def _get_ack_tracking_timeout_ms(result: Any) -> int:
    if result is None or result.type == EventType.ERROR:
        return DEFAULT_DM_ACK_TIMEOUT_MS
    payload = result.payload or {}
    suggested_timeout = payload.get("suggested_timeout")
    if suggested_timeout is None:
        return DEFAULT_DM_ACK_TIMEOUT_MS
    try:
        return max(1, int(suggested_timeout))
    except (TypeError, ValueError):
        return DEFAULT_DM_ACK_TIMEOUT_MS


def _get_direct_message_retry_timeout_ms(result: Any) -> int:
    """Return the ACK window to wait before retrying a DM.

    The MeshCore firmware already computes and returns `suggested_timeout` in
    `PACKET_MSG_SENT`, derived from estimated packet airtime and route mode.
    We use that firmware-supplied window directly so retries do not fire before
    the radio's own ACK timeout expires.

    Sources:
    - https://github.com/meshcore-dev/MeshCore/blob/main/src/helpers/BaseChatMesh.cpp
    - https://github.com/meshcore-dev/MeshCore/blob/main/examples/companion_radio/MyMesh.cpp
    - https://github.com/meshcore-dev/MeshCore/blob/main/docs/companion_protocol.md
    """
    return _get_ack_tracking_timeout_ms(result)


async def _apply_direct_message_ack_tracking(
    *,
    result: Any,
    message_id: int,
    track_pending_ack_fn: TrackAckFn,
    broadcast_fn: BroadcastFn,
) -> int:
    ack_code = _extract_expected_ack_code(result)
    if not ack_code:
        return 0

    timeout_ms = _get_ack_tracking_timeout_ms(result)
    matched_immediately = track_pending_ack_fn(ack_code, message_id, timeout_ms) is True
    logger.debug("Tracking ACK %s for message %d", ack_code, message_id)
    if matched_immediately:
        dm_ack_tracker.clear_pending_acks_for_message(message_id)
        await acknowledge_direct_message(message_id=message_id, broadcast_fn=broadcast_fn)
        return 1
    return 0


async def _is_message_acked(*, message_id: int, message_repository) -> bool:
    acked_count, _paths = await message_repository.get_ack_and_paths(message_id)
    return acked_count > 0


async def _retry_direct_message_until_acked(
    *,
    contact,
    text: str,
    message_id: int,
    sender_timestamp: int,
    radio_manager,
    track_pending_ack_fn: TrackAckFn,
    broadcast_fn: BroadcastFn,
    wait_timeout_ms: int,
    sleep_fn,
    message_repository,
) -> None:
    next_wait_timeout_ms = wait_timeout_ms
    attempt = 1
    while attempt < DM_SEND_MAX_ATTEMPTS:
        await sleep_fn((next_wait_timeout_ms / 1000) * DM_RETRY_WAIT_MARGIN)
        if await _is_message_acked(message_id=message_id, message_repository=message_repository):
            return

        try:
            async with radio_manager.radio_operation("retry_direct_message") as mc:
                contact_data = contact.to_radio_dict()
                add_result = await mc.commands.add_contact(contact_data)
                if add_result.type == EventType.ERROR:
                    logger.warning(
                        "Failed to reload contact %s on radio before DM retry: %s",
                        contact.public_key[:12],
                        add_result.payload,
                    )
                cached_contact = mc.get_contact_by_key_prefix(contact.public_key[:12])
                if not cached_contact:
                    cached_contact = contact_data

                if attempt == DM_SEND_MAX_ATTEMPTS - 1:
                    reset_result = await mc.commands.reset_path(contact.public_key)
                    if reset_result is None:
                        logger.warning(
                            "No response from radio for reset_path to %s before final DM retry",
                            contact.public_key[:12],
                        )
                    elif reset_result.type == EventType.ERROR:
                        logger.warning(
                            "Failed to reset path before final DM retry to %s: %s",
                            contact.public_key[:12],
                            reset_result.payload,
                        )
                    refreshed_contact = mc.get_contact_by_key_prefix(contact.public_key[:12])
                    if refreshed_contact:
                        cached_contact = refreshed_contact

                result = await mc.commands.send_msg(
                    dst=cached_contact,
                    msg=text,
                    timestamp=sender_timestamp,
                    attempt=attempt,
                )
        except RadioOperationBusyError:
            logger.debug(
                "Radio busy during DM retry attempt %d/%d for %s, will retry without consuming attempt",
                attempt + 1,
                DM_SEND_MAX_ATTEMPTS,
                contact.public_key[:12],
            )
            continue
        except Exception:
            logger.exception(
                "Background DM retry attempt %d/%d failed for %s",
                attempt + 1,
                DM_SEND_MAX_ATTEMPTS,
                contact.public_key[:12],
            )
            attempt += 1
            continue

        if result is None:
            logger.warning(
                "No response from radio after background DM retry attempt %d/%d to %s",
                attempt + 1,
                DM_SEND_MAX_ATTEMPTS,
                contact.public_key[:12],
            )
            attempt += 1
            continue

        if result.type == EventType.ERROR:
            logger.warning(
                "Background DM retry attempt %d/%d failed for %s: %s",
                attempt + 1,
                DM_SEND_MAX_ATTEMPTS,
                contact.public_key[:12],
                result.payload,
            )
            attempt += 1
            continue

        if await _is_message_acked(message_id=message_id, message_repository=message_repository):
            return

        ack_code = _extract_expected_ack_code(result)
        if not ack_code:
            logger.debug(
                "Background DM retry attempt %d/%d for %s returned no expected_ack; "
                "continuing with previous timeout",
                attempt + 1,
                DM_SEND_MAX_ATTEMPTS,
                contact.public_key[:12],
            )
            attempt += 1
            continue

        next_wait_timeout_ms = _get_direct_message_retry_timeout_ms(result)

        ack_count = await _apply_direct_message_ack_tracking(
            result=result,
            message_id=message_id,
            track_pending_ack_fn=track_pending_ack_fn,
            broadcast_fn=broadcast_fn,
        )
        if ack_count > 0:
            return

        attempt += 1


async def _nothing_was_sent(mc, result: Any, accepted: list[Any]) -> bool:
    """Whether the radio's ERROR to ``send_msg`` proves that nothing was transmitted.

    An ERROR frame does not name its command: it may be the late answer of an earlier one, with
    the message accepted right after. The radio answers in order, so once it has answered one more
    command, an acceptance would have been seen (``accepted``, filled by the caller's MSG_SENT
    subscription). In any doubt, a timeout included: False. Runs under the radio lock.
    """
    payload = result.payload
    if not isinstance(payload, dict) or payload.get("error_code") not in _SEND_REFUSED_CODES:
        return False
    try:
        answer = await mc.commands.get_time()
    except Exception:
        logger.debug("Could not confirm that a direct message was refused", exc_info=True)
        return False
    return answer is not None and answer.type == EventType.CURRENT_TIME and not accepted


class DirectSendResult(NamedTuple):
    message: Any
    expected_ack: str | None
    suggested_timeout_ms: int
    # Whether the radio says it flooded the message.
    flood: bool


@asynccontextmanager
async def _contact_on_radio(mc, contact, *, flood: bool) -> AsyncIterator[None]:
    """Write the contact to the radio for one send, without its route when ``flood``.

    The route is put back afterwards: it belongs to everyone who uses this radio, and a contact
    sync would copy a missing one to the database. When that fails (link lost), the next contact
    sync does it (``restore_routes``). Runs under the radio lock.
    """
    key = contact.public_key.lower()
    contact_data = contact.to_radio_dict()
    add_result = await mc.commands.add_contact(contact_data)
    if add_result.type == EventType.ERROR:
        logger.warning("Failed to add contact to radio: %s", add_result.payload)
    else:
        routes_off_radio.discard(key)
    if not flood or contact_data["out_path_len"] < 0:
        yield
        return
    routes_off_radio.add(key)
    try:
        reset_result = await mc.commands.reset_path(contact.public_key)
        if reset_result is None or reset_result.type == EventType.ERROR:
            logger.warning("Could not reset the path to %s", contact.public_key[:12])
        yield
    finally:
        try:
            restored = await mc.commands.add_contact(contact_data)
            if restored.type == EventType.ERROR:
                logger.warning(
                    "Could not restore the path to %s: %s",
                    contact.public_key[:12],
                    restored.payload,
                )
            else:
                routes_off_radio.discard(key)
        except Exception:
            logger.warning(
                "Could not restore the path to %s", contact.public_key[:12], exc_info=True
            )


async def send_direct_message_to_contact(
    *,
    contact,
    text: str,
    radio_manager,
    broadcast_fn: BroadcastFn,
    track_pending_ack_fn: TrackAckFn,
    now_fn: NowFn,
    retry_task_scheduler: RetryTaskScheduler | None = None,
    retry_sleep_fn=None,
    arm_retries: bool = True,
    message_repository=MessageRepository,
    contact_repository=ContactRepository,
    on_transmit: OnTransmitFn | None = None,
    client_timestamp: int = 0,
    attempt: int = 0,
    flood: bool = False,
) -> DirectSendResult:
    """Send a direct message and persist/broadcast the outgoing row.

    ``client_timestamp`` and ``attempt`` come from a radio proxy client that numbers its own
    attempts: they go on air as they are, so the recipient recognises a retry, and the retry
    keeps the row of the first attempt. 0: this node's clock, never the time of a stored message.

    ``flood``: this send ignores the contact's route, which stays as it is for the next ones.
    """
    ensure_direct_text_fits(text)
    if retry_task_scheduler is None:
        retry_task_scheduler = spawn
    if retry_sleep_fn is None:
        retry_sleep_fn = asyncio.sleep

    contact_data = contact.to_radio_dict()
    sent_at: int | None = None
    sender_timestamp: int | None = None
    message = None
    result = None
    not_sent = False
    try:
        async with (
            radio_manager.radio_operation("send_direct_message") as mc,
            _contact_on_radio(mc, contact, flood=flood),
        ):
            cached_contact = mc.get_contact_by_key_prefix(contact.public_key[:12])
            if not cached_contact:
                cached_contact = contact_data

            logger.info("Sending direct message to %s", contact.public_key[:12])
            sent_at = int(now_fn())
            sender_timestamp = client_timestamp or await allocate_outgoing_sender_timestamp(
                message_repository=message_repository,
                msg_type="PRIV",
                conversation_key=contact.public_key.lower(),
                text=text,
                requested_timestamp=sent_at,
            )
            if on_transmit is not None:
                on_transmit()
            accepted: list[Any] = []
            subscription = mc.subscribe(EventType.MSG_SENT, accepted.append)
            try:
                result = await mc.commands.send_msg(
                    dst=cached_contact,
                    msg=text,
                    timestamp=sender_timestamp,
                    attempt=attempt,
                )
                if result is not None and result.type == EventType.ERROR:
                    not_sent = await _nothing_was_sent(mc, result, accepted)
            finally:
                subscription.unsubscribe()

        if result is None or _radio_did_not_answer(result):
            logger.warning(
                "No response from radio after direct send to %s; send outcome is unknown",
                contact.public_key[:12],
            )
            raise HTTPException(status_code=422, detail=NO_RADIO_RESPONSE_AFTER_SEND_DETAIL)

        if not_sent:
            logger.warning(
                "The radio refused the direct message to %s: %s",
                contact.public_key[:12],
                result.payload,
            )
            raise HTTPException(status_code=422, detail=RADIO_REFUSED_MESSAGE_DETAIL)

        if result.type == EventType.ERROR:
            raise HTTPException(status_code=422, detail=f"Failed to send message: {result.payload}")

        logger.debug(
            "Radio send result for direct message to %s: %r",
            contact.public_key[:12],
            result.payload,
        )

        message = await create_outgoing_direct_message(
            conversation_key=contact.public_key.lower(),
            text=text,
            sender_timestamp=sender_timestamp,
            received_at=sent_at,
            broadcast_fn=broadcast_fn,
            message_repository=message_repository,
        )
        if message is None:
            raise HTTPException(
                status_code=422,
                detail="Failed to store outgoing message - unexpected duplicate",
            )
    finally:
        if sender_timestamp is not None and not client_timestamp:
            await release_outgoing_sender_timestamp(
                msg_type="PRIV",
                conversation_key=contact.public_key.lower(),
                text=text,
                sender_timestamp=sender_timestamp,
            )

    if sent_at is None or sender_timestamp is None or message is None or result is None:
        raise HTTPException(status_code=422, detail="Failed to store outgoing message")

    await contact_repository.update_last_contacted(contact.public_key.lower(), sent_at)

    ack_code = _extract_expected_ack_code(result)
    retry_timeout_ms = _get_direct_message_retry_timeout_ms(result)
    sent = DirectSendResult(
        message, ack_code, retry_timeout_ms, flood=(result.payload or {}).get("type") == 1
    )
    if message.acked:
        # A retry of a message already acknowledged.
        return sent
    ack_count = await _apply_direct_message_ack_tracking(
        result=result,
        message_id=message.id,
        track_pending_ack_fn=track_pending_ack_fn,
        broadcast_fn=broadcast_fn,
    )
    if ack_count > 0:
        message.acked = ack_count
        return sent

    if arm_retries and DM_SEND_MAX_ATTEMPTS > 1 and ack_code:
        retry_task_scheduler(
            _retry_direct_message_until_acked(
                contact=contact,
                text=text,
                message_id=message.id,
                sender_timestamp=sender_timestamp,
                radio_manager=radio_manager,
                track_pending_ack_fn=track_pending_ack_fn,
                broadcast_fn=broadcast_fn,
                wait_timeout_ms=retry_timeout_ms,
                sleep_fn=retry_sleep_fn,
                message_repository=message_repository,
            )
        )

    return sent


async def _channel_echo_watchdog(
    message_id: int,
    radio_manager,
    broadcast_fn: BroadcastFn,
    error_broadcast_fn: BroadcastFn,
) -> None:
    """One-shot watchdog: if no echo heard after delay, attempt one byte-perfect resend.

    Spawned as a fire-and-forget task after a channel send when auto_resend_channel is enabled.
    Uses non-blocking radio lock so it never stalls user actions.
    """
    try:
        await asyncio.sleep(ECHO_WATCHDOG_DELAY_SECONDS)

        msg = await MessageRepository.get_by_id(message_id)
        if not msg:
            return
        if msg.acked > 0:
            logger.debug(
                "Echo watchdog: message %d already has %d echo(s), skipping", message_id, msg.acked
            )
            return
        if msg.sender_timestamp is None:
            return

        # received_at is this node's clock; sender_timestamp may be the one of a proxy client.
        elapsed = int(_time.time()) - msg.received_at
        if elapsed > RESEND_WINDOW_SECONDS:
            logger.debug(
                "Echo watchdog: message %d outside resend window (%ds)", message_id, elapsed
            )
            return

        channel = await ChannelRepository.get_by_key(msg.conversation_key)
        if not channel:
            return

        logger.info(
            "Echo watchdog: no echo for message %d after %.0fs, attempting byte-perfect resend",
            message_id,
            ECHO_WATCHDOG_DELAY_SECONDS,
        )

        try:
            key_bytes = bytes.fromhex(msg.conversation_key)
        except ValueError:
            return

        timestamp_bytes = msg.sender_timestamp.to_bytes(4, "little")

        # Strip sender name prefix to get the raw text for the radio
        async with radio_manager.radio_operation("echo_watchdog_resend", blocking=False) as mc:
            radio_name = mc.self_info.get("name", "") if mc.self_info else ""
            text_to_send = msg.text
            if radio_name and text_to_send.startswith(f"{radio_name}: "):
                text_to_send = text_to_send[len(f"{radio_name}: ") :]

            result = await send_channel_message_with_effective_scope(
                mc=mc,
                channel=channel,
                channel_key=msg.conversation_key,
                key_bytes=key_bytes,
                text=text_to_send,
                timestamp_bytes=timestamp_bytes,
                action_label="echo watchdog resend",
                radio_manager=radio_manager,
                temp_radio_slot=WATCHDOG_TEMP_RADIO_SLOT,
                error_broadcast_fn=error_broadcast_fn,
            )
            if result is not None and result.type != EventType.ERROR:
                logger.info("Echo watchdog: resent message %d successfully", message_id)
            else:
                logger.debug("Echo watchdog: resend got no/error result for message %d", message_id)

    except RadioOperationBusyError:
        logger.debug("Echo watchdog: radio busy, skipping resend for message %d", message_id)
    except Exception:
        logger.debug("Echo watchdog: resend failed for message %d", message_id, exc_info=True)


async def send_channel_message_to_channel(
    *,
    channel,
    channel_key_upper: str,
    key_bytes: bytes,
    text: str,
    radio_manager,
    broadcast_fn: BroadcastFn,
    error_broadcast_fn: BroadcastFn,
    now_fn: NowFn,
    temp_radio_slot: int,
    flood_scope_override: str | _ScopeUnset = SCOPE_UNSET,
    message_repository=MessageRepository,
    on_transmit: OnTransmitFn | None = None,
    client_timestamp: int = 0,
) -> Any:
    """Send a channel message and persist/broadcast the outgoing row.

    ``client_timestamp``: as for ``send_direct_message_to_contact``. The same text with the same
    time is the same packet: it is transmitted again, and its row is the one already stored, even
    when an echo stored it as received (the answer to the first send was lost).

    ``flood_scope_override`` is forwarded to the scoped send: a region name
    scopes this send, an empty string forces unscoped flood, and ``SCOPE_UNSET``
    falls back to the channel's persisted override.
    """
    from app.services.channel_membership import is_pending_channel

    if is_pending_channel(channel):
        raise HTTPException(
            status_code=409,
            detail="Pending channels cannot be sent to until they are adopted",
        )

    sent_at: int | None = None
    sender_timestamp: int | None = None
    radio_name = ""
    our_public_key: str | None = None
    text_with_sender = text
    outgoing_message = None
    stored_before = None
    transmitting = False

    def note_transmit() -> None:
        nonlocal transmitting
        transmitting = True
        if on_transmit is not None:
            on_transmit()

    try:
        async with radio_manager.radio_operation("send_channel_message") as mc:
            radio_name = mc.self_info.get("name", "") if mc.self_info else ""
            our_public_key = (mc.self_info.get("public_key") or None) if mc.self_info else None
            ensure_channel_text_fits(text, radio_name)
            text_with_sender = f"{radio_name}: {text}" if radio_name else text
            logger.info(
                "Sending channel message to %s", channel_log_label(channel.name, channel.key)
            )

            sent_at = int(now_fn())
            if client_timestamp:
                sender_timestamp = client_timestamp
            else:
                sender_timestamp = await allocate_outgoing_sender_timestamp(
                    message_repository=message_repository,
                    msg_type="CHAN",
                    conversation_key=channel_key_upper,
                    text=text_with_sender,
                    requested_timestamp=sent_at,
                )
            timestamp_bytes = sender_timestamp.to_bytes(4, "little")
            outgoing_message = await create_outgoing_channel_message(
                conversation_key=channel_key_upper,
                text=text_with_sender,
                sender_timestamp=sender_timestamp,
                received_at=sent_at,
                sender_name=radio_name or None,
                sender_key=our_public_key,
                channel_name=channel.name,
                broadcast_fn=broadcast_fn,
                broadcast=False,
                message_repository=message_repository,
            )
            if outgoing_message is None and client_timestamp:
                stored_before = await message_repository.get_by_content(
                    msg_type="CHAN",
                    conversation_key=channel_key_upper,
                    text=text_with_sender,
                    sender_timestamp=sender_timestamp,
                )
                if stored_before is not None and not stored_before.outgoing:
                    stored_before = await claim_echo_as_outgoing(
                        echo=stored_before,
                        sender_key=our_public_key,
                        channel_name=channel.name,
                        broadcast_fn=broadcast_fn,
                        message_repository=message_repository,
                    )
            if outgoing_message is None and stored_before is None:
                raise HTTPException(
                    status_code=422,
                    detail="Failed to store outgoing message - unexpected duplicate",
                )

            result = await send_channel_message_with_effective_scope(
                mc=mc,
                channel=channel,
                channel_key=channel_key_upper,
                key_bytes=key_bytes,
                text=text,
                timestamp_bytes=timestamp_bytes,
                action_label="sending message",
                radio_manager=radio_manager,
                temp_radio_slot=temp_radio_slot,
                error_broadcast_fn=error_broadcast_fn,
                flood_scope_override=flood_scope_override,
                on_transmit=note_transmit,
            )

            if result.type == EventType.ERROR:
                raise HTTPException(
                    status_code=422, detail=f"Failed to send message: {result.payload}"
                )
    except BaseException as exc:
        # A stop (cancellation) after the send command keeps the row: the message may be on air.
        if outgoing_message is not None and (isinstance(exc, Exception) or not transmitting):
            await message_repository.delete_by_id(outgoing_message.id)
            outgoing_message = None
        raise
    finally:
        if sender_timestamp is not None and not client_timestamp:
            await release_outgoing_sender_timestamp(
                msg_type="CHAN",
                conversation_key=channel_key_upper,
                text=text_with_sender,
                sender_timestamp=sender_timestamp,
            )

    if stored_before is not None:
        return stored_before
    if sent_at is None or sender_timestamp is None or outgoing_message is None:
        raise HTTPException(status_code=422, detail="Failed to store outgoing message")

    outgoing_message = await build_stored_outgoing_channel_message(
        message_id=outgoing_message.id,
        conversation_key=channel_key_upper,
        text=text_with_sender,
        sender_timestamp=sender_timestamp,
        received_at=sent_at,
        sender_name=radio_name or None,
        sender_key=our_public_key,
        channel_name=channel.name,
        message_repository=message_repository,
    )
    broadcast_message(message=outgoing_message, broadcast_fn=broadcast_fn)

    # Spawn echo watchdog if auto-resend is enabled
    try:
        settings = await AppSettingsRepository.get()
        if settings.auto_resend_channel:
            spawn(
                _channel_echo_watchdog(
                    message_id=outgoing_message.id,
                    radio_manager=radio_manager,
                    broadcast_fn=broadcast_fn,
                    error_broadcast_fn=error_broadcast_fn,
                )
            )
    except Exception:
        logger.error("Echo watchdog setup failed", exc_info=True)

    return outgoing_message


async def resend_channel_message_record(
    *,
    message,
    channel,
    new_timestamp: bool,
    radio_manager,
    broadcast_fn: BroadcastFn,
    error_broadcast_fn: BroadcastFn,
    now_fn: NowFn,
    temp_radio_slot: int,
    message_repository=MessageRepository,
) -> ResendChannelMessageResponse:
    """Resend a stored outgoing channel message."""
    from app.services.channel_membership import is_pending_channel

    if is_pending_channel(channel):
        raise HTTPException(
            status_code=409,
            detail="Pending channels cannot be sent to until they are adopted",
        )

    try:
        key_bytes = bytes.fromhex(message.conversation_key)
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid channel key format: {message.conversation_key}",
        ) from None

    sent_at: int | None = None
    sender_timestamp = message.sender_timestamp
    timestamp_bytes = message.sender_timestamp.to_bytes(4, "little")

    resend_public_key: str | None = None
    radio_name = ""
    new_message = None
    stored_text = message.text
    transmitting = False

    def note_transmit() -> None:
        nonlocal transmitting
        transmitting = True

    try:
        async with radio_manager.radio_operation("resend_channel_message") as mc:
            radio_name = mc.self_info.get("name", "") if mc.self_info else ""
            resend_public_key = (mc.self_info.get("public_key") or None) if mc.self_info else None
            text_to_send = message.text
            if radio_name and text_to_send.startswith(f"{radio_name}: "):
                text_to_send = text_to_send[len(f"{radio_name}: ") :]
            # Known limitation: the allowance follows the radio's current name. After a
            # rename to a longer name, an old message that fit may now be refused.
            ensure_channel_text_fits(text_to_send, radio_name)
            if new_timestamp:
                sent_at = int(now_fn())
                sender_timestamp = await allocate_outgoing_sender_timestamp(
                    message_repository=message_repository,
                    msg_type="CHAN",
                    conversation_key=message.conversation_key,
                    text=stored_text,
                    requested_timestamp=sent_at,
                )
                timestamp_bytes = sender_timestamp.to_bytes(4, "little")
                new_message = await create_outgoing_channel_message(
                    conversation_key=message.conversation_key,
                    text=message.text,
                    sender_timestamp=sender_timestamp,
                    received_at=sent_at,
                    sender_name=radio_name or None,
                    sender_key=resend_public_key,
                    channel_name=channel.name,
                    broadcast_fn=broadcast_fn,
                    broadcast=False,
                    message_repository=message_repository,
                )
                if new_message is None:
                    raise HTTPException(
                        status_code=422,
                        detail="Failed to store resent message - unexpected duplicate",
                    )

            result = await send_channel_message_with_effective_scope(
                mc=mc,
                channel=channel,
                channel_key=message.conversation_key,
                key_bytes=key_bytes,
                text=text_to_send,
                timestamp_bytes=timestamp_bytes,
                action_label="resending message",
                radio_manager=radio_manager,
                temp_radio_slot=temp_radio_slot,
                error_broadcast_fn=error_broadcast_fn,
                on_transmit=note_transmit,
            )
            if result.type == EventType.ERROR:
                raise HTTPException(
                    status_code=422,
                    detail=f"Failed to resend message: {result.payload}",
                )
    except BaseException as exc:
        # As in ``send_channel_message_to_channel``: a stop after the send command keeps the row.
        if new_message is not None and (isinstance(exc, Exception) or not transmitting):
            await message_repository.delete_by_id(new_message.id)
            new_message = None
        raise
    finally:
        if new_timestamp and sent_at is not None:
            await release_outgoing_sender_timestamp(
                msg_type="CHAN",
                conversation_key=message.conversation_key,
                text=stored_text,
                sender_timestamp=sender_timestamp,
            )

    if new_timestamp:
        if sent_at is None or new_message is None:
            raise HTTPException(status_code=422, detail="Failed to assign resend timestamp")

        new_message = await build_stored_outgoing_channel_message(
            message_id=new_message.id,
            conversation_key=message.conversation_key,
            text=message.text,
            sender_timestamp=sender_timestamp,
            received_at=sent_at,
            sender_name=radio_name or None,
            sender_key=resend_public_key,
            channel_name=channel.name,
            message_repository=message_repository,
        )
        broadcast_message(message=new_message, broadcast_fn=broadcast_fn)

        logger.info(
            "Resent channel message %d as new message %d to %s",
            message.id,
            new_message.id,
            channel.name,
        )
        return ResendChannelMessageResponse(
            status="ok",
            message_id=new_message.id,
            message=new_message,
        )

    logger.info("Resent channel message %d to %s", message.id, channel.name)
    return ResendChannelMessageResponse(status="ok", message_id=message.id)
