import asyncio
import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from app.auth.ws_events import WsEvent
from app.background_tasks import spawn
from app.data.meshcore_channels import channel_log_label
from app.models import Message, MessagePath
from app.repository import ContactRepository, MessageRepository, RawPacketRepository

if TYPE_CHECKING:
    from app.decoder import DecryptedDirectMessage

logger = logging.getLogger(__name__)

BroadcastFn = Callable[..., Any]


def format_contact_log_target(contact_name: str | None, public_key: str) -> str:
    """Return a human-friendly DM target label for logs."""
    return contact_name or public_key[:12]


def build_message_paths(
    path: str | None,
    received_at: int,
    path_len: int | None = None,
    rssi: int | None = None,
    snr: float | None = None,
) -> list[MessagePath] | None:
    """Build the single-path list used by message payloads."""
    return (
        [
            MessagePath(
                path=path or "", received_at=received_at, path_len=path_len, rssi=rssi, snr=snr
            )
        ]
        if path is not None
        else None
    )


def build_message_model(
    *,
    message_id: int,
    msg_type: str,
    conversation_key: str,
    text: str,
    sender_timestamp: int | None,
    received_at: int,
    paths: list[MessagePath] | None = None,
    txt_type: int = 0,
    signature: str | None = None,
    sender_key: str | None = None,
    outgoing: bool = False,
    acked: int = 0,
    sender_name: str | None = None,
    channel_name: str | None = None,
    packet_id: int | None = None,
    transport_code: int | None = None,
    region: str | None = None,
    packet_hash: str | None = None,
    observer_reach_eligible: bool | None = None,
) -> Message:
    """Build a Message model with the canonical backend payload shape."""
    return Message(
        id=message_id,
        type=msg_type,
        conversation_key=conversation_key,
        text=text,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
        paths=paths,
        txt_type=txt_type,
        signature=signature,
        sender_key=sender_key,
        outgoing=outgoing,
        acked=acked,
        sender_name=sender_name,
        channel_name=channel_name,
        packet_id=packet_id,
        transport_code=transport_code,
        region=region,
        packet_hash=packet_hash,
        observer_reach_eligible=observer_reach_eligible,
    )


def broadcast_message(
    *,
    message: Message,
    broadcast_fn: BroadcastFn,
    realtime: bool | None = None,
    packet_hash: str | None = None,
) -> None:
    """Broadcast a message payload, preserving the caller's broadcast signature."""
    payload = message.model_dump()
    if realtime is False:
        # Historical decryption: lets the client tell an old message stored late from a live one.
        payload["historical"] = True
    if packet_hash is not None:
        payload["packet_hash"] = packet_hash
    if realtime is None:
        broadcast_fn(WsEvent.MESSAGE, payload)
    else:
        broadcast_fn(WsEvent.MESSAGE, payload, realtime=realtime)


async def build_stored_outgoing_channel_message(
    *,
    message_id: int,
    conversation_key: str,
    text: str,
    sender_timestamp: int,
    received_at: int,
    sender_name: str | None,
    sender_key: str | None,
    channel_name: str | None,
    message_repository=MessageRepository,
    packet_hash: str | None = None,
    observer_reach_eligible: bool | None = None,
) -> Message:
    """Build the current payload for a stored outgoing channel message."""
    stored = await message_repository.get_by_id(message_id)
    acked_count, paths = await message_repository.get_ack_and_paths(message_id)
    return build_message_model(
        message_id=message_id,
        msg_type="CHAN",
        conversation_key=conversation_key,
        text=text,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
        paths=paths,
        outgoing=True,
        acked=acked_count,
        sender_name=sender_name,
        sender_key=sender_key,
        channel_name=channel_name,
        packet_hash=(
            packet_hash if packet_hash is not None else (stored.packet_hash if stored else None)
        ),
        observer_reach_eligible=(
            observer_reach_eligible
            if observer_reach_eligible is not None
            else (stored.observer_reach_eligible if stored is not None else True)
        ),
    )


def broadcast_message_acked(
    *,
    message_id: int,
    ack_count: int,
    paths: list[MessagePath] | None,
    packet_id: int | None,
    broadcast_fn: BroadcastFn,
    packet_hash: str | None = None,
    observer_reach_eligible: bool | None = None,
    conversation_type: str | None = None,
) -> None:
    """Broadcast a message_acked payload.

    Only a ``CHAN`` ack reaches clients without ``read_private``; any other
    (or unknown) conversation type stays private (``app/websocket.py``).
    """
    payload: dict[str, Any] = {
        "message_id": message_id,
        "ack_count": ack_count,
        "paths": [path.model_dump() for path in paths] if paths else [],
        "packet_id": packet_id,
    }
    if packet_hash is not None:
        payload["packet_hash"] = packet_hash
    if observer_reach_eligible is not None:
        payload["observer_reach_eligible"] = observer_reach_eligible
    if conversation_type == "CHAN":
        broadcast_fn(WsEvent.MESSAGE_ACKED, payload, audience="read")
    else:
        broadcast_fn(WsEvent.MESSAGE_ACKED, payload)


async def acknowledge_direct_message(*, message_id: int, broadcast_fn: BroadcastFn) -> None:
    """Mark a direct message acknowledged and broadcast it once
    (``read_private``: the default audience of ``message_acked``).

    Each attempt has its own ACK code, and the ACKs of two attempts can cross: the database
    decides which one is the first.
    """
    if await MessageRepository.mark_acknowledged(message_id):
        broadcast_fn(WsEvent.MESSAGE_ACKED, {"message_id": message_id, "ack_count": 1})


async def claim_echo_as_outgoing(
    *,
    echo: Message,
    sender_key: str | None,
    channel_name: str | None,
    broadcast_fn: BroadcastFn,
    message_repository=MessageRepository,
) -> Message:
    """Our own channel message, stored as received from its echo, becomes a sent message.

    ``realtime=False``: bots, integrations and notifications already had it.
    """
    if not await message_repository.claim_as_outgoing(echo.id, sender_key):
        return echo
    message = await message_repository.get_by_id(echo.id) or echo
    message.channel_name = channel_name
    broadcast_message(message=message, broadcast_fn=broadcast_fn, realtime=False)
    return message


async def reconcile_duplicate_message(
    *,
    existing_msg: Message,
    packet_id: int | None,
    path: str | None,
    received_at: int,
    path_len: int | None,
    rssi: int | None = None,
    snr: float | None = None,
    broadcast_fn: BroadcastFn,
    packet_hash: str | None = None,
    observer_reach_eligible: bool | None = None,
    hash_is_flood: bool | None = None,
    message_repository=MessageRepository,
) -> None:
    logger.debug(
        "Duplicate %s for %s (msg_id=%d, outgoing=%s) - adding path",
        existing_msg.type,
        existing_msg.conversation_key[:12],
        existing_msg.id,
        existing_msg.outgoing,
    )

    if path is not None:
        paths = await MessageRepository.add_path(
            existing_msg.id, path, received_at, path_len, rssi=rssi, snr=snr
        )
    else:
        paths = existing_msg.paths or []

    if existing_msg.outgoing and existing_msg.type == "CHAN":
        ack_count = await MessageRepository.increment_ack_count(existing_msg.id)
    else:
        ack_count = existing_msg.acked

    representative_packet_id = (
        existing_msg.packet_id if existing_msg.packet_id is not None else packet_id
    )

    stored_hash, stored_eligible = existing_msg.packet_hash, existing_msg.observer_reach_eligible
    if packet_hash is not None or observer_reach_eligible is not None:
        stored_hash, stored_eligible = await message_repository.apply_observer_reach(
            existing_msg.id,
            packet_hash=packet_hash,
            observer_reach_eligible=observer_reach_eligible,
            hash_is_flood=True if existing_msg.type == "CHAN" else hash_is_flood,
        )

    if existing_msg.outgoing or path is not None:
        broadcast_message_acked(
            message_id=existing_msg.id,
            ack_count=ack_count,
            paths=paths,
            packet_id=representative_packet_id,
            broadcast_fn=broadcast_fn,
            packet_hash=stored_hash,
            observer_reach_eligible=stored_eligible,
            conversation_type=existing_msg.type,
        )

    if packet_id is not None:
        await RawPacketRepository.mark_decrypted(packet_id, existing_msg.id)


async def handle_duplicate_message(
    *,
    packet_id: int | None,
    msg_type: str,
    conversation_key: str,
    text: str,
    sender_timestamp: int,
    outgoing: bool | None = None,
    path: str | None,
    received_at: int,
    path_len: int | None = None,
    rssi: int | None = None,
    snr: float | None = None,
    broadcast_fn: BroadcastFn,
    packet_hash: str | None = None,
    observer_reach_eligible: bool | None = None,
    hash_is_flood: bool | None = None,
) -> None:
    """Handle a duplicate message by updating paths/acks on the existing record."""
    existing_msg = await MessageRepository.get_by_content(
        msg_type=msg_type,
        conversation_key=conversation_key,
        text=text,
        sender_timestamp=sender_timestamp,
        outgoing=outgoing,
    )
    if not existing_msg:
        label = "message" if msg_type == "CHAN" else "DM"
        logger.warning(
            "Duplicate %s for %s but couldn't find existing",
            label,
            conversation_key[:12],
        )
        return

    await reconcile_duplicate_message(
        existing_msg=existing_msg,
        packet_id=packet_id,
        path=path,
        received_at=received_at,
        path_len=path_len,
        rssi=rssi,
        snr=snr,
        broadcast_fn=broadcast_fn,
        packet_hash=packet_hash,
        observer_reach_eligible=observer_reach_eligible,
        hash_is_flood=True if msg_type == "CHAN" else hash_is_flood,
    )


async def create_message_from_decrypted(
    *,
    packet_id: int,
    channel_key: str,
    sender: str | None,
    message_text: str,
    timestamp: int,
    received_at: int | None = None,
    path: str | None = None,
    path_len: int | None = None,
    rssi: int | None = None,
    snr: float | None = None,
    channel_name: str | None = None,
    realtime: bool = True,
    broadcast_fn: BroadcastFn,
    packet_hash: str | None = None,
    transport_code: int | None = None,
    region: str | None = None,
    observer_reach_eligible: bool | None = True,
) -> int | None:
    """Store and broadcast a decrypted channel message."""
    received = received_at or int(time.time())
    text = f"{sender}: {message_text}" if sender else message_text
    channel_key_normalized = channel_key.upper()

    resolved_sender_key: str | None = None
    if sender:
        candidates = await ContactRepository.get_by_name(sender)
        if len(candidates) == 1:
            resolved_sender_key = candidates[0].public_key

    msg_id = await MessageRepository.create(
        msg_type="CHAN",
        text=text,
        conversation_key=channel_key_normalized,
        sender_timestamp=timestamp,
        received_at=received,
        path=path,
        path_len=path_len,
        rssi=rssi,
        snr=snr,
        sender_name=sender,
        sender_key=resolved_sender_key,
        transport_code=transport_code,
        region=region,
        packet_hash=packet_hash,
        observer_reach_eligible=observer_reach_eligible,
    )

    if msg_id is None:
        await handle_duplicate_message(
            packet_id=packet_id,
            msg_type="CHAN",
            conversation_key=channel_key_normalized,
            text=text,
            sender_timestamp=timestamp,
            outgoing=None,
            path=path,
            received_at=received,
            path_len=path_len,
            rssi=rssi,
            snr=snr,
            broadcast_fn=broadcast_fn,
            packet_hash=packet_hash,
            observer_reach_eligible=observer_reach_eligible,
            hash_is_flood=True,
        )
        return None

    logger.info(
        "Stored channel message for %r (msg ID %d)",
        channel_log_label(channel_name, channel_key_normalized),
        msg_id,
    )
    await RawPacketRepository.mark_decrypted(packet_id, msg_id)

    broadcast_message(
        message=build_message_model(
            message_id=msg_id,
            msg_type="CHAN",
            conversation_key=channel_key_normalized,
            text=text,
            sender_timestamp=timestamp,
            received_at=received,
            paths=build_message_paths(path, received, path_len, rssi=rssi, snr=snr),
            sender_name=sender,
            sender_key=resolved_sender_key,
            channel_name=channel_name,
            packet_id=packet_id,
            transport_code=transport_code,
            region=region,
            packet_hash=packet_hash,
            observer_reach_eligible=observer_reach_eligible,
        ),
        broadcast_fn=broadcast_fn,
        realtime=realtime,
        packet_hash=packet_hash,
    )

    return msg_id


async def backfill_message_regions(known_regions: list[str]) -> dict[str, int]:
    """Re-resolve region scope for stored channel messages that still have a raw packet.

    Region is normally resolved at ingest, so messages stored before the feature
    existed (or before a region was added to the list) carry no region. This walks
    every CHAN message that still has a retained raw packet, recomputes its
    transport code, and persists the resolved region.

    Messages whose raw packet has been purged cannot be re-evaluated.

    Returns counts: ``scanned`` (messages examined), ``scoped`` (transport-routed),
    and ``named`` (matched a known region).
    """
    from app.path_utils import parse_packet_envelope
    from app.region_resolver import resolve_region

    scanned = scoped = named = 0
    async for message_id, raw_bytes in MessageRepository.stream_chan_messages_with_raw():
        scanned += 1
        env = parse_packet_envelope(raw_bytes)
        if env is None or env.transport_codes is None:
            continue
        scoped += 1
        transport_code = env.transport_codes[0]
        region = resolve_region(int(env.payload_type), env.payload, transport_code, known_regions)
        if region:
            named += 1
        await MessageRepository.set_transport_scope(message_id, transport_code, region)

    logger.info("Region backfill complete: scanned=%d scoped=%d named=%d", scanned, scoped, named)
    return {"scanned": scanned, "scoped": scoped, "named": named}


_region_backfill_task: asyncio.Task | None = None
_region_backfill_pending: list[str] | None = None


def schedule_region_backfill(known_regions: list[str]) -> asyncio.Task:
    """Single-flight region backfill.

    A backfill walks every CHAN message with a retained raw packet, so two of
    them must never run side by side. While one is running, further requests
    only record the newest region list; one follow-up pass runs with it once
    the current pass ends.
    """
    global _region_backfill_task, _region_backfill_pending

    if _region_backfill_task is not None and not _region_backfill_task.done():
        _region_backfill_pending = list(known_regions)
        return _region_backfill_task

    async def _run(regions: list[str] | None) -> None:
        global _region_backfill_pending
        while regions is not None:
            await backfill_message_regions(regions)
            regions, _region_backfill_pending = _region_backfill_pending, None

    _region_backfill_pending = None
    _region_backfill_task = spawn(_run(list(known_regions)), name="region-backfill")
    return _region_backfill_task


async def create_dm_message_from_decrypted(
    *,
    packet_id: int,
    decrypted: "DecryptedDirectMessage",
    their_public_key: str,
    our_public_key: str | None,
    received_at: int | None = None,
    path: str | None = None,
    path_len: int | None = None,
    rssi: int | None = None,
    snr: float | None = None,
    outgoing: bool = False,
    realtime: bool = True,
    broadcast_fn: BroadcastFn,
    packet_hash: str | None = None,
    transport_code: int | None = None,
    region: str | None = None,
    observer_reach_eligible: bool | None = None,
    hash_is_flood: bool | None = None,
) -> int | None:
    """Store and broadcast a decrypted direct message."""
    from app.services.dm_ingest import ingest_decrypted_direct_message

    message = await ingest_decrypted_direct_message(
        packet_id=packet_id,
        decrypted=decrypted,
        their_public_key=their_public_key,
        received_at=received_at,
        path=path,
        path_len=path_len,
        rssi=rssi,
        snr=snr,
        outgoing=outgoing,
        realtime=realtime,
        broadcast_fn=broadcast_fn,
        packet_hash=packet_hash,
        transport_code=transport_code,
        region=region,
        observer_reach_eligible=observer_reach_eligible,
        hash_is_flood=hash_is_flood,
    )
    return message.id if message is not None else None


async def create_fallback_channel_message(
    *,
    conversation_key: str,
    message_text: str,
    sender_timestamp: int,
    received_at: int,
    path: str | None,
    path_len: int | None,
    txt_type: int,
    sender_name: str | None,
    channel_name: str | None,
    broadcast_fn: BroadcastFn,
    message_repository=MessageRepository,
) -> Message | None:
    """Store and broadcast a CHANNEL_MSG_RECV fallback channel message."""
    conversation_key_normalized = conversation_key.upper()
    text = f"{sender_name}: {message_text}" if sender_name else message_text

    resolved_sender_key: str | None = None
    if sender_name:
        candidates = await ContactRepository.get_by_name(sender_name)
        if len(candidates) == 1:
            resolved_sender_key = candidates[0].public_key

    msg_id = await message_repository.create(
        msg_type="CHAN",
        text=text,
        conversation_key=conversation_key_normalized,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
        path=path,
        path_len=path_len,
        txt_type=txt_type,
        sender_name=sender_name,
        sender_key=resolved_sender_key,
    )
    if msg_id is None:
        await handle_duplicate_message(
            packet_id=None,
            msg_type="CHAN",
            conversation_key=conversation_key_normalized,
            text=text,
            sender_timestamp=sender_timestamp,
            outgoing=None,
            path=path,
            received_at=received_at,
            path_len=path_len,
            broadcast_fn=broadcast_fn,
        )
        return None

    message = build_message_model(
        message_id=msg_id,
        msg_type="CHAN",
        conversation_key=conversation_key_normalized,
        text=text,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
        paths=build_message_paths(path, received_at, path_len),
        txt_type=txt_type,
        sender_name=sender_name,
        sender_key=resolved_sender_key,
        channel_name=channel_name,
    )
    broadcast_message(message=message, broadcast_fn=broadcast_fn)
    return message


async def create_outgoing_direct_message(
    *,
    conversation_key: str,
    text: str,
    sender_timestamp: int,
    received_at: int,
    broadcast_fn: BroadcastFn,
    message_repository=MessageRepository,
) -> Message | None:
    """Store and broadcast an outgoing direct message.

    If an RF echo already created the outgoing row (echo-first race), reuse it
    instead of inserting a second hash-less send row.
    """
    from app.services.dm_ingest import decrypted_dm_store_lock

    async with decrypted_dm_store_lock:
        existing = await message_repository.get_by_content(
            msg_type="PRIV",
            conversation_key=conversation_key,
            text=text,
            sender_timestamp=sender_timestamp,
            outgoing=True,
        )
        if existing is not None:
            return existing

        msg_id = await message_repository.create(
            msg_type="PRIV",
            text=text,
            conversation_key=conversation_key,
            sender_timestamp=sender_timestamp,
            received_at=received_at,
            outgoing=True,
        )
        if msg_id is None:
            return None

        message = build_message_model(
            message_id=msg_id,
            msg_type="PRIV",
            conversation_key=conversation_key,
            text=text,
            sender_timestamp=sender_timestamp,
            received_at=received_at,
            outgoing=True,
            acked=0,
        )
        broadcast_message(message=message, broadcast_fn=broadcast_fn)
        return message


async def create_outgoing_channel_message(
    *,
    conversation_key: str,
    text: str,
    sender_timestamp: int,
    received_at: int,
    sender_name: str | None,
    sender_key: str | None,
    channel_name: str | None,
    broadcast_fn: BroadcastFn,
    broadcast: bool = True,
    message_repository=MessageRepository,
) -> Message | None:
    """Store and broadcast an outgoing channel message."""
    from app.decoder import outgoing_group_text_packet_hash

    packet_hash = outgoing_group_text_packet_hash(conversation_key, sender_timestamp, text)
    storing = asyncio.ensure_future(
        message_repository.create(
            msg_type="CHAN",
            text=text,
            conversation_key=conversation_key,
            sender_timestamp=sender_timestamp,
            received_at=received_at,
            outgoing=True,
            sender_name=sender_name,
            sender_key=sender_key,
            packet_hash=packet_hash,
            observer_reach_eligible=True,
        )
    )
    try:
        msg_id = await asyncio.shield(storing)
    except asyncio.CancelledError:
        # A commit that started goes through even when its caller stops: let the insert end, to
        # know the row and drop it. Nothing was transmitted.
        msg_id = await storing
        if msg_id is not None:
            await message_repository.delete_by_id(msg_id)
        raise
    if msg_id is None:
        return None

    try:
        stored = await message_repository.get_by_id(msg_id)
        message = await build_stored_outgoing_channel_message(
            message_id=msg_id,
            conversation_key=conversation_key,
            text=text,
            sender_timestamp=sender_timestamp,
            received_at=received_at,
            sender_name=sender_name,
            sender_key=sender_key,
            channel_name=channel_name,
            message_repository=message_repository,
            packet_hash=stored.packet_hash if stored is not None else packet_hash,
            observer_reach_eligible=(
                stored.observer_reach_eligible if stored is not None else True
            ),
        )
    except BaseException:
        # Cut short before the caller knows the row: nothing was transmitted, so drop it.
        await message_repository.delete_by_id(msg_id)
        raise
    if broadcast:
        broadcast_message(message=message, broadcast_fn=broadcast_fn)
    return message
