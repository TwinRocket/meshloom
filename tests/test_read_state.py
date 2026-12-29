"""Reading up to a message, the ``conversation_read`` event and the radio's public key in
``health`` (``docs/dev/device-pairing.md``, "Read state and radio")."""

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.auth.principal import Principal
from app.auth.ws_events import WsEvent
from app.repository import ChannelRepository, ContactRepository, MessageRepository
from app.repository.radio_transport import RadioTransportRepository
from app.services.read_state import mark_read
from app.websocket import WebSocketManager
from tests.auth_helpers import create_user, login, make_client
from tests.test_send_messages import _insert_contact

pytestmark = [pytest.mark.real_auth, pytest.mark.usefixtures("test_db", "fast_argon2")]

CONTACT = "ab" * 32
CHANNEL = "CD" * 16
RADIO = "ef" * 32

# (conversation type, key, its state key, its route)
CONVERSATIONS = [
    pytest.param("PRIV", CONTACT, f"contact-{CONTACT}", f"/api/contacts/{CONTACT}", id="contact"),
    pytest.param("CHAN", CHANNEL, f"channel-{CHANNEL}", f"/api/channels/{CHANNEL}", id="channel"),
]


@pytest.fixture
def events():
    with patch("app.services.read_state.broadcast_event") as broadcast:
        yield lambda: [
            tuple(call.args[1].values())
            for call in broadcast.call_args_list
            if call.args[0] is WsEvent.CONVERSATION_READ
        ]


async def _signed_in(**extra):
    await create_user("owner", **extra)
    client = make_client()
    await login(client, "owner")
    return client


async def _received(kind: str, key: str, *times: int) -> None:
    if kind == "PRIV":
        await _insert_contact(key)
    else:
        await ChannelRepository.upsert(key=key, name="#test", is_hashtag=True, on_radio=False)
    for at in times:
        await MessageRepository.create(
            msg_type=kind, text=f"m{at}", conversation_key=key, sender_timestamp=at, received_at=at
        )


async def _unread(client, state_key: str) -> int:
    return (await client.get("/api/read-state/unreads")).json()["counts"].get(state_key, 0)


@pytest.mark.parametrize(("kind", "key", "state_key", "route"), CONVERSATIONS)
async def test_a_message_after_the_bound_stays_unread(events, kind, key, state_key, route):
    now = int(time.time())
    await _received(kind, key, now - 30, now - 20, now - 10)
    client = await _signed_in()

    seen = await client.post(f"{route}/mark-read", params={"up_to": now - 20})
    assert seen.status_code == 200 and seen.json()["last_read_at"] == now - 20
    assert await _unread(client, state_key) == 1

    # An older bound (another device, a late request) never brings a message back.
    late = await client.post(f"{route}/mark-read", params={"up_to": now - 30})
    assert late.status_code == 200 and late.json()["last_read_at"] == now - 20
    assert await _unread(client, state_key) == 1
    assert events() == [(kind, key, now - 20)]

    # Without the bound, as before: everything up to now.
    plain = await client.post(f"{route}/mark-read")
    assert plain.status_code == 200 and plain.json()["last_read_at"] >= now
    assert await _unread(client, state_key) == 0
    assert len(events()) == 2


@pytest.mark.parametrize(("kind", "key", "state_key", "route"), CONVERSATIONS)
async def test_the_mark_never_stays_ahead_of_the_clock(events, kind, key, state_key, route):
    now = int(time.time())
    await _received(kind, key, now - 10)
    client = await _signed_in()
    ahead = await client.post(f"{route}/mark-read", params={"up_to": now + 10**9})
    assert now <= ahead.json()["last_read_at"] <= time.time()

    # Left by a clock that was ahead: the next bound replaces it.
    repository = ContactRepository if kind == "PRIV" else ChannelRepository
    await repository.update_last_read_at(key, now + 10**9)
    fixed = await client.post(f"{route}/mark-read", params={"up_to": now - 20})
    assert fixed.json()["last_read_at"] == now - 20
    assert await _unread(client, state_key) == 1


@pytest.mark.parametrize("up_to_age", [None, 0, 100])
@pytest.mark.parametrize(("kind", "key", "state_key", "route"), CONVERSATIONS)
async def test_a_mark_set_while_waiting_for_the_lock_never_goes_back(
    test_db, events, kind, key, state_key, route, up_to_age
):
    """The clock is read once the lock is held, not when the call starts."""
    start = 1_830_000_000
    await _received(kind, key)
    repository = ContactRepository if kind == "PRIV" else ChannelRepository
    module = "contacts" if kind == "PRIV" else "channels"
    with patch(f"app.repository.{module}.time.time", return_value=start) as clock:
        async with test_db.tx() as conn:
            late = asyncio.create_task(
                mark_read(kind, key, None if up_to_age is None else start - up_to_age)
            )
            for _ in range(5):
                await asyncio.sleep(0)
            # Meanwhile, five seconds pass and another device marks the conversation.
            clock.return_value = start + 5
            table, column = ("contacts", "public_key") if kind == "PRIV" else ("channels", "key")
            await conn.execute(
                f"UPDATE {table} SET last_read_at = ? WHERE {column} = ?", (start + 5, key)
            )
        assert await late == start + 5
    row = await repository.get_by_key(key)
    assert row is not None and row.last_read_at == start + 5


async def test_a_bad_bound_or_a_missing_conversation_marks_nothing(events):
    await _received("CHAN", CHANNEL, 1000)
    client = await _signed_in()
    for bad in ("-1", "soon", ""):
        answer = await client.post(f"/api/channels/{CHANNEL}/mark-read", params={"up_to": bad})
        assert answer.status_code == 422, bad
    for route in (f"/api/contacts/{CONTACT}", f"/api/channels/{'00' * 16}"):
        assert (await client.post(f"{route}/mark-read?up_to=5")).status_code == 404
    assert events() == []


async def test_mark_all_read_sends_one_event_for_each_type(events):
    client = await _signed_in()
    at = (await client.post("/api/read-state/mark-all-read")).json()["timestamp"]
    (private, channels) = events()
    assert channels == ("CHAN", None, at)
    assert private[:2] == ("PRIV", None) and private[2] <= at


async def test_a_direct_conversation_read_needs_read_private():
    manager = WebSocketManager()
    sockets = {}
    for role in ("kiosk", "viewer"):
        user = await create_user(role, role=role)
        sockets[role] = MagicMock(accept=AsyncMock(), send_text=AsyncMock(), close=AsyncMock())
        await manager.connect(
            sockets[role], Principal(user=user, via="lan", credential="trusted_network")
        )
    for kind, key in (("PRIV", CONTACT), ("CHAN", CHANNEL), ("PRIV", None), ("CHAN", None)):
        manager.broadcast_nowait(
            WsEvent.CONVERSATION_READ,
            {"conversation_type": kind, "conversation_key": key, "last_read_at": 1},
        )
    for client in list(manager.active_connections.values()):
        while not client.queue.empty():
            await asyncio.sleep(0)
    for _ in range(20):  # the last send
        await asyncio.sleep(0)
    counts = {role: ws.send_text.await_count for role, ws in sockets.items()}
    assert counts == {"kiosk": 2, "viewer": 4}
    assert all("PRIV" not in c.args[0] for c in sockets["kiosk"].send_text.await_args_list)
    for ws in sockets.values():
        await manager.disconnect(ws)


async def test_health_names_the_radio_to_a_reader_only():
    reader = await _signed_in(role="viewer")
    assert (await reader.get("/api/health")).json()["radio_public_key"] is None
    await RadioTransportRepository.bind_public_key(RADIO)
    assert (await reader.get("/api/health")).json()["radio_public_key"] == RADIO
    # Another radio is plugged in and waits for a decision: the history is still the first's.
    await RadioTransportRepository.set_identity_gate(
        state="identity_mismatch", previous_public_key=RADIO, new_public_key="12" * 32
    )
    assert (await reader.get("/api/health")).json()["radio_public_key"] == RADIO
    async with make_client() as anonymous:
        assert "radio_public_key" not in (await anonymous.get("/api/health")).json()
