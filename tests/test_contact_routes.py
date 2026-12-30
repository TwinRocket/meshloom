"""Routes read back from a radio that does not give its private key.

The ``meshcore`` library is the real one; only the transport and the radio's answers are fakes.
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from meshcore import EventType, MeshCore
from meshcore.events import Event

from app.background_tasks import drain_background_tasks, pending_background_tasks
from app.event_handlers import on_path_update
from app.models import ContactUpsert
from app.radio import radio_manager
from app.repository import ContactRepository
from app.services.radio_ingest_gate import allow_ingest

ALICE = "ab" * 32
BOB = "cd" * 32


async def _radio(answer_key: str = ALICE) -> MeshCore:
    """A radio that holds the route ``cc`` and names ``answer_key`` in its answer."""
    mc = MeshCore(MagicMock(disconnect=AsyncMock()))
    held = {
        "public_key": answer_key,
        "out_path": "cc",
        "out_path_len": 1,
        "out_path_hash_mode": 0,
    }
    mc.commands.get_contact_by_key = AsyncMock(return_value=Event(EventType.NEXT_CONTACT, held))
    mc.subscribe(EventType.PATH_UPDATE, on_path_update)
    await mc.dispatcher.start()
    await asyncio.sleep(0)  # its loop must run once, or stop() waits for a queue nobody reads
    return mc


async def _learn(mc: MeshCore) -> None:
    await mc.dispatcher.dispatch(Event(EventType.PATH_UPDATE, {"public_key": ALICE}))


async def _until_read_back(mc: MeshCore) -> None:
    async with asyncio.timeout(3):
        while not mc.commands.get_contact_by_key.await_count or pending_background_tasks():
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_disconnect_never_waits_for_a_route_being_read_back(test_db):
    """disconnect() holds the radio lock while meshcore waits for its callbacks."""
    await ContactRepository.upsert(ContactUpsert(public_key=ALICE, name="Alice", type=1))
    hung = []
    for turns in range(14):
        allow_ingest()
        mc = await _radio()
        with patch.object(radio_manager, "_meshcore", mc):
            await _learn(mc)
            for _ in range(turns):
                await asyncio.sleep(0)
            try:
                await asyncio.wait_for(radio_manager.disconnect(), timeout=1)
            except TimeoutError:
                hung.append(turns)
            await drain_background_tasks()
    assert hung == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("answer_key", "stored"), [(ALICE, ("cc", 1)), (BOB, ("aabb", 2))])
async def test_only_the_route_of_the_asked_contact_is_stored(test_db, answer_key, stored):
    """A contact list still streaming sends the same event for every contact."""
    await ContactRepository.upsert(ContactUpsert(public_key=ALICE, name="Alice", type=1))
    await ContactRepository.update_direct_path(ALICE, "aabb", 2, 0)
    mc = await _radio(answer_key)
    with patch.object(radio_manager, "_meshcore", mc):
        await _learn(mc)
        await _until_read_back(mc)
        await radio_manager.disconnect()
    contact = await ContactRepository.get_by_key(ALICE)
    assert contact is not None
    assert (contact.direct_path, contact.direct_path_len) == stored
