import logging
import re
from hashlib import sha256

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from app.auth.permissions import require
from app.auth.ws_events import WsEvent
from app.channel_constants import (
    PUBLIC_CHANNEL_KEY,
    PUBLIC_CHANNEL_NAME,
    is_public_channel_key,
    is_public_channel_name,
)
from app.data.meshcore_channels import hashtag_room_name, is_public_hashtag_channel
from app.decoder import parse_packet, try_decrypt_packet_with_channel_key
from app.models import (
    Channel,
    ChannelDetail,
    ChannelMessageCounts,
    ChannelTopSender,
    RejectedChannel,
)
from app.packet_processor import create_message_from_decrypted
from app.region_scope import UNSCOPED_OVERRIDE_MARKER, is_unscoped, normalize_region_scope
from app.repository import (
    AppSettingsRepository,
    ChannelRepository,
    MessageRepository,
    RawPacketRepository,
)
from app.services.channel_membership import adopt_channel_record
from app.services.meshloom_community import schedule_hashtag_names_publish
from app.services.read_state import UpTo, mark_read
from app.services.test_channel import is_test_channel_key, is_test_channel_name
from app.websocket import broadcast_event, broadcast_success

logger = logging.getLogger(__name__)
_CHANNEL_KEY_RE = re.compile(r"[0-9A-Fa-f]{32}")

router = APIRouter(prefix="/channels", tags=["channels"])


def _is_test_channel(channel: Channel) -> bool:
    """A manually added test channel still shows in chat, but is never published."""
    return is_test_channel_key(channel.key) or is_test_channel_name(channel.name)


def _broadcast_channel_update(channel: Channel) -> None:
    broadcast_event(WsEvent.CHANNEL, channel.model_dump())


class CreateChannelRequest(BaseModel):
    name: str = Field(min_length=1, max_length=32)
    key: str | None = Field(
        default=None,
        description="Channel key as hex string (32 chars = 16 bytes). If omitted or name starts with #, key is derived from name hash.",
    )


class BulkCreateHashtagChannelsRequest(BaseModel):
    channel_names: list[str] = Field(
        min_length=1,
        description="List of hashtag room names. Leading # is optional per entry.",
    )
    try_historical: bool = Field(
        default=False,
        description="Attempt one background historical decrypt sweep for the newly added rooms.",
    )


class BulkCreateHashtagChannelsResponse(BaseModel):
    created_channels: list[Channel]
    existing_count: int
    invalid_names: list[str]
    decrypt_started: bool = False
    decrypt_total_packets: int = 0
    message: str


class ChannelFloodScopeOverrideRequest(BaseModel):
    flood_scope_override: str = Field(
        description=(
            "Tri-state channel override. Blank clears the override (inherit the global "
            "scope); '*' forces unscoped/plain flood even when a global region is set; "
            "any other value scopes the channel to that region. Note the deliberate "
            "asymmetry vs. the send layer: here blank means 'inherit', so an explicit "
            "unscoped request must use '*'."
        )
    )


class ChannelPathHashModeOverrideRequest(BaseModel):
    path_hash_mode_override: int | None = Field(
        default=None,
        ge=0,
        le=2,
        description="Path hash mode override (0=1-byte, 1=2-byte, 2=3-byte, null = use radio default)",
    )


def _derive_channel_identity(
    requested_name: str,
    request_key: str | None = None,
) -> tuple[str, str, bool]:
    is_hashtag = requested_name.startswith("#")

    if is_public_channel_name(requested_name):
        if request_key:
            try:
                key_bytes = bytes.fromhex(request_key)
                if len(key_bytes) != 16:
                    raise HTTPException(
                        status_code=400,
                        detail="Channel key must be exactly 16 bytes (32 hex chars)",
                    )
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid hex string for key") from None
            if key_bytes.hex().upper() != PUBLIC_CHANNEL_KEY:
                raise HTTPException(
                    status_code=400,
                    detail=f'"{PUBLIC_CHANNEL_NAME}" must use the canonical Public key',
                )
        return PUBLIC_CHANNEL_KEY, PUBLIC_CHANNEL_NAME, False

    if request_key and not is_hashtag:
        try:
            key_bytes = bytes.fromhex(request_key)
            if len(key_bytes) != 16:
                raise HTTPException(
                    status_code=400, detail="Channel key must be exactly 16 bytes (32 hex chars)"
                )
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid hex string for key") from None
        key_hex = key_bytes.hex().upper()
        if is_public_channel_key(key_hex):
            raise HTTPException(
                status_code=400,
                detail=f'The canonical Public key may only be used for "{PUBLIC_CHANNEL_NAME}"',
            )
        return key_hex, requested_name, False

    # Exact name, never normalized. The UI applies the official input rule
    # before calling this route; the cracker and imports also call it with
    # names heard on the network, which must keep the key they decrypt with.
    key_bytes = sha256(requested_name.encode("utf-8")).digest()[:16]
    return key_bytes.hex().upper(), requested_name, is_hashtag


def _normalize_bulk_hashtag_name(name: str) -> str | None:
    """``#name`` from one bulk entry, or None. The name itself is kept exact.

    The key is the hash of the exact name (meshcore_py, meshcore-cli, the
    cracker, Community): no trim, no lowercasing, one leading ``#`` optional.
    The official app's input rule (trim, lowercase, ``^#[a-z0-9-]+$``, 30
    bytes) is applied by the UI before submit, and only to what the user
    typed; this route also serves the "extended names" option, which must stay
    exact, so it does not normalize.
    """
    normalized = hashtag_room_name(name)
    if not normalized.strip():
        return None
    # Limit of the on-radio name field, leading '#' included. The firmware keeps 31 bytes of
    # it; the key comes from the whole name, so a 32-byte channel still works.
    if len(f"#{normalized}".encode()) > 32:
        return None
    return f"#{normalized}"


async def _run_historical_channel_decryption_for_channels(
    channels: list[tuple[bytes, str, str]],
) -> None:
    total = await RawPacketRepository.get_undecrypted_count()
    decrypted_count = 0
    matched_channel_names: set[str] = set()

    if total == 0:
        logger.info("No undecrypted packets to process for bulk channel decrypt")
        return

    logger.info(
        "Starting bulk historical channel decryption of %d packets across %d channels",
        total,
        len(channels),
    )

    async for (
        packet_id,
        packet_data,
        packet_timestamp,
    ) in RawPacketRepository.stream_all_undecrypted():
        packet_info = parse_packet(packet_data)
        path_hex = packet_info.path.hex() if packet_info else None
        path_len = packet_info.path_length if packet_info else None

        for channel_key_bytes, channel_key_hex, channel_name in channels:
            result = try_decrypt_packet_with_channel_key(packet_data, channel_key_bytes)
            if result is None:
                continue

            msg_id = await create_message_from_decrypted(
                packet_id=packet_id,
                channel_key=channel_key_hex,
                channel_name=channel_name,
                sender=result.sender,
                message_text=result.message,
                timestamp=result.timestamp,
                received_at=packet_timestamp,
                path=path_hex,
                path_len=path_len,
                realtime=False,
            )
            if msg_id is not None:
                decrypted_count += 1
                matched_channel_names.add(channel_name)
            break

    logger.info(
        "Bulk historical channel decryption complete: %d/%d packets decrypted across %d channels",
        decrypted_count,
        total,
        len(matched_channel_names),
    )

    if decrypted_count > 0:
        broadcast_success(
            "Bulk historical decrypt complete",
            (
                f"Decrypted {decrypted_count} message{'s' if decrypted_count != 1 else ''} "
                f"across {len(matched_channel_names)} room"
                f"{'s' if len(matched_channel_names) != 1 else ''}"
            ),
            code="historical_decrypt_complete_rooms",
            params={"count": len(matched_channel_names)},
            audience="read",
        )


@router.get("", response_model=list[Channel], dependencies=[Depends(require("read"))])
async def list_channels() -> list[Channel]:
    """List all channels from the database."""
    return await ChannelRepository.get_all()


@router.get(
    "/rejected", response_model=list[RejectedChannel], dependencies=[Depends(require("read"))]
)
async def list_rejected_channels() -> list[RejectedChannel]:
    """List refused catalogue channels that will not auto-reopen."""
    return await AppSettingsRepository.get_rejected_channels()


@router.get("/{key}/detail", response_model=ChannelDetail, dependencies=[Depends(require("read"))])
async def get_channel_detail(key: str) -> ChannelDetail:
    """Get comprehensive channel profile data with message statistics."""
    channel = await ChannelRepository.get_by_key(key)
    if not channel:
        raise HTTPException(status_code=404, detail="Channel not found")

    stats = await MessageRepository.get_channel_stats(channel.key)

    return ChannelDetail(
        channel=channel,
        message_counts=ChannelMessageCounts(**stats["message_counts"]),
        first_message_at=stats["first_message_at"],
        unique_sender_count=stats["unique_sender_count"],
        top_senders_24h=[ChannelTopSender(**s) for s in stats["top_senders_24h"]],
        path_hash_width_24h=stats["path_hash_width_24h"],
    )


@router.post("", response_model=Channel, dependencies=[Depends(require("send"))])
async def create_channel(request: CreateChannelRequest) -> Channel:
    """Create a channel in the database.

    Channels are NOT pushed to radio on creation. They are loaded to the radio
    automatically when sending a message (see messages.py send_channel_message).
    """
    requested_name = request.name
    key_hex, channel_name, is_hashtag = _derive_channel_identity(requested_name, request.key)

    logger.info("Creating channel %s (hashtag=%s)", channel_name, is_hashtag)

    # Store in database only - radio sync happens at send time.
    # Manual create always adopts (and un-rejects if the key was refused).
    try:
        stored = await adopt_channel_record(
            key=key_hex,
            name=channel_name,
            is_hashtag=is_hashtag,
            on_radio=False,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=500, detail="Channel was created but could not be reloaded"
        ) from exc

    if not _is_test_channel(stored):
        await schedule_hashtag_names_publish(
            [stored.name], is_hashtag=is_public_hashtag_channel(stored.name, stored.key)
        )
    _broadcast_channel_update(stored)
    return stored


@router.post(
    "/bulk-hashtag",
    response_model=BulkCreateHashtagChannelsResponse,
    dependencies=[Depends(require("send"))],
)
async def bulk_create_hashtag_channels(
    request: BulkCreateHashtagChannelsRequest,
    background_tasks: BackgroundTasks,
    response: Response,
) -> BulkCreateHashtagChannelsResponse:
    created_channels: list[Channel] = []
    existing_count = 0
    invalid_names: list[str] = []
    decrypt_started = False
    decrypt_total_packets = 0
    decrypt_targets: list[tuple[bytes, str, str]] = []

    for raw_name in request.channel_names:
        normalized_name = _normalize_bulk_hashtag_name(raw_name)
        if normalized_name is None:
            invalid_names.append(raw_name)
            continue

        key_hex, channel_name, is_hashtag = _derive_channel_identity(normalized_name)
        existing = await ChannelRepository.get_by_key(key_hex)
        if existing is not None and existing.membership == "adopted":
            existing_count += 1
            continue

        try:
            stored = await adopt_channel_record(
                key=key_hex,
                name=channel_name,
                is_hashtag=is_hashtag,
                on_radio=False,
            )
        except RuntimeError as exc:
            raise HTTPException(
                status_code=500,
                detail="Channel was created but could not be reloaded",
            ) from exc

        created_channels.append(stored)
        decrypt_targets.append((bytes.fromhex(stored.key), stored.key, stored.name))
        _broadcast_channel_update(stored)

    await schedule_hashtag_names_publish(
        [channel.name for channel in created_channels if not _is_test_channel(channel)]
    )

    if request.try_historical and decrypt_targets:
        decrypt_total_packets = await RawPacketRepository.get_undecrypted_count()
        if decrypt_total_packets > 0:
            background_tasks.add_task(
                _run_historical_channel_decryption_for_channels, decrypt_targets
            )
            decrypt_started = True
            response.status_code = status.HTTP_202_ACCEPTED

    message = (
        f"Created {len(created_channels)} room{'s' if len(created_channels) != 1 else ''}"
        if created_channels
        else "No new rooms were added"
    )
    if request.try_historical and decrypt_targets:
        if decrypt_started:
            message += (
                f" and started background decrypt of {decrypt_total_packets} packet"
                f"{'s' if decrypt_total_packets != 1 else ''}"
            )
        else:
            message += "; no undecrypted packets were available"

    return BulkCreateHashtagChannelsResponse(
        created_channels=created_channels,
        existing_count=existing_count,
        invalid_names=invalid_names,
        decrypt_started=decrypt_started,
        decrypt_total_packets=decrypt_total_packets,
        message=message,
    )


@router.post("/{key}/mark-read", dependencies=[Depends(require("read_private"))])
async def mark_channel_read(key: str, up_to: UpTo = None) -> dict:
    """Mark a channel as read, up to now or to ``up_to``.

    ``last_read_at`` in the answer is the read mark after the call.
    """
    channel = await ChannelRepository.get_by_key(key)
    if not channel:
        raise HTTPException(status_code=404, detail="Channel not found")

    last_read_at = await mark_read("CHAN", channel.key, up_to)
    return {"status": "ok", "key": channel.key, "last_read_at": last_read_at}


@router.post(
    "/{key}/flood-scope-override", response_model=Channel, dependencies=[Depends(require("send"))]
)
async def set_channel_flood_scope_override(
    key: str, request: ChannelFloodScopeOverrideRequest
) -> Channel:
    """Set or clear a per-channel flood-scope override."""
    channel = await ChannelRepository.get_by_key(key)
    if not channel:
        raise HTTPException(status_code=404, detail="Channel not found")

    # Tri-state persisted override:
    #   blank        -> None: clear the override, inherit the global scope
    #   "*" / "0"    -> canonical unscoped marker: force unscoped even over a global
    #   region name  -> "#Region": scope this channel
    # NOTE: at this (channel-override) layer blank means "clear/inherit", so we must
    # check for blank *before* is_unscoped() (which also treats "" as unscoped).
    raw_override = (request.flood_scope_override or "").strip()
    if raw_override == "":
        override: str | None = None
    elif is_unscoped(raw_override):
        override = UNSCOPED_OVERRIDE_MARKER
    else:
        override = normalize_region_scope(raw_override)
    updated = await ChannelRepository.update_flood_scope_override(channel.key, override)
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to update flood-scope override")

    refreshed = await ChannelRepository.get_by_key(channel.key)
    if refreshed is None:
        raise HTTPException(status_code=500, detail="Channel disappeared after update")

    broadcast_event(WsEvent.CHANNEL, refreshed.model_dump())
    return refreshed


@router.post(
    "/{key}/path-hash-mode-override",
    response_model=Channel,
    dependencies=[Depends(require("send"))],
)
async def set_channel_path_hash_mode_override(
    key: str, request: ChannelPathHashModeOverrideRequest
) -> Channel:
    """Set or clear a per-channel path hash mode override."""
    channel = await ChannelRepository.get_by_key(key)
    if not channel:
        raise HTTPException(status_code=404, detail="Channel not found")

    updated = await ChannelRepository.update_path_hash_mode_override(
        channel.key, request.path_hash_mode_override
    )
    if not updated:
        raise HTTPException(status_code=500, detail="Failed to update path-hash-mode override")

    refreshed = await ChannelRepository.get_by_key(channel.key)
    if refreshed is None:
        raise HTTPException(status_code=500, detail="Channel disappeared after update")

    broadcast_event(WsEvent.CHANNEL, refreshed.model_dump())
    return refreshed


@router.post("/{key}/adopt", response_model=Channel, dependencies=[Depends(require("send"))])
async def adopt_channel(key: str) -> Channel:
    """Move a pending or previously refused channel into the classic chat."""
    existing = await ChannelRepository.get_by_key(key)
    rejected = await AppSettingsRepository.find_rejected_channel(key)
    if existing is not None:
        name = existing.name
        is_hashtag = existing.is_hashtag
        on_radio = existing.on_radio
    elif rejected is not None:
        name = rejected.name
        is_hashtag = name.startswith("#")
        on_radio = False
    else:
        raise HTTPException(status_code=404, detail="Channel not found")
    try:
        stored = await adopt_channel_record(
            key=key,
            name=name,
            is_hashtag=is_hashtag,
            on_radio=on_radio,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=500, detail="Channel was adopted but could not be reloaded"
        ) from exc

    if existing is None:
        from app.routers.packets import _run_historical_channel_decryption

        await _run_historical_channel_decryption(bytes.fromhex(stored.key), stored.key, stored.name)

    if not _is_test_channel(stored):
        await schedule_hashtag_names_publish(
            [stored.name], is_hashtag=is_public_hashtag_channel(stored.name, stored.key)
        )
    _broadcast_channel_update(stored)
    return stored


@router.post("/{key}/refuse", dependencies=[Depends(require("send"))])
async def refuse_channel(key: str) -> dict:
    """Delete a pending channel and remember the key so the catalogue does not reopen it."""
    if is_public_channel_key(key):
        raise HTTPException(
            status_code=400, detail="The canonical Public channel cannot be refused"
        )

    channel = await ChannelRepository.get_by_key(key)
    if channel is None:
        raise HTTPException(status_code=404, detail="Channel not found")
    if channel.membership != "pending":
        raise HTTPException(
            status_code=400,
            detail="Only pending discovered channels can be refused",
        )

    await AppSettingsRepository.add_rejected_channel(channel.key, channel.name)
    await ChannelRepository.delete(channel.key)
    broadcast_event(WsEvent.CHANNEL_DELETED, {"key": channel.key})
    return {"status": "ok", "key": channel.key}


@router.delete("/{key}", dependencies=[Depends(require("send"))])
async def delete_channel(key: str) -> dict:
    """Delete a channel from the database by key.

    The slots holding this channel are emptied too, or the next connect sync would
    adopt it again: a send leaves it on a slot until then, and
    ``keep_channels_on_radio`` keeps it there. The row goes in one transaction with
    a pending clear, dropped once the slots are empty, so any interruption or a radio
    out of reach is handled at the next connect sync.
    """
    if is_public_channel_key(key):
        raise HTTPException(
            status_code=400, detail="The canonical Public channel cannot be deleted"
        )
    if not _CHANNEL_KEY_RE.fullmatch(key):
        raise HTTPException(
            status_code=400, detail="Channel key must be exactly 16 bytes (32 hex chars)"
        )

    logger.info("Deleting a channel from the database")
    deleted = await ChannelRepository.delete_with_slot_clear_pending(key)
    broadcast_event(WsEvent.CHANNEL_DELETED, {"key": key})

    if deleted:
        from app.radio_sync import clear_channel_from_radio_slots

        await clear_channel_from_radio_slots(key)

    return {"status": "ok"}
