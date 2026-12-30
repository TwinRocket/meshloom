"""What a radio proxy client is told of its sends, and what its retries become.

The client is the pinned ``meshcore`` library over TCP; only the host radio is a mock.
"""

import asyncio
import time
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from meshcore import EventType

from app.channel_constants import PUBLIC_CHANNEL_KEY, PUBLIC_CHANNEL_NAME
from app.event_handlers import on_path_update
from app.models import ContactUpsert
from app.radio import radio_manager
from app.radio_proxy import manager as radio_proxy
from app.radio_sync import sync_contacts_from_radio
from app.repository import ChannelRepository, ContactRepository, MessageRepository
from app.routers.messages import resend_channel_message
from app.services import dm_ack_tracker, message_send
from app.services.contact_routes import routes_off_radio
from app.services.dm_ack_apply import apply_dm_ack_code
from app.services.messages import create_message_from_decrypted
from tests.test_radio_proxy import _connect_client, _make_host_radio, _started_proxy

ALICE = "ab" * 32
CLIENT_TIME = 1_700_000_000
UNSUPPORTED, NOT_FOUND, TABLE_FULL, ILLEGAL_ARG = 1, 2, 3, 6


def _event(event_type, payload=None):
    return MagicMock(type=event_type, payload=payload or {})


def _sent(ack: bytes):
    return _event(EventType.MSG_SENT, {"expected_ack": ack, "suggested_timeout": 2500})


@pytest.fixture(autouse=True)
def _fresh_state():
    dm_ack_tracker.clear_all()
    routes_off_radio.clear()
    yield
    dm_ack_tracker.clear_all()
    routes_off_radio.clear()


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


async def test_an_echo_stored_as_received_becomes_the_sent_message(test_db):
    host = _make_host_radio()
    silence = _event(EventType.ERROR, {"reason": "no_event_received"})
    host.commands.send_chan_msg = AsyncMock(side_effect=[silence, _event(EventType.OK)])
    broadcast = MagicMock()

    async def hear_echo(path: str) -> None:
        await create_message_from_decrypted(
            packet_id=1,
            channel_key=PUBLIC_CHANNEL_KEY,
            sender="HostRadio",
            message_text="hi",
            timestamp=CLIENT_TIME,
            path=path,
            broadcast_fn=MagicMock(),
        )

    async with _client(test_db, host) as mc:
        with patch("app.websocket.broadcast_event", broadcast):
            assert await _error_of(mc.commands.send_chan_msg(0, "hi", CLIENT_TIME)) == UNSUPPORTED
            await hear_echo("aa")
            await hear_echo("bb")
            [received] = await _stored("CHAN")
            assert (received.outgoing, received.acked) == (False, 0)
            assert (await mc.commands.send_chan_msg(0, "hi", CLIENT_TIME)).type == EventType.OK
    [row] = await _stored("CHAN")
    assert (row.id, row.outgoing, row.acked) == (received.id, True, 2)
    assert row.sender_key == "aa" * 32
    # Open tabs correct the row; bots and notifications already had it.
    [shown] = [call for call in broadcast.call_args_list if call.args[0] == "message"]
    assert (shown.args[1]["id"], shown.args[1]["outgoing"]) == (row.id, True)
    assert shown.kwargs == {"realtime": False}
    await hear_echo("cc")
    assert (await _stored("CHAN"))[0].acked == 3


async def test_the_resend_window_is_on_the_clock_of_this_node(test_db, monkeypatch):
    monkeypatch.setattr(message_send, "ECHO_WATCHDOG_DELAY_SECONDS", 0)
    host = _make_host_radio()
    async with _client(test_db, host) as mc:
        assert (await mc.commands.send_chan_msg(0, "hi", CLIENT_TIME)).type == EventType.OK
        [row] = await _stored("CHAN")
        await message_send._channel_echo_watchdog(row.id, radio_manager, MagicMock(), MagicMock())
        await resend_channel_message(row.id, new_timestamp=False)
        # A client ahead of this node gets no longer window either.
        old = await MessageRepository.create(
            msg_type="CHAN",
            text="HostRadio: old",
            conversation_key=PUBLIC_CHANNEL_KEY,
            sender_timestamp=int(time.time()) + 3600,
            received_at=int(time.time()) - 60,
            outgoing=True,
        )
        assert old is not None
        with pytest.raises(HTTPException) as refused:
            await resend_channel_message(old, new_timestamp=False)
        assert refused.value.detail["code"] == "resend_window_expired"
    times = [call.kwargs["timestamp"] for call in host.commands.send_chan_msg.await_args_list]
    assert times == [CLIENT_TIME.to_bytes(4, "little")] * 3


async def test_acks_of_two_attempts_that_cross_count_once(test_db):
    host = _make_host_radio()
    first, second = b"\x01" * 4, b"\x02" * 4
    host.commands.send_msg = AsyncMock(side_effect=[_sent(first), _sent(second)])
    broadcast = MagicMock()
    update_last_contacted = ContactRepository.update_last_contacted

    async with _client(test_db, host) as mc:
        await mc.commands.send_msg(ALICE, "hi", CLIENT_TIME, 0)

        async def late_ack(*args, **kwargs):
            await apply_dm_ack_code(first.hex(), broadcast_fn=broadcast)
            await update_last_contacted(*args, **kwargs)

        with patch.object(ContactRepository, "update_last_contacted", late_ack):
            await mc.commands.send_msg(ALICE, "hi", CLIENT_TIME, 1)
        await apply_dm_ack_code(second.hex(), broadcast_fn=broadcast)
    [row] = await _stored("PRIV")
    assert row.acked == 1
    broadcast.assert_called_once_with("message_acked", {"message_id": row.id, "ack_count": 1})


class _RouteTable:
    """A host radio reduced to the firmware's contact table: each send uses the route it holds."""

    def __init__(self):
        self.held: tuple[str, int] = ("", -1)
        self.used: list[int] = []
        self.written: list[int] = []
        self.host = _make_host_radio()
        self.host.commands.add_contact = self._add_contact
        self.host.commands.reset_path = self._reset_path
        self.host.commands.send_msg = self._send_msg
        self.host.commands.get_contact_by_key = AsyncMock(side_effect=self._get_contact)
        self.host.commands.get_contacts = self._get_contacts

    def _contact(self):
        path, path_len = self.held
        mode = -1 if path_len < 0 else 0
        return {
            "public_key": ALICE,
            "type": 1,
            "adv_name": "Alice",
            "out_path": path,
            "out_path_len": path_len,
            "out_path_hash_mode": mode,
        }

    async def _add_contact(self, contact):
        self.held = (contact["out_path"], contact["out_path_len"])
        self.written.append(contact["out_path_len"])
        return _event(EventType.OK)

    async def _reset_path(self, _key):
        self.held = ("", -1)
        return _event(EventType.OK)

    async def _send_msg(self, **_kwargs):
        self.used.append(self.held[1])
        answer = _sent(len(self.used).to_bytes(4, "little"))
        answer.payload["type"] = int(self.held[1] < 0)
        return answer

    async def _get_contact(self, _key):
        return _event(EventType.NEXT_CONTACT, self._contact())

    async def _get_contacts(self, **_kwargs):
        return _event(EventType.CONTACTS, {ALICE: self._contact()})

    async def learn(self, path: str) -> None:
        """An answer of the contact brings a route; the push does not say which."""
        self.held = (path, len(path) // 2)
        tasks = []
        with patch(
            "app.event_handlers.spawn", lambda coro, **_: tasks.append(asyncio.create_task(coro))
        ):
            await on_path_update(_event(EventType.PATH_UPDATE, {"public_key": ALICE}))
        await asyncio.gather(*tasks)


async def _stored_route() -> tuple[str | None, int]:
    contact = await ContactRepository.get_by_key(ALICE)
    assert contact is not None
    return contact.direct_path, contact.direct_path_len


async def test_a_reset_path_floods_for_that_client_until_a_route_is_learned(test_db):
    radio = _RouteTable()

    async def send(client) -> int:
        sent = await client.commands.send_msg(ALICE, f"m{len(radio.used)}", CLIENT_TIME)
        assert radio.held == await _stored_route(), "the route is back on the radio after a send"
        return sent.payload["type"]

    async def shown_route(client) -> int:
        contacts = (await client.commands.get_contacts()).payload
        return contacts[ALICE]["out_path_len"]

    async with _client(test_db, radio.host) as mc:
        await ContactRepository.update_direct_path(ALICE, "aabb", 2, 0)
        other = await _connect_client(radio_proxy.radio_proxy_manager.listen_port)
        try:
            assert await _error_of(mc.commands.reset_path("cd" * 32)) == NOT_FOUND
            assert await send(mc) == 0
            assert (await mc.commands.reset_path(ALICE)).type == EventType.OK
            assert [await send(mc), await send(other)] == [1, 0]
            assert [await shown_route(mc), await shown_route(other)] == [-1, 2]

            # This radio gives no private key: only itself can say which route it learnt.
            await radio.learn("cc")
            assert await _stored_route() == ("cc", 1)
            assert [await send(mc), await send(other)] == [0, 0]

            # A client that gives the contact a route ends its own reset, as on a radio.
            await mc.commands.reset_path(ALICE)
            contact = (await ContactRepository.get_by_key(ALICE)).to_radio_dict()
            await mc.commands.add_contact(contact)
            assert await send(mc) == 0
        finally:
            await other.disconnect()
    assert radio.used == [2, -1, 2, 1, 1, 1]


async def test_a_contact_written_without_a_route_is_flooded(test_db):
    radio = _RouteTable()
    async with _client(test_db, radio.host) as mc:
        await ContactRepository.update_direct_path(ALICE, "aabb", 2, 0)
        contact = (await ContactRepository.get_by_key(ALICE)).to_radio_dict()
        no_route = {**contact, "out_path": "", "out_path_len": -1, "out_path_hash_mode": -1}
        for written, flooded in ((contact, 0), (no_route, 1), (contact, 0)):
            assert (await mc.commands.add_contact(written)).type == EventType.OK
            sent = await mc.commands.send_msg(ALICE, f"m{len(radio.used)}", CLIENT_TIME)
            assert sent.payload["type"] == flooded
    assert await _stored_route() == ("aabb", 2)


async def test_clients_are_told_of_a_learnt_route_once_it_can_be_read(test_db):
    radio = _RouteTable()
    told: asyncio.Queue[int] = asyncio.Queue()

    async with _client(test_db, radio.host) as mc:

        async def read_again(event):
            contact = await mc.commands.get_contact_by_key(
                bytes.fromhex(event.payload["public_key"])
            )
            told.put_nowait(contact.payload["out_path_len"])

        mc.subscribe(EventType.PATH_UPDATE, read_again)
        await radio.learn("aabb")
        assert await asyncio.wait_for(told.get(), timeout=3) == 2
        # The same route again is no news, unless this client had reset it.
        await radio.learn("aabb")
        await mc.commands.reset_path(ALICE)
        await radio.learn("aabb")
        assert await asyncio.wait_for(told.get(), timeout=3) == 2
        await mc.commands.remove_contact(ALICE)
        await radio.learn("cc")
        await mc.commands.get_time()
    assert told.empty()


async def test_the_radio_is_not_read_when_its_key_reads_the_path_packet(test_db):
    radio = _RouteTable()
    async with _client(test_db, radio.host):
        with patch("app.event_handlers.has_private_key", return_value=True):
            await radio.learn("aabb")
        assert await _stored_route() == (None, -1)
        with patch.object(radio_manager, "_meshcore", None):
            await radio.learn("aabb")
    radio.host.commands.get_contact_by_key.assert_not_awaited()


async def test_the_route_comes_back_even_when_the_flooded_send_fails(test_db):
    host = _make_host_radio()
    host.commands.reset_path = AsyncMock(return_value=_event(EventType.OK))
    host.commands.send_msg = AsyncMock(side_effect=OSError("link lost"))
    async with _client(test_db, host) as mc:
        await ContactRepository.update_direct_path(ALICE, "aabb", 2, 0)
        await mc.commands.reset_path(ALICE)
        assert await _error_of(mc.commands.send_msg(ALICE, "hi")) == UNSUPPORTED
    host.commands.reset_path.assert_awaited_once_with(ALICE)
    written = [call.args[0]["out_path_len"] for call in host.commands.add_contact.await_args_list]
    assert written == [2, 2]
    assert not routes_off_radio


@pytest.mark.parametrize(
    ("learnt_meanwhile", "expected", "written"), [(None, ("aabb", 2), [2]), ("cc", ("cc", 1), [])]
)
async def test_a_route_left_off_the_radio_by_a_lost_link_comes_back_with_it(
    test_db, learnt_meanwhile, expected, written
):
    radio = _RouteTable()
    add_contact = radio.host.commands.add_contact

    async def lose_the_link(**_kwargs):
        radio.host.commands.add_contact = AsyncMock(side_effect=OSError("link lost"))
        raise OSError("link lost")

    radio.host.commands.send_msg = lose_the_link
    async with _client(test_db, radio.host) as mc:
        await ContactRepository.update_direct_path(ALICE, "aabb", 2, 0)
        await mc.commands.reset_path(ALICE)
        assert await _error_of(mc.commands.send_msg(ALICE, "hi")) == UNSUPPORTED
        assert radio.held == ("", -1)

        # Still no link: the stored route survives the copy of the radio's contacts.
        await sync_contacts_from_radio(radio.host)
        assert await _stored_route() == ("aabb", 2)

        radio.host.commands.add_contact = add_contact
        radio.written.clear()
        if learnt_meanwhile:
            radio.held = (learnt_meanwhile, 1)
        for _ in range(2):
            await sync_contacts_from_radio(radio.host)
            assert radio.held == await _stored_route() == expected
    assert radio.written == written
