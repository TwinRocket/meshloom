"""``Idempotency-Key`` on the two send routes: one transmission per key, while the first send
runs, after a restart and after a failure (``app/services/send_once.py``)."""

import asyncio
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

import aiosqlite
import pytest
from meshcore import EventType

import app.services.message_send as message_send_service
from app.background_tasks import drain_background_tasks
from app.models import SendChannelMessageRequest
from app.radio import radio_manager
from app.repository import ChannelRepository, MessageRepository
from app.repository.send_keys import SendKeyRepository
from app.routers.messages import resend_channel_message
from app.services import send_once
from tests.auth_helpers import create_user, login, make_client
from tests.fixtures.meshcore_loopback import make_loopback
from tests.test_send_messages import (  # noqa: F401 (autouse fixtures)
    _disable_background_dm_retries,
    _insert_contact,
    _make_mc,
    _make_radio_result,
    _reset_radio_state,
)

pytestmark = [pytest.mark.real_auth, pytest.mark.usefixtures("test_db", "fast_argon2")]

CONTACT = "ab" * 32
CHANNEL = "CD" * 16
KEY = "3f0b7c1e-6a52-4b0e-9d51-0c7a2f1e8b44"
CONTRACT = Path(__file__).resolve().parents[1] / "docs" / "dev" / "device-pairing.md"


@pytest.fixture(autouse=True)
def _nothing_running():
    send_once._running.clear()
    yield
    send_once._running.clear()


@contextmanager
def _radio(mc=None):
    mc = mc or _make_mc()
    with (
        patch("app.routers.messages.radio_manager.require_connected", return_value=mc),
        patch.object(radio_manager, "_meshcore", mc),
        patch("app.routers.messages.broadcast_event"),
        patch("app.routers.messages.broadcast_error"),
    ):
        yield mc


async def _signed_in(username="owner", **extra):
    await create_user(username, **extra)
    client = make_client()
    await login(client, username)
    return client


async def _dm(client, text="hello", key: str | None = KEY, destination=CONTACT):
    return await client.post(
        "/api/messages/direct",
        json={"destination": destination, "text": text},
        headers={"Idempotency-Key": key} if key is not None else {},
    )


def _code(response) -> str:
    return response.json()["detail"]["code"]


async def _held(db) -> int:
    async with db.readonly() as conn:
        async with conn.execute("SELECT COUNT(*) FROM send_keys") as cursor:
            return (await cursor.fetchone())[0]


async def test_a_repeat_gets_the_first_message_without_a_second_transmission(test_db):
    await _insert_contact(CONTACT)
    client = await _signed_in()
    with _radio() as mc:
        first = await _dm(client)
        # As after a restart: nothing in memory, only the row.
        assert not send_once._running
        again = await _dm(client)
    assert first.status_code == again.status_code == 200
    assert "idempotency-replayed" not in first.headers
    assert again.headers["idempotency-replayed"] == "true"
    assert again.json() == first.json()
    assert mc.commands.send_msg.await_count == 1


async def test_a_channel_repeat_gets_the_same_answer(test_db):
    await ChannelRepository.upsert(key=CHANNEL, name="#test", is_hashtag=True, on_radio=False)
    client = await _signed_in()
    body = {"channel_key": CHANNEL, "text": "hello"}
    with _radio() as mc:
        first, again = [
            await client.post("/api/messages/channel", json=body, headers={"Idempotency-Key": KEY})
            for _ in range(2)
        ]
    assert first.status_code == 200, first.text
    assert again.json() == first.json() and first.json()["channel_name"] == "#test"
    assert mc.commands.send_chan_msg.await_count == 1


async def test_a_repeat_waits_for_the_first_send_still_running(test_db):
    await _insert_contact(CONTACT)
    client = await _signed_in()
    on_air, answer = asyncio.Event(), asyncio.Event()

    async def slow(**_kwargs):
        on_air.set()
        await answer.wait()
        return _make_radio_result()

    mc = _make_mc()
    mc.commands.send_msg = AsyncMock(side_effect=slow)
    with _radio(mc):
        first = asyncio.create_task(_dm(client))
        await on_air.wait()
        again = asyncio.create_task(_dm(client))
        other = await _dm(client, text="something else")
        assert not again.done()
        # The client of the first request hangs up: the send goes on.
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        answer.set()
        result = await again
    assert other.status_code == 409 and _code(other) == "idempotency_key_reused"
    assert result.status_code == 200 and result.headers["idempotency-replayed"] == "true"
    assert mc.commands.send_msg.await_count == 1


async def test_another_request_with_the_same_key_is_refused(test_db):
    await _insert_contact(CONTACT)
    await ChannelRepository.upsert(key=CHANNEL, name="#test", is_hashtag=True, on_radio=False)
    client = await _signed_in()
    with _radio() as mc:
        assert (await _dm(client)).status_code == 200
        text = await _dm(client, text="other")
        route = await client.post(
            "/api/messages/channel",
            json={"channel_key": CHANNEL, "text": "hello"},
            headers={"Idempotency-Key": KEY},
        )
    for refused in (text, route):
        assert refused.status_code == 409 and _code(refused) == "idempotency_key_reused"
    assert mc.commands.send_msg.await_count == 1
    assert mc.commands.send_chan_msg.await_count == 0


async def test_without_a_key_or_with_another_one_each_request_sends(test_db):
    await _insert_contact(CONTACT)
    client = await _signed_in()
    with _radio() as mc:
        for key in (None, None, KEY, KEY.upper()):
            assert (await _dm(client, key=key)).status_code == 200
    assert mc.commands.send_msg.await_count == 4
    assert await _held(test_db) == 2


async def test_the_key_belongs_to_the_account(test_db):
    await _insert_contact(CONTACT)
    owner = await _signed_in()
    member = await _signed_in("nadia", role="member")
    with _radio() as mc:
        assert (await _dm(owner)).status_code == 200
        second = await _dm(member)
    assert second.status_code == 200 and "idempotency-replayed" not in second.headers
    assert mc.commands.send_msg.await_count == 2


async def test_an_error_before_the_transmission_frees_the_key(test_db):
    client = await _signed_in()
    with _radio() as mc:
        assert (await _dm(client)).status_code == 404  # no such contact yet
        assert await _held(test_db) == 0
        await _insert_contact(CONTACT)
        assert (await _dm(client)).status_code == 200
    assert mc.commands.send_msg.await_count == 1


@pytest.mark.parametrize("route", ["direct", "channel"])
@pytest.mark.parametrize("payload", [None, "no_event_received", "timeout", "busy"])
async def test_an_error_after_it_is_given_again(test_db, route, payload):
    """A radio that did not answer (nothing, or the library's own ERROR) has its code."""
    await _insert_contact(CONTACT)
    await ChannelRepository.upsert(key=CHANNEL, name="#test", is_hashtag=True, on_radio=False)
    client = await _signed_in()
    mc = _make_mc()
    answer = None if payload is None else _make_radio_result({"reason": payload})
    if answer is not None:
        answer.type = EventType.ERROR
    command = "send_msg" if route == "direct" else "send_chan_msg"
    setattr(mc.commands, command, AsyncMock(return_value=answer))
    target = {"destination": CONTACT} if route == "direct" else {"channel_key": CHANNEL}
    with _radio(mc):
        first, again = [
            await client.post(
                f"/api/messages/{route}",
                json={**target, "text": "hello"},
                headers={"Idempotency-Key": KEY},
            )
            for _ in range(2)
        ]
    assert first.status_code == again.status_code == 422
    detail = first.json()["detail"]
    if payload == "busy":
        assert detail == "Failed to send message: {'reason': 'busy'}"
    else:
        assert detail["code"] == "radio_no_response_after_send"
    assert again.json() == first.json()
    assert again.headers["idempotency-replayed"] == "true"
    assert getattr(mc.commands, command).await_count == 1


def _firmware(answers: list[bytes], *, confirm: bool):
    """A radio that gives the first of ``answers`` to the send command and the others just before
    its answer to the next one (``confirm``)."""

    def respond(command: bytes):
        if command[:1] == b"\x02":  # CMD_SEND_TXT_MSG
            return answers[:1]
        if command[:1] == b"\x05":  # CMD_GET_DEVICE_TIME
            time_answer = b"\x09" + (1_830_000_000).to_bytes(4, "little")
            return [*answers[1:], time_answer] if confirm else []
        return (b"\x00",)

    return respond


SENT = b"\x06\x00" + b"\x01\x02\x03\x04" + (1000).to_bytes(4, "little")


@pytest.mark.parametrize(
    ("answers", "confirm", "refused"),
    [
        pytest.param([b"\x01\x03"], True, True, id="no-packet"),
        pytest.param([b"\x01\x02"], True, True, id="unknown-contact"),
        # A Meshloom radio proxy answers code 1 whatever happened to the message.
        pytest.param([b"\x01\x01"], True, False, id="proxy"),
        pytest.param([b"\x01"], True, False, id="no-code"),
        # The late refusal of an earlier command, then the real answer: it was sent.
        pytest.param([b"\x01\x03", SENT], True, False, id="late-error"),
        pytest.param([b"\x01\x03"], False, False, id="then-silent"),
        pytest.param([], True, False, id="silent"),
    ],
)
async def test_only_a_proven_refusal_of_a_direct_message_says_not_sent(
    test_db, answers, confirm, refused
):
    await _insert_contact(CONTACT)
    client = await _signed_in()
    loop = await make_loopback(responder=_firmware(answers, confirm=confirm))
    loop.mc.commands.default_timeout = 0.2
    try:
        with _radio(loop.mc):
            first, again = [await _dm(client) for _ in range(2)]
    finally:
        await loop.close()
    assert first.status_code == again.status_code == 422
    detail = first.json()["detail"]
    assert (isinstance(detail, dict) and detail["code"] == "radio_refused_message") is refused
    # The refusal is the result of this key: given again, without a second command.
    assert again.json() == first.json() and again.headers["idempotency-replayed"] == "true"
    assert len([p for p in loop.transport.sent_payloads if p[:1] == b"\x02"]) == 1
    assert await MessageRepository.get_all(msg_type="PRIV", conversation_key=CONTACT) == []


@pytest.mark.parametrize("on_air", [False, True])
async def test_a_stop_during_a_resend_as_new_leaves_a_row_only_if_it_may_be_on_air(test_db, on_air):
    await ChannelRepository.upsert(key=CHANNEL, name="#test", is_hashtag=True, on_radio=False)
    client = await _signed_in()
    waiting = asyncio.Event()

    async def forever(*_args, **_kwargs):
        waiting.set()
        await asyncio.Event().wait()

    with _radio():
        sent = await client.post(
            "/api/messages/channel", json={"channel_key": CHANNEL, "text": "hello"}
        )
    mc = _make_mc()
    if on_air:
        mc.commands.send_chan_msg = AsyncMock(side_effect=forever)
    else:
        mc.commands.send = AsyncMock(side_effect=forever)
        radio_manager.reset_channel_send_cache()
    with _radio(mc):
        resend = asyncio.create_task(
            resend_channel_message(sent.json()["id"], new_timestamp=True, client_age_seconds=None)
        )
        await waiting.wait()
        resend.cancel()
        await asyncio.gather(resend, return_exceptions=True)
    rows = await MessageRepository.get_all(msg_type="CHAN", conversation_key=CHANNEL)
    assert len(rows) == (2 if on_air else 1)


async def test_a_send_cut_short_is_never_sent_again(test_db):
    await _insert_contact(CONTACT)
    client = await _signed_in()
    on_air = asyncio.Event()

    async def forever(**_kwargs):
        on_air.set()
        await asyncio.Event().wait()

    mc = _make_mc()
    mc.commands.send_msg = AsyncMock(side_effect=forever)
    with _radio(mc):
        first = asyncio.create_task(_dm(client))
        await on_air.wait()
        await drain_background_tasks()  # Meshloom stops
        await asyncio.gather(first, return_exceptions=True)
        again = await _dm(client)
    assert again.status_code == 409 and _code(again) == "send_outcome_unknown"
    assert mc.commands.send_msg.await_count == 1


async def test_a_stop_before_the_transmission_frees_the_key(test_db):
    await _insert_contact(CONTACT)
    client = await _signed_in()
    waiting = asyncio.Event()

    async def forever(*_args):
        waiting.set()
        await asyncio.Event().wait()

    mc = _make_mc()
    mc.commands.add_contact = AsyncMock(side_effect=forever)
    with _radio(mc):
        first = asyncio.create_task(_dm(client))
        await waiting.wait()
        await drain_background_tasks()
        await asyncio.gather(first, return_exceptions=True)
    assert await _held(test_db) == 0


@pytest.mark.parametrize("where", ["slot", "commit", "store", "air"])
async def test_a_stop_during_a_channel_send_leaves_a_row_only_if_it_may_be_on_air(
    test_db, monkeypatch, where
):
    await ChannelRepository.upsert(key=CHANNEL, name="#test", is_hashtag=True, on_radio=False)
    client = await _signed_in()
    waiting = asyncio.Event()

    async def forever(*_args, **_kwargs):
        waiting.set()
        await asyncio.Event().wait()

    async def send():
        return await client.post(
            "/api/messages/channel",
            json={"channel_key": CHANNEL, "text": "hello"},
            headers={"Idempotency-Key": KEY},
        )

    mc = _make_mc()
    with _radio(mc), monkeypatch.context() as patched:
        if where == "slot":
            mc.commands.send = AsyncMock(side_effect=forever)
        elif where == "commit":
            commit = aiosqlite.Connection.commit

            async def slow_commit(conn):
                async with conn.execute("SELECT COUNT(*) FROM messages") as cursor:
                    stored = (await cursor.fetchone())[0]
                # The commit runs in SQLite's thread: a stop of its caller does not undo it.
                committing = asyncio.ensure_future(commit(conn))
                if stored:
                    waiting.set()
                    await asyncio.sleep(0)
                await asyncio.shield(committing)

            patched.setattr(aiosqlite.Connection, "commit", slow_commit)
        elif where == "store":
            patched.setattr(MessageRepository, "get_by_id", forever)
        else:
            mc.commands.send_chan_msg = AsyncMock(side_effect=forever)
        first = asyncio.create_task(send())
        await waiting.wait()
        await drain_background_tasks()  # Meshloom stops
        await asyncio.gather(first, return_exceptions=True)
    rows = await MessageRepository.get_all(msg_type="CHAN", conversation_key=CHANNEL)
    assert len(rows) == (1 if where == "air" else 0)
    with _radio() as mc:
        again = await send()
    if where == "air":
        assert again.status_code == 409 and _code(again) == "send_outcome_unknown"
    else:
        assert again.status_code == 200 and "idempotency-replayed" not in again.headers
        assert mc.commands.send_chan_msg.await_count == 1
    assert len(await MessageRepository.get_all(msg_type="CHAN", conversation_key=CHANNEL)) == 1


async def test_a_repeat_waiting_for_an_attempt_that_freed_the_key_is_no_replay(test_db):
    await ChannelRepository.upsert(key=CHANNEL, name="#test", is_hashtag=True, on_radio=False)
    client = await _signed_in()
    waiting, answer = asyncio.Event(), asyncio.Event()

    async def refused(*_args, **_kwargs):
        waiting.set()
        await answer.wait()
        result = _make_radio_result({"reason": "refused"})
        result.type = EventType.ERROR
        return result

    async def send():
        return await client.post(
            "/api/messages/channel",
            json={"channel_key": CHANNEL, "text": "hello"},
            headers={"Idempotency-Key": KEY},
        )

    mc = _make_mc()
    mc.commands.send = AsyncMock(side_effect=refused)
    with _radio(mc):
        first = asyncio.create_task(send())
        await waiting.wait()
        joined = asyncio.Event()
        shield = asyncio.shield

        def noted(task):
            joined.set()
            return shield(task)

        with patch.object(send_once.asyncio, "shield", noted):
            again = asyncio.create_task(send())
            await joined.wait()
        answer.set()
        for response in await asyncio.gather(first, again):
            assert response.status_code == 422
            assert "idempotency-replayed" not in response.headers
    assert mc.commands.send_chan_msg.await_count == 0
    assert await _held(test_db) == 0


def test_a_later_optional_field_does_not_change_the_digest():
    class Later(SendChannelMessageRequest):
        added: bool = False

    body = {"channel_key": CHANNEL, "text": "hello"}
    digest = send_once._digest("channel", KEY, SendChannelMessageRequest(**body))
    assert send_once._digest("channel", KEY, Later(**body)) == digest
    assert send_once._digest("channel", KEY, Later(**body, added=True)) != digest
    scoped = SendChannelMessageRequest(**body, flood_scope_override="")
    assert send_once._digest("channel", KEY, scoped) != digest


async def test_a_deleted_message_is_not_sent_again(test_db):
    await _insert_contact(CONTACT)
    client = await _signed_in()
    with _radio() as mc:
        sent = (await _dm(client)).json()
        await MessageRepository.delete_by_id(sent["id"])
        again = await _dm(client)
    assert again.status_code == 410 and _code(again) == "idempotency_message_deleted"
    assert mc.commands.send_msg.await_count == 1


async def test_the_window_and_the_limit(test_db, monkeypatch):
    user = await create_user()
    now = int(time.time())
    limits = {"window": send_once.WINDOW_S, "max_keys": 2}
    assert await SendKeyRepository.claim(user.id, "a", "h", now=now, **limits) is None
    assert await SendKeyRepository.claim(user.id, "a", "h", now=now + 10, **limits) is not None

    monkeypatch.setattr(send_once, "MAX_KEYS", 1)
    await _insert_contact(CONTACT)
    client = make_client()
    await login(client)
    with _radio() as mc:
        full = await _dm(client)
        assert full.status_code == 429 and _code(full) == "idempotency_limit"
        assert 0 < int(full.headers["retry-after"]) <= send_once.WINDOW_S
        assert mc.commands.send_msg.await_count == 0

    later = now + send_once.WINDOW_S
    assert await SendKeyRepository.purge(now=later - 1, window=send_once.WINDOW_S) == 0
    assert await SendKeyRepository.claim(user.id, "a", "h", now=later, **limits) is None
    # Dated by a clock that was a year ahead: not kept until then.
    assert await SendKeyRepository.purge(now=later - 365 * 86400, window=send_once.WINDOW_S) == 1


@pytest.mark.parametrize("key", ["", "short", "a" * 65, "with space in the key", "é" * 20])
async def test_a_malformed_key_sends_nothing(test_db, key):
    await _insert_contact(CONTACT)
    client = await _signed_in()
    with _radio() as mc:
        response = await client.post(
            "/api/messages/direct",
            json={"destination": CONTACT, "text": "hello"},
            headers={"Idempotency-Key": key.encode()},
        )
    assert response.status_code == 422
    assert mc.commands.send_msg.await_count == 0


def test_the_contract_states_the_codes_and_the_limits():
    text = CONTRACT.read_text(encoding="utf-8")
    for code in send_once._MESSAGES:
        assert f"`{code}`" in text, code
    assert f"`{message_send_service.RADIO_REFUSED_MESSAGE_DETAIL['code']}`" in text
    for word in ("`Idempotency-Key`", "`Idempotency-Replayed: true`", "24 hours"):
        assert word in text, word
    assert f"{send_once.MAX_KEYS}" in text and message_send_service.DM_SEND_MAX_ATTEMPTS >= 1
