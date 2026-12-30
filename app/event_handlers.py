import asyncio
import logging
import time
from typing import TYPE_CHECKING

from meshcore import EventType

from app.auth.ws_events import WsEvent
from app.background_tasks import spawn
from app.keystore import has_private_key
from app.log_redaction import MESSAGE_TEXT_TYPES
from app.models import CONTACT_TYPE_ROOM, Contact, ContactUpsert
from app.packet_processor import process_raw_packet
from app.repository import (
    ContactRepository,
)
from app.services import dm_ack_tracker
from app.services.contact_reconciliation import (
    promote_prefix_contacts_for_contact,
    record_contact_name_and_reconcile,
)
from app.services.contact_routes import read_back_learnt_route, store_learnt_route
from app.services.dm_ack_apply import apply_dm_ack_code
from app.services.dm_ingest import (
    ingest_fallback_direct_message,
    resolve_direct_message_sender_metadata,
    resolve_fallback_direct_message_context,
)
from app.services.radio_ingest_gate import ingest_allowed
from app.websocket import broadcast_event

if TYPE_CHECKING:
    from meshcore.events import Event, Subscription

logger = logging.getLogger(__name__)

# Track active subscriptions so we can unsubscribe before re-registering
# This prevents handler duplication after reconnects
_active_subscriptions: list["Subscription"] = []
# Disconnects started by a callback (``on_library_connected``), kept until they end.
_teardown_tasks: set[asyncio.Task[None]] = set()


def track_pending_ack(expected_ack: str, message_id: int, timeout_ms: int) -> bool:
    """Compatibility wrapper for pending DM ACK tracking."""
    return dm_ack_tracker.track_pending_ack(expected_ack, message_id, timeout_ms)


def cleanup_expired_acks() -> None:
    """Compatibility wrapper for expiring stale DM ACK entries."""
    dm_ack_tracker.cleanup_expired_acks()


async def _observe_unstored_dm(contact: Contact | None, payload: dict, received_at: int) -> None:
    """A DM that is decoded but never stored (a repeater's reply, a CLI response) is still a
    sighting of a watched node, counted once per (sender, timestamp, text) across both ingest
    paths. A prefix-only sender has no full key and cannot be watched."""
    if contact is None:
        return
    from app.notifications.watched_nodes import claim_unstored_dm, observe_sighting

    ts = payload.get("sender_timestamp")
    if not claim_unstored_dm(
        contact.public_key, ts if ts is not None else received_at, payload.get("text", "")
    ):
        return
    await observe_sighting(
        contact.public_key,
        name=contact.name or "",
        contact_type=contact.type or 0,
        previous_seen=contact.last_seen,
        now=received_at,
    )


async def on_contact_message(event: "Event") -> None:
    """Handle incoming direct messages from MeshCore library.

    NOTE: DMs are primarily handled by the packet processor via RX_LOG_DATA,
    which decrypts using our exported private key. This handler exists as a
    fallback for cases where:
    1. The private key couldn't be exported (firmware without ENABLE_PRIVATE_KEY_EXPORT,
       or a radio proxy)
    2. The packet processor couldn't match the sender to a known contact

    The packet processor handles: decryption, storage, broadcast, bot trigger.
    This handler adapts CONTACT_MSG_RECV payloads into the shared DM ingest
    workflow, which reconciles duplicates against the packet pipeline when possible.
    """
    if not ingest_allowed():
        logger.debug("Skipping CONTACT_MSG_RECV because radio ingest is closed")
        return
    payload = event.payload

    # Skip CLI texts: the answers are handled by the command endpoint, and none is a message
    txt_type = payload.get("txt_type", 0)
    if txt_type not in MESSAGE_TEXT_TYPES:
        logger.debug(
            "Skipping CLI text from %s (txt_type=%s)", payload.get("pubkey_prefix"), txt_type
        )
        # Not stored, but the node was heard. Only a known contact can be watched.
        prefix = payload.get("public_key") or payload.get("pubkey_prefix", "")
        if prefix:
            try:
                known = await ContactRepository.get_by_key_or_prefix(prefix.lower())
            except Exception:
                known = None
            await _observe_unstored_dm(known, payload, int(time.time()))
        return

    # Get full public key if available, otherwise use prefix
    sender_pubkey = payload.get("public_key") or payload.get("pubkey_prefix", "")
    received_at = int(time.time())

    context = await resolve_fallback_direct_message_context(
        sender_public_key=sender_pubkey,
        received_at=received_at,
        broadcast_fn=broadcast_event,
        contact_repository=ContactRepository,
        log=logger,
    )
    if context.skip_storage:
        logger.debug(
            "Skipping message from repeater %s (not stored in chat history)",
            context.conversation_key[:12],
        )
        await _observe_unstored_dm(context.contact, payload, received_at)
        return

    # Try to create or reconcile the message via the shared DM ingest service.
    ts = payload.get("sender_timestamp")
    sender_timestamp = ts if ts is not None else received_at
    path = payload.get("path")
    path_len = payload.get("path_len")
    sender_name = context.sender_name
    sender_key = context.sender_key
    signature = payload.get("signature")
    if (
        context.contact is not None
        and context.contact.type == CONTACT_TYPE_ROOM
        and txt_type == 2
        and isinstance(signature, str)
        and signature
    ):
        sender_name, sender_key = await resolve_direct_message_sender_metadata(
            sender_public_key=signature,
            received_at=received_at,
            broadcast_fn=broadcast_event,
            contact_repository=ContactRepository,
            log=logger,
        )
    message = await ingest_fallback_direct_message(
        conversation_key=context.conversation_key,
        text=payload.get("text", ""),
        sender_timestamp=sender_timestamp,
        received_at=received_at,
        path=path,
        path_len=path_len,
        txt_type=txt_type,
        signature=signature,
        sender_name=sender_name,
        sender_key=sender_key,
        broadcast_fn=broadcast_event,
        update_last_contacted_key=context.contact.public_key.lower() if context.contact else None,
    )

    if message is None:
        # Already handled by packet processor (or exact duplicate) - nothing more to do
        logger.debug(
            "DM from %s already processed by packet processor", context.conversation_key[:12]
        )
        return

    # If we get here, the packet processor didn't handle this message
    # (likely because private key export is not available)
    logger.debug(
        "DM from %s handled by event handler (fallback path)", context.conversation_key[:12]
    )

    # Counted as a sighting like on the packet-processor path. Only reached when this
    # path stored the message, so one DM never counts twice. A prefix-only sender has no full
    # key and cannot be watched.
    if context.contact is not None:
        from app.notifications.watched_nodes import observe_sighting

        await observe_sighting(
            context.contact.public_key,
            name=context.contact.name or "",
            contact_type=context.contact.type or 0,
            previous_seen=context.contact.last_seen,
            now=received_at,
        )


async def on_rx_log_data(event: "Event") -> None:
    """Store raw RF packet data and process via centralized packet processor.

    This is the unified entry point for all RF packets. The packet processor
    handles channel messages (GROUP_TEXT) and advertisements (ADVERT).
    """
    if not ingest_allowed():
        logger.debug("Skipping RX_LOG_DATA because radio ingest is closed")
        return
    payload = event.payload
    logger.debug("Received RX log data packet")

    if "payload" not in payload:
        logger.warning("RX_LOG_DATA event missing 'payload' field")
        return

    raw_hex = payload["payload"]
    raw_bytes = bytes.fromhex(raw_hex)

    await process_raw_packet(
        raw_bytes=raw_bytes,
        snr=payload.get("snr"),
        rssi=payload.get("rssi"),
    )


async def on_path_update(event: "Event") -> None:
    """Handle path update events."""
    if not ingest_allowed():
        logger.debug("Skipping PATH_UPDATE because radio ingest is closed")
        return
    payload = event.payload
    public_key = str(payload.get("public_key", "")).lower()
    pubkey_prefix = str(payload.get("pubkey_prefix", "")).lower()

    contact: Contact | None = None
    if public_key:
        logger.debug("Path update for %s", public_key[:12])
        contact = await ContactRepository.get_by_key(public_key)
    elif pubkey_prefix:
        # Legacy compatibility: older payloads may only include a prefix.
        logger.debug("Path update for prefix %s", pubkey_prefix)
        contact = await ContactRepository.get_by_key_prefix(pubkey_prefix)
    else:
        logger.debug("PATH_UPDATE missing public_key/pubkey_prefix, skipping")
        return

    if not contact:
        return

    # PATH_UPDATE is a serial control push event from firmware (not an RF packet).
    # Current meshcore payloads only include public_key for this event.
    # With the radio's private key, the route comes from the RF packet
    # (RX_LOG_DATA -> process_raw_packet); without it, only the radio can tell.
    path = payload.get("path")
    path_len = payload.get("path_len")
    path_hash_mode = payload.get("path_hash_mode")
    if path is None or path_len is None:
        if not has_private_key():
            # Never wait for the radio lock in a meshcore callback: MeshCore.disconnect() holds it
            # while it waits for the callbacks in flight.
            spawn(read_back_learnt_route(contact), name="read-back-learnt-route")
        return

    try:
        normalized_path_len = int(path_len)
    except (TypeError, ValueError):
        logger.warning(
            "Invalid path_len in PATH_UPDATE for %s: %r", contact.public_key[:12], path_len
        )
        return

    normalized_path_hash_mode: int | None
    if path_hash_mode is None:
        # Legacy firmware/library payloads only support 1-byte hop hashes.
        normalized_path_hash_mode = -1 if normalized_path_len == -1 else 0
    else:
        try:
            normalized_path_hash_mode = int(path_hash_mode)
        except (TypeError, ValueError):
            logger.warning(
                "Invalid path_hash_mode in PATH_UPDATE for %s: %r",
                contact.public_key[:12],
                path_hash_mode,
            )
            normalized_path_hash_mode = None

    await store_learnt_route(
        contact,
        str(path),
        normalized_path_len,
        normalized_path_hash_mode,
        updated_at=int(time.time()),
    )


async def on_new_contact(event: "Event") -> None:
    """Handle new contact from radio's internal contact database.

    This is different from RF advertisements - these are contacts synced
    from the radio's stored contact list.
    """
    if not ingest_allowed():
        logger.debug("Skipping NEW_CONTACT because radio ingest is closed")
        return
    payload = event.payload
    public_key = payload.get("public_key", "")

    if not public_key:
        logger.warning("Received new contact event with no public_key, skipping")
        return

    logger.debug("New contact: %s", public_key[:12])

    contact_upsert = ContactUpsert.from_radio_dict(public_key.lower(), payload, on_radio=False)

    # Block new contacts whose type is in discovery_blocked_types, matching
    # the same guard in _process_advertisement.  Existing contacts (already
    # in the DB) are always updated.
    existing = await ContactRepository.get_by_key(public_key.lower())
    contact_type = contact_upsert.type or 0
    if existing is None and contact_type > 0:
        from app.repository import AppSettingsRepository

        settings = await AppSettingsRepository.get()
        if contact_type in settings.discovery_blocked_types:
            logger.debug(
                "Skipping new contact %s: type %d is in discovery_blocked_types",
                public_key[:12],
                contact_type,
            )
            return

    # Intentionally do not set first_seen or last_seen here: NEW_CONTACT
    # fires from the radio's stored contact DB, not an RF observation.
    # Both first_seen and last_seen are RF-only timestamps — they track
    # the first and most recent time we actually heard this pubkey over
    # the air (adverts, messages, path updates). Contacts synced from the
    # radio's internal DB without any RF activity stay NULL until a real
    # RF observation fills them in.
    inserted = await ContactRepository.upsert_reporting_insert(contact_upsert)
    promoted_keys = await promote_prefix_contacts_for_contact(
        public_key=public_key,
        log=logger,
    )

    adv_name = payload.get("adv_name")
    await record_contact_name_and_reconcile(
        public_key=public_key,
        contact_name=adv_name,
        timestamp=int(time.time()),
        log=logger,
    )

    # Read back from DB so the broadcast includes all fields (last_contacted,
    # last_read_at, etc.) matching the REST Contact shape exactly.
    db_contact = await ContactRepository.get_by_key(public_key)
    broadcast_event(
        WsEvent.CONTACT,
        (
            db_contact.model_dump()
            if db_contact
            else Contact(**contact_upsert.model_dump(exclude_none=True)).model_dump()
        ),
    )
    if db_contact:
        for old_key in promoted_keys:
            broadcast_event(
                WsEvent.CONTACT_RESOLVED,
                {
                    "previous_public_key": old_key,
                    "contact": db_contact.model_dump(),
                },
            )

    if inserted:
        from app.push.first_seen import maybe_notify_contact_first_seen

        notify_contact = db_contact or Contact(**contact_upsert.model_dump(exclude_none=True))
        await maybe_notify_contact_first_seen(
            notify_contact,
            origin="radio_event",
            promoted_keys=promoted_keys,
        )


async def on_ack(event: "Event") -> None:
    """Handle ACK events for direct messages."""
    if not ingest_allowed():
        logger.debug("Skipping ACK because radio ingest is closed")
        return
    payload = event.payload
    ack_code = payload.get("code", "")

    if not ack_code:
        logger.debug("Received ACK with no code")
        return

    logger.debug("Received ACK with code %s", ack_code)
    matched = await apply_dm_ack_code(ack_code, broadcast_fn=broadcast_event)
    if matched:
        logger.info("ACK received for code %s", ack_code)
    else:
        logger.debug("ACK code %s does not match any pending messages", ack_code)


async def on_self_info(event: "Event") -> None:
    """A fresh SELF_INFO (appstart): re-bind with Community if the position moved."""
    from app.services.observer_position import note_radio_self_info

    note_radio_self_info(getattr(event, "payload", None))


async def on_library_connected(event: "Event") -> None:
    """Re-run the identity gate when meshcore_py auto-reconnects the transport."""
    payload = event.payload if isinstance(getattr(event, "payload", None), dict) else {}
    if not payload.get("reconnected"):
        return
    from app.services.radio_identity import evaluate_connected_identity
    from app.services.radio_ingest_gate import deny_ingest
    from app.services.radio_runtime import radio_runtime
    from app.websocket import broadcast_health

    deny_ingest()
    radio_runtime._setup_complete = False
    mc = radio_runtime.meshcore
    if mc is None:
        return
    decision = await evaluate_connected_identity(mc)
    if decision != "continue":
        logger.warning("Library reconnect blocked by radio identity gate")

        async def tear_down() -> None:
            await radio_runtime.pause_connection()
            broadcast_health(False, radio_runtime.connection_info)

        # Never disconnect from a meshcore callback: MeshCore.disconnect() waits for the callbacks
        # in flight, this one included, while holding the radio operation lock. Adopting the
        # radio, and stopping the process, would then wait forever.
        task = asyncio.create_task(tear_down())
        _teardown_tasks.add(task)
        task.add_done_callback(_teardown_tasks.discard)


async def on_library_disconnected(_event: "Event") -> None:
    """Close ingest as soon as meshcore_py drops the transport."""
    from app.services.radio_ingest_gate import deny_ingest
    from app.services.radio_runtime import radio_runtime

    deny_ingest()
    radio_runtime._setup_complete = False


def unregister_event_handlers() -> None:
    """Drop MeshCore subscriptions without registering replacements."""
    global _active_subscriptions
    for sub in _active_subscriptions:
        try:
            sub.unsubscribe()
        except Exception:
            pass
    _active_subscriptions.clear()


def register_event_handlers(meshcore) -> None:
    """Register event handlers with the MeshCore instance.

    Note: CHANNEL_MSG_RECV and ADVERTISEMENT events are NOT subscribed.
    These are handled by the packet processor via RX_LOG_DATA to avoid
    duplicate processing and ensure consistent handling.

    This function is safe to call multiple times (e.g., after reconnect).
    Existing handlers are unsubscribed before new ones are registered.
    """
    global _active_subscriptions

    # Unsubscribe existing handlers to prevent duplication after reconnects.
    # Try/except handles the case where the old dispatcher is in a bad state
    # (e.g., after reconnect with a new MeshCore instance).
    for sub in _active_subscriptions:
        try:
            sub.unsubscribe()
        except Exception:
            pass  # Old dispatcher may be gone, that's fine
    _active_subscriptions.clear()

    # Register handlers and track subscriptions
    _active_subscriptions.append(meshcore.subscribe(EventType.CONTACT_MSG_RECV, on_contact_message))
    _active_subscriptions.append(meshcore.subscribe(EventType.RX_LOG_DATA, on_rx_log_data))
    _active_subscriptions.append(meshcore.subscribe(EventType.PATH_UPDATE, on_path_update))
    _active_subscriptions.append(meshcore.subscribe(EventType.NEW_CONTACT, on_new_contact))
    _active_subscriptions.append(meshcore.subscribe(EventType.ACK, on_ack))
    _active_subscriptions.append(meshcore.subscribe(EventType.SELF_INFO, on_self_info))
    if hasattr(EventType, "CONNECTED"):
        _active_subscriptions.append(meshcore.subscribe(EventType.CONNECTED, on_library_connected))
    if hasattr(EventType, "DISCONNECTED"):
        _active_subscriptions.append(
            meshcore.subscribe(EventType.DISCONNECTED, on_library_disconnected)
        )
    logger.info("Event handlers registered")
