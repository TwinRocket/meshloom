"""Shared direct-message ACK application logic."""

import logging

from app.services import dm_ack_tracker
from app.services.messages import BroadcastFn, increment_ack_and_broadcast

logger = logging.getLogger(__name__)


async def apply_dm_ack_code(ack_code: str, *, broadcast_fn: BroadcastFn) -> bool:
    """Apply a DM ACK code using the shared pending/buffered state machine.

    Returns True when the ACK matched a pending message, False when it was buffered.
    """
    # Always, as a radio does: the ACK of a second attempt matches nothing here once the first
    # attempt was acknowledged, but the proxy client that sent it waits for it.
    try:
        from app.radio_proxy.manager import radio_proxy_manager

        radio_proxy_manager.notify_ack(ack_code)
    except Exception:
        logger.debug("Could not pass an ACK to the radio proxy", exc_info=True)

    dm_ack_tracker.cleanup_expired_acks()

    message_id = dm_ack_tracker.pop_pending_ack(ack_code)
    if message_id is None:
        dm_ack_tracker.buffer_unmatched_ack(ack_code)
        return False

    dm_ack_tracker.clear_pending_acks_for_message(message_id)
    await increment_ack_and_broadcast(message_id=message_id, broadcast_fn=broadcast_fn)
    return True
