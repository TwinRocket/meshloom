"""Marking conversations read, and the ``conversation_read`` event that says so.

The read mark is ``last_read_at`` (whole seconds, server clock) on the contact or the channel: an
incoming message is unread while its ``received_at`` is later. Contract for a paired phone:
``docs/dev/device-pairing.md``, "Read state and radio".
"""

from __future__ import annotations

import time
from typing import Annotated, Literal

from fastapi import HTTPException, Query

from app.auth.ws_events import WsEvent
from app.repository import ChannelRepository, ContactRepository
from app.websocket import broadcast_event

ConversationType = Literal["PRIV", "CHAN"]

# The optional bound of the two ``mark-read`` routes.
UpTo = Annotated[
    int | None,
    Query(
        ge=0,
        description=(
            "`received_at` of the last message shown, as this server gave it (Unix seconds):"
            " later messages stay unread. The read mark never goes back, and a value ahead of the"
            " server's clock counts as now. Absent: read up to now"
        ),
    ),
]


def announce_read(conversation_type: ConversationType, key: str | None, last_read_at: int) -> None:
    """Tell the clients. ``key`` None: every conversation of that type."""
    broadcast_event(
        WsEvent.CONVERSATION_READ,
        {
            "conversation_type": conversation_type,
            "conversation_key": key,
            "last_read_at": last_read_at,
        },
    )


async def mark_read(conversation_type: ConversationType, key: str, up_to: int | None) -> int:
    """Mark one conversation read up to ``up_to`` (None: now). Returns its read mark."""
    repository = ChannelRepository if conversation_type == "CHAN" else ContactRepository
    now = int(time.time())
    if up_to is None:
        mark = now
        moved = await repository.update_last_read_at(key, now)
    else:
        mark = min(up_to, now)
        moved = await repository.advance_last_read_at(key, mark, now=now)
    if moved:
        announce_read(conversation_type, key, mark)
        return mark
    row = await repository.get_by_key(key)
    if up_to is None or row is None:
        raise HTTPException(status_code=500, detail="Failed to update read state")
    return row.last_read_at or 0
