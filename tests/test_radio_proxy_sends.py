"""What a radio proxy client is told of its sends, and what its retries become.

The client is the pinned ``meshcore`` library over TCP; only the host radio is a mock.
"""

import asyncio
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from meshcore import EventType

from app.channel_constants import PUBLIC_CHANNEL_KEY, PUBLIC_CHANNEL_NAME
from app.models import ContactUpsert
from app.radio import radio_manager
from app.repository import ChannelRepository, ContactRepository, MessageRepository
from app.services import dm_ack_tracker
from app.services.dm_ack_apply import apply_dm_ack_code
from tests.test_radio_proxy import _connect_client, _make_host_radio, _started_proxy

ALICE = "ab" * 32
CLIENT_TIME = 1_700_000_000
UNSUPPORTED, NOT_FOUND, TABLE_FULL, ILLEGAL_ARG = 1, 2, 3, 6


def _event(event_type, payload=None):
    return MagicMock(type=event_type, payload=payload or {})


def _sent(ack: bytes):
    return _event(EventType.MSG_SENT, {"expected_ack": ack, "suggested_timeout": 2500})


@pytest.fixture(autouse=True)
def _fresh_acks():
    dm_ack_tracker.clear_all()
    yield
    dm_ack_tracker.clear_all()


@asynccontextmanager
async def _client(test_db, host):
    """A client of the proxy, with one contact and the public channel in slot 0."""
    await ContactRepository.upsert(ContactUpsert(public_key=ALICE, name="Alice", type=1))
    await ChannelRepository.upsert(PUBLIC_CHANNEL_KEY, PUBLIC_CHANNEL_NAME, on_radio=True)
    async with _started_proxy(test_db) as (manager, port):
        with (
            patch.object(radio_manager, "_meshcore", host),
            patch("app.radio_proxy.manager.radio_proxy_manager", manager),
        ):
            mc = await _connect_client(port)
            try:
                await mc.commands.get_channel(0)
                yield mc
            finally:
                await mc.disconnect()


async def _stored(msg_type: str):
    return [row for row in await MessageRepository.get_all() if row.type == msg_type]


async def _error_of(send) -> int:
    result = await send
    assert result.type == EventType.ERROR
    return result.payload["error_code"]


async def test_a_send_that_never_reached_the_radio_says_so(test_db):
    host = _make_host_radio()
    async with _client(test_db, host) as mc:
        assert await _error_of(mc.commands.send_msg("cd" * 32, "who?")) == NOT_FOUND
        assert await _error_of(mc.commands.send_chan_msg(4, "where?")) == NOT_FOUND
        assert await _error_of(mc.commands.send_msg(ALICE, "x" * 157)) == ILLEGAL_ARG
        assert await _error_of(mc.commands.send_chan_msg(0, "x" * 157)) == ILLEGAL_ARG
        host.commands.add_contact = AsyncMock(side_effect=OSError("link lost"))
        assert await _error_of(mc.commands.send_msg(ALICE, "hi")) == TABLE_FULL
        with patch.object(radio_manager, "_meshcore", None):
            assert await _error_of(mc.commands.send_msg(ALICE, "hi")) == TABLE_FULL
            assert await _error_of(mc.commands.send_chan_msg(0, "hi")) == TABLE_FULL
    host.commands.send_msg.assert_not_called()
    host.commands.send_chan_msg.assert_not_called()
    assert await MessageRepository.get_all() == []


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (_event(EventType.ERROR, {"reason": "no_event_received"}), UNSUPPORTED),
        (_event(EventType.ERROR, {"error_code": 1}), UNSUPPORTED),
        (OSError("link lost"), UNSUPPORTED),
        (_event(EventType.ERROR, {"error_code": 2}), TABLE_FULL),
        (_event(EventType.ERROR, {"error_code": 3}), TABLE_FULL),
    ],
)
async def test_once_the_radio_has_the_message_only_its_refusal_is_certain(test_db, answer, error):
    host = _make_host_radio()
    host.commands.send_msg = AsyncMock(side_effect=[answer])
    host.commands.send_chan_msg = AsyncMock(side_effect=[answer])
    host.commands.get_time = AsyncMock(return_value=_event(EventType.CURRENT_TIME))
    async with _client(test_db, host) as mc:
        assert await _error_of(mc.commands.send_msg(ALICE, "hi")) == error
        # Nothing proves a refusal on a channel: always the code that leaves a doubt.
        assert await _error_of(mc.commands.send_chan_msg(0, "hi")) == UNSUPPORTED


async def test_a_retry_is_the_same_message(test_db):
    host = _make_host_radio()
    first, second, third = b"\x01" * 4, b"\x02" * 4, b"\x03" * 4
    host.commands.send_msg = AsyncMock(side_effect=[_sent(first), _sent(second), _sent(third)])
    acks: asyncio.Queue[str] = asyncio.Queue()

    async def next_ack() -> str:
        return await asyncio.wait_for(acks.get(), timeout=3)

    async with _client(test_db, host) as mc:
        mc.subscribe(EventType.ACK, lambda event: acks.put_nowait(event.payload["code"]))
        for attempt, ack in enumerate((first, second)):
            sent = await mc.commands.send_msg(ALICE, "hi", CLIENT_TIME, attempt)
            assert sent.payload["expected_ack"] == ack

        calls = [call.kwargs for call in host.commands.send_msg.await_args_list]
        assert [(call["timestamp"], call["attempt"]) for call in calls] == [
            (CLIENT_TIME, 0),
            (CLIENT_TIME, 1),
        ]

        # Each acknowledgement reaches the client, as from a radio, and counts once here.
        for ack in (first, second):
            await apply_dm_ack_code(ack.hex(), broadcast_fn=MagicMock())
            assert await next_ack() == ack.hex()
        await mc.commands.send_msg(ALICE, "hi", CLIENT_TIME, 2)
        assert await next_ack() == third.hex()

    [row] = await _stored("PRIV")
    assert (row.text, row.sender_timestamp, row.outgoing, row.acked) == ("hi", CLIENT_TIME, True, 1)


async def test_a_retry_after_a_lost_answer_is_stored_once(test_db):
    host = _make_host_radio()
    silence = _event(EventType.ERROR, {"reason": "no_event_received"})
    host.commands.send_msg = AsyncMock(side_effect=[silence, _sent(b"\x02" * 4)])
    async with _client(test_db, host) as mc:
        assert await _error_of(mc.commands.send_msg(ALICE, "hi", CLIENT_TIME, 0)) == UNSUPPORTED
        assert (await mc.commands.send_msg(ALICE, "hi", CLIENT_TIME, 1)).type == EventType.MSG_SENT
    [row] = await _stored("PRIV")
    assert row.sender_timestamp == CLIENT_TIME


async def test_a_channel_message_sent_again_keeps_its_row(test_db):
    host = _make_host_radio()
    silence = _event(EventType.ERROR, {"reason": "no_event_received"})
    accepted = _event(EventType.OK)
    host.commands.send_chan_msg = AsyncMock(side_effect=[accepted, accepted, silence, accepted])
    async with _client(test_db, host) as mc:
        for expected in (EventType.OK, EventType.OK, EventType.ERROR):
            assert (await mc.commands.send_chan_msg(0, "hi", CLIENT_TIME)).type == expected
        [row] = await _stored("CHAN")
        assert (row.text, row.sender_timestamp) == ("HostRadio: hi", CLIENT_TIME)
        assert (await mc.commands.send_chan_msg(0, "hi", CLIENT_TIME + 1)).type == EventType.OK
    times = [call.kwargs["timestamp"] for call in host.commands.send_chan_msg.await_args_list]
    assert times == [t.to_bytes(4, "little") for t in [CLIENT_TIME] * 3 + [CLIENT_TIME + 1]]
    assert len(await _stored("CHAN")) == 2


async def test_a_client_without_a_clock_gets_the_time_of_this_node(test_db):
    host = _make_host_radio()
    async with _client(test_db, host) as mc:
        for _ in range(2):
            assert (await mc.commands.send_msg(ALICE, "hi", 0)).type == EventType.MSG_SENT
    times = {row.sender_timestamp for row in await _stored("PRIV")}
    assert len(times) == 2 and min(times) > CLIENT_TIME
