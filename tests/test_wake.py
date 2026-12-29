"""Wakes of paired phones (``app/push/wake.py``, ``app/routers/push_wake.py``,
``docs/dev/wake.md``): the four routes, who is woken and by what, what an answer of the relay
changes, and above all when nothing leaves this instance."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.notifications.transports.base import Delivery
from app.notifications.transports.web_push import WebPushTransport
from app.notifications.user_rules import PushAudience
from app.push import wake
from app.push.send import WakeAnswer
from app.repository.auth import ApiTokenRepository, UserRepository
from app.repository.settings import AppSettingsRepository
from app.repository.wake_subscriptions import WakeSubscriptionRepository, WakeTarget
from app.services import community_attestation as ca
from tests.attestation_fakes import FAKE_ATTESTATION
from tests.auth_helpers import create_user, login, make_client
from tests.test_auth_tokens import bearer
from tests.test_remote_paired_pass import PHONE, _pair, _refusal, _revoke_token
from tests.test_wake_vectors import VAPID, VAPID_PRIVATE

pytestmark = [pytest.mark.real_auth, pytest.mark.usefixtures("fast_argon2")]

BASE = "/api/push/wake"
KEEP = WakeAnswer(503, "wake_paused")
GONE = WakeAnswer(410, "wake_gone")


def _address(letter: str = "A") -> str:
    return "https://wake.meshloom.link/v1/w/" + letter * 43


def _message(kind: str = "CHAN", **extra: Any) -> dict[str, Any]:
    return {"type": kind, "conversation_key": "AB" * 16, "text": "Léa: hello", "id": 1} | extra


class Relay:
    """The relay, at the two functions that reach it."""

    def __init__(self) -> None:
        self.answers: list[WakeAnswer | Exception] = []
        self.woken: list[str] = []
        self.forgotten: list[str] = []
        self.on_wake: Callable[[], Any] | None = None

    async def wake(self, endpoint: str, key: str) -> WakeAnswer:
        assert key == VAPID_PRIVATE
        self.woken.append(endpoint)
        if self.on_wake is not None:
            await self.on_wake()
        answer = self.answers.pop(0) if self.answers else WakeAnswer(201)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def forget(self, endpoint: str) -> WakeAnswer:
        self.forgotten.append(endpoint)
        return WakeAnswer(204)

    @property
    def silent(self) -> bool:
        return not self.woken and not self.forgotten


@pytest.fixture
async def relay(community_on, monkeypatch):
    fake = Relay()
    monkeypatch.setattr(wake, "send_wake", fake.wake)
    monkeypatch.setattr(wake, "delete_wake_address", fake.forget)
    monkeypatch.setattr(wake, "get_vapid_private_key", lambda: VAPID_PRIVATE)
    monkeypatch.setattr(wake, "get_vapid_public_key", lambda: VAPID["key"]["public_key"])
    wake.reset_wake_for_tests()
    await create_user("owner")
    yield fake
    wake.reset_wake_for_tests()
    await asyncio.sleep(0)


async def _until(condition: Callable[[], Any]) -> None:
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.005)


async def _settled() -> None:
    """Every wake task had time to run as far as it can."""
    await asyncio.sleep(0.1)


async def _call(token: str, method: str, path: str = "/subscription", **kwargs: Any):
    async with make_client(client=PHONE) as phone:
        return await phone.request(method, BASE + path, headers=bearer(token), **kwargs)


async def _register(token: str, endpoint: str | None = None, **extra: Any):
    body = {
        "endpoint": endpoint or _address(),
        "expires_at": int(time.time()) + 86400,
        "label": "Pixel",
        "language": "fr",
    } | extra
    return await _call(token, "PUT", json=body)


async def _phone(scopes: list[str] | None = None, endpoint: str | None = None) -> dict[str, Any]:
    """A paired phone that registered."""
    paired = await _pair(scopes)
    assert (await _register(paired["token"], endpoint)).status_code == 200
    return paired


async def _stored() -> dict[str, str]:
    return {t.token_id: t.endpoint for t in await WakeSubscriptionRepository.targets(1)}


class TestCredential:
    async def test_what_a_paired_phone_gets(self, relay):
        paired = await _pair()
        response = await _call(paired["token"], "POST", "/credential")
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert set(body) == {"relay", "credential", "attestation"}
        assert body["relay"] == "https://wake.meshloom.link"
        assert body["attestation"] == FAKE_ATTESTATION
        assert body["credential"].count(".") == 2
        assert relay.silent  # the phone talks to the relay, not this instance

    async def test_refusals(self, relay, monkeypatch):
        token = (await _pair())["token"]

        async def ask() -> tuple[int, str]:
            wake._credentials.clear()
            return _refusal(await _call(token, "POST", "/credential"))

        monkeypatch.setattr(wake, "get_vapid_public_key", lambda: "")
        assert await ask() == (503, "wake_unavailable")
        monkeypatch.setattr(wake, "get_vapid_public_key", lambda: VAPID["key"]["public_key"])

        for error, expected in (
            (ca.AttestationUnavailable("radio_not_heard", 900), (409, "wake_radio_not_heard")),
            (ca.AttestationUnavailable("opted_out", 900), (409, "wake_community_opted_out")),
            (ca.AttestationUnavailable("banned", 900), (409, "wake_community_banned")),
            (ca.AttestationUnavailable("unavailable", 60), (503, "wake_unavailable")),
            (
                ca.AttestationUnavailable("unavailable", 60, rate_limited=True),
                (429, "rate_limited"),
            ),
        ):

            async def refuse(audience: str, error=error) -> str:
                assert audience == "wake"
                raise error

            monkeypatch.setattr(ca, "attestation_for", refuse)
            assert await ask() == expected
            wake._credentials.clear()
            headers = (await _call(token, "POST", "/credential")).headers
            assert headers.get("retry-after") == (None if expected[0] == 409 else "60")

        await AppSettingsRepository.update_community(enabled=False)
        assert await ask() == (409, "wake_community_off")
        await AppSettingsRepository.update(wake_enabled=False)
        assert await ask() == (409, "wake_disabled")

    async def test_a_limit_per_token(self, relay):
        token = (await _pair())["token"]
        for _ in range(wake.CREDENTIALS_PER_MINUTE):
            assert (await _call(token, "POST", "/credential")).status_code == 200
        response = await _call(token, "POST", "/credential")
        assert _refusal(response) == (429, "rate_limited")
        assert 0 < int(response.headers["retry-after"]) <= 60


class TestSubscription:
    async def test_register_read_and_delete(self, relay):
        token = (await _pair())["token"]
        assert (await _call(token, "GET")).json() == {"enabled": True, "subscription": None}
        expires_at = int(time.time()) + 1000
        stored = await _register(token, expires_at=expires_at)
        assert stored.status_code == 200, stored.text
        assert stored.json() == {
            "enabled": True,
            "subscription": {
                "endpoint_sha256": hashlib.sha256(_address().encode()).hexdigest(),
                "expires_at": expires_at,
            },
        }
        assert (await _call(token, "GET")).json() == stored.json()
        for _ in range(2):  # 204 whether or not there was one
            assert (await _call(token, "DELETE")).status_code == 204
        assert (await _call(token, "GET")).json()["subscription"] is None
        await _until(lambda: relay.forgotten == [_address()])

    async def test_a_new_address_replaces_the_old_one(self, relay):
        paired = await _phone()
        await _register(paired["token"])  # the same again: nothing to forget
        await _register(paired["token"], _address("B"))
        assert await _stored() == {paired["token_id"]: _address("B")}
        await _until(lambda: relay.forgotten == [_address("A")])

    async def test_an_address_moves_to_the_token_that_registers_it(self, relay):
        await _phone()
        second = await _phone()
        assert await _stored() == {second["token_id"]: _address()}

    @pytest.mark.parametrize(
        "bad",
        [
            {"endpoint": "https://push.example.test/v1/w/" + "A" * 43},
            {"endpoint": _address() + "A"},
            {"expires_at": 1},
            {"label": "x" * 65},
            {"language": "fr<b>"},
        ],
        ids=lambda bad: next(iter(bad)),
    )
    async def test_a_malformed_body_is_refused(self, relay, bad):
        token = (await _pair())["token"]
        assert (await _register(token, **bad)).status_code == 422
        assert await _stored() == {}

    async def test_only_the_token_of_a_pairing_may_ask(self, relay):
        async with make_client() as admin:
            await login(admin)
            session = await admin.get(f"{BASE}/subscription")
            created = await admin.post(
                "/api/auth/tokens",
                json={"name": "script", "scopes": ["read"]},
            )
        assert _refusal(session) == (403, "auth_forbidden")
        assert created.status_code == 201, created.text
        other = await _call(created.json()["token"], "GET")
        assert _refusal(other) == (403, "auth_forbidden")
        async with make_client(client=PHONE) as anonymous:
            assert (await anonymous.get(f"{BASE}/subscription")).status_code == 401


class TestSwitch:
    async def test_on_by_default_and_off_forgets_every_phone(self, relay):
        assert (await AppSettingsRepository.get()).wake_enabled is True
        token = (await _phone())["token"]
        async with make_client() as admin:
            await login(admin)
            changed = await admin.patch("/api/settings", json={"wake_enabled": False})
        assert changed.status_code == 200 and changed.json()["wake_enabled"] is False
        await _until(lambda: relay.forgotten == [_address()])
        assert (await _call(token, "GET")).json() == {"enabled": False, "subscription": None}
        assert _refusal(await _register(token)) == (409, "wake_disabled")

        await AppSettingsRepository.update(wake_enabled=True)  # the phone registers again itself
        assert (await _call(token, "GET")).json() == {"enabled": True, "subscription": None}


class TestEndOfASubscription:
    async def test_with_its_token(self, relay):
        paired = await _phone()
        await _revoke_token(paired["token_id"])
        assert await WakeSubscriptionRepository.delete_all() == []
        await _until(lambda: relay.forgotten == [_address()])

    async def test_with_its_account(self, relay):
        paired = await _phone()
        await create_user("second")
        token = await ApiTokenRepository.get(paired["token_id"])
        assert token is not None
        async with make_client() as admin:
            await login(admin, "second")
            deleted = await admin.delete(f"/api/auth/users/{token.user_id}")
        assert deleted.status_code in (200, 204), deleted.text
        assert await WakeSubscriptionRepository.delete_all() == []
        await _until(lambda: relay.forgotten == [_address()])

    async def test_the_hourly_purge(self, relay):
        expired, live = await _phone(), await _phone(endpoint=_address("B"))
        await WakeSubscriptionRepository.put(
            expired["token_id"], _address(), 5, label="", language="", now=int(time.time())
        )
        assert await wake.purge_wake_subscriptions() == 1
        assert await _stored() == {live["token_id"]: _address("B")}
        await _settled()
        assert relay.silent  # the relay already dropped an expired address


class TestWhoIsWoken:
    @pytest.mark.parametrize(
        ("scopes", "role", "payload", "expected"),
        [
            (["read"], "admin", _message(), True),
            (["read"], "admin", _message("PRIV"), False),
            (["read", "read_private"], "member", _message("PRIV"), True),
            (["read_private"], "member", _message("PRIV"), False),
            (["read", "read_private"], "viewer", _message("PRIV"), False),
            (["read"], "unknown", _message(), False),
            ([], "admin", _message(), False),
            (["read"], "admin", _message(keyword="fire"), True),
            (["read"], "member", _message(keyword="fire"), False),
            (["read"], "admin", {"event": "notify.test"}, False),
            (["read"], "admin", {"event": "node_seen", "public_key": "AB"}, False),
            (["read"], "admin", {"event": "notifications_grouped", "count": 3, "dms": 3}, False),
            (["read"], "admin", {"event": "notifications_grouped", "channels": 2}, True),
            (
                ["read", "read_private"],
                "member",
                {"event": "notifications_grouped", "dms": 1},
                True,
            ),
            (["read"], "admin", {"event": "quiet_digest", "count": 3, "directs": 3}, False),
            (["read"], "admin", {"event": "quiet_digest", "count": 4, "directs": 3}, True),
            (["read"], "admin", {"event": "quiet_digest", "count": 0, "others": 3}, False),
        ],
    )
    def test_rights_and_kinds(self, scopes, role, payload, expected):
        target = WakeTarget(
            token_id="t", endpoint="e", expires_at=1, user_id=1, role=role, scopes=scopes
        )
        assert wake.wakes(payload, target) is expected

    async def test_a_delivered_message_wakes_the_phones_of_its_audience(self, relay):
        paired = await _phone()
        token = await ApiTokenRepository.get(paired["token_id"])
        assert token is not None
        nobody = PushAudience(default=None, per_user={token.user_id + 1: _message()})
        await wake.wake_manager.dispatch(_message(), nobody)
        await _settled()
        assert relay.silent

        delivery = Delivery("message.channel", _message())
        assert (await WebPushTransport().send(None, None, delivery, {})).ok  # type: ignore[arg-type]
        await _until(lambda: relay.woken == [_address()])

    async def test_a_disabled_account_is_not_woken(self, relay):
        await create_user("second")
        paired = await _phone()
        token = await ApiTokenRepository.get(paired["token_id"])
        assert token is not None
        await UserRepository.update(token.user_id, disabled=True)
        await wake.wake_manager.dispatch(_message())
        await _settled()
        assert relay.silent


class TestNothingLeaves:
    async def test_without_a_registered_phone(self, relay):
        await _pair()
        await wake.wake_manager.dispatch(_message())
        assert wake.wake_manager._phones == {}
        await wake.note_wake_enabled_changed(False)
        await wake.purge_wake_subscriptions()
        await _settled()
        assert relay.silent

    async def test_while_community_is_off(self, relay):
        paired = await _phone()
        await AppSettingsRepository.update_community(enabled=False)
        await wake.wake_manager.dispatch(_message())
        await _settled()
        assert await _stored() == {paired["token_id"]: _address()}  # kept, unused
        assert (await _call(paired["token"], "DELETE")).status_code == 204
        await _settled()
        assert relay.silent

    async def test_once_revoked(self, relay):
        paired = await _phone()
        await ApiTokenRepository.revoke(paired["token_id"])  # as another process would
        await wake.wake_manager.dispatch(_message())
        wake.wake_manager.note_message(paired["token_id"])  # even already pending
        await _settled()
        assert relay.woken == []


class TestAnswers:
    async def test_messages_during_a_wake_share_the_next_one(self, relay):
        token_id = (await _phone())["token_id"]
        manager = wake.wake_manager

        async def more() -> None:
            for _ in range(3):
                manager.note_message(token_id)

        relay.on_wake = more
        manager.note_message(token_id)
        await _settled()
        assert len(relay.woken) == 1  # the others wait for the gap, in one pending wake
        assert manager._phones[token_id].schedule.oldest is not None

    @pytest.mark.parametrize("answer", [GONE, WakeAnswer(403, "wake_key_mismatch")])
    async def test_the_two_codes_that_delete(self, relay, answer):
        token_id = (await _phone())["token_id"]
        relay.answers = [answer]
        wake.wake_manager.note_message(token_id)
        await _until(lambda: relay.woken and token_id not in wake.wake_manager._phones)
        assert await _stored() == {}
        assert relay.forgotten == []

    @pytest.mark.parametrize(
        "answer",
        [KEEP, WakeAnswer(403), WakeAnswer(410), WakeAnswer(404, "not_found"), OSError("boom")],
        ids=["paused", "bare_403", "bare_410", "not_found", "no_answer"],
    )
    async def test_any_other_answer_keeps_the_phone_and_waits(self, relay, answer, caplog):
        token_id = (await _phone())["token_id"]
        relay.answers = [answer]
        with caplog.at_level(logging.DEBUG, logger="app.push.wake"):
            wake.wake_manager.note_message(token_id)
            schedule = wake.wake_manager._phones[token_id].schedule
            await _until(lambda: schedule.failures == 1)
        assert await _stored() == {token_id: _address()}
        assert schedule.oldest is not None  # still pending
        assert schedule.blocked_until > time.monotonic() + 30
        assert _address() not in caplog.text and "boom" not in caplog.text

    async def test_retry_after_is_honoured(self, relay):
        token_id = (await _phone())["token_id"]
        relay.answers = [WakeAnswer(429, "wake_device_limited", 1234)]
        wake.wake_manager.note_message(token_id)
        schedule = wake.wake_manager._phones[token_id].schedule
        await _until(lambda: schedule.failures == 1)
        assert 1200 < schedule.blocked_until - time.monotonic() <= 1234

    async def test_an_answer_about_an_old_address_never_touches_the_new_one(self, relay):
        paired = await _phone()
        token_id = paired["token_id"]

        async def register_again() -> None:
            relay.on_wake = None
            assert (await _register(paired["token"], _address("B"))).status_code == 200

        relay.on_wake = register_again
        relay.answers = [GONE]
        wake.wake_manager.note_message(token_id)
        await _until(lambda: relay.woken == [_address("A")])
        schedule = wake.wake_manager._phones[token_id].schedule
        await _until(lambda: schedule.oldest is not None)
        assert await _stored() == {token_id: _address("B")}
        assert schedule.failures == 0


class TestOpenSocket:
    """The hooks of ``app/websocket.py``, with the manager told what the sockets do."""

    @pytest.fixture
    def socket_open(self, relay, monkeypatch):
        state = {"open": True}
        monkeypatch.setattr(wake.wake_manager, "_socket_open", lambda _token_id: state["open"])
        return state

    async def test_a_frame_after_the_message_drops_the_wake(self, relay, socket_open):
        token_id = (await _phone())["token_id"]
        wake.wake_manager.note_message(token_id)
        await _settled()
        assert relay.silent
        wake.wake_manager.note_frame(token_id)
        socket_open["open"] = False
        wake.wake_manager.note_socket_closed(token_id)
        await _settled()
        assert relay.silent

    async def test_a_close_without_a_frame_sends_it(self, relay, socket_open):
        token_id = (await _phone())["token_id"]
        wake.wake_manager.note_message(token_id)
        await _settled()
        assert relay.silent
        socket_open["open"] = False
        wake.wake_manager.note_socket_closed(token_id)
        await _until(lambda: relay.woken == [_address()])

    async def test_what_the_websocket_manager_tells(self):
        from app.websocket import WebSocketManager

        def principal(token_id: str | None = None) -> Any:
            return SimpleNamespace(session_id=None, token_id=token_id, token_expires_at=None)

        manager, heard = WebSocketManager(), []
        manager.set_token_listeners(
            lambda token_id: heard.append(("frame", token_id)),
            lambda token_id: heard.append(("closed", token_id)),
        )
        first, second, browser = AsyncMock(), AsyncMock(), AsyncMock()
        await manager.connect(first, principal(token_id="t"))
        await manager.connect(second, principal(token_id="t"))
        await manager.connect(browser, principal())
        assert manager.has_token_socket("t") and not manager.has_token_socket("u")
        await manager.note_activity(browser)
        assert heard == []
        await manager.note_activity(first)
        await manager.disconnect(first)
        assert heard == [("frame", "t")]  # another socket of the token is still open
        assert manager.close_tokens(["t"]) == 1
        assert heard == [("frame", "t"), ("closed", "t")]
        assert not manager.has_token_socket("t")
        await manager.disconnect(browser)
        assert manager._recheck_task is not None
        manager._recheck_task.cancel()


class TestNotificationRules:
    async def test_a_keyword_alert_reaches_an_administrator_with_a_phone_only(self, relay):
        from app.notifications import events as ev
        from app.notifications.dispatcher import Dispatcher

        paired = await _phone()
        token = await ApiTokenRepository.get(paired["token_id"])
        assert token is not None
        payload = _message(keyword="fire", keyword_id="r1")
        event = ev.event_from_payload(payload)
        assert event is not None and event.event == "message.keyword"
        audience = await Dispatcher()._instance_rule_push_audience(event, payload, None)
        assert audience is not None and audience.payload_for(token.user_id) is not None
        node = {"event": "node_seen", "public_key": "ab" * 32, "name": "Relay"}
        node_event = ev.event_from_payload(node)
        assert node_event is not None
        # A watched node is no message: a phone alone does not ask for it.
        assert await Dispatcher()._instance_rule_push_audience(node_event, node, None) is None

    def test_a_summary_for_web_push_counts_its_direct_messages(self):
        from app.notifications.quiet_hours import Label, QuietRow, build_digest

        rows = [
            QuietRow("message.dm", "contact-ab", 2),
            QuietRow("message.channel", "channel-cd", 3),
        ]
        labels = {"contact-ab": Label("Léa", is_dm=True), "channel-cd": Label("#x", is_open=True)}
        payload = build_digest(iter(rows), labels, names=True, directs=True)
        assert payload is not None and (payload["count"], payload["directs"]) == (5, 2)
        assert "directs" not in (build_digest(rows, labels, names=True) or {})


async def test_a_restore_turns_wakes_off_but_never_on(test_db):
    from app.services.backup import _restore_settings

    settings = await AppSettingsRepository.get()
    await _restore_settings(settings.model_copy(update={"wake_enabled": False}), [])
    assert (await AppSettingsRepository.get()).wake_enabled is False
    await _restore_settings(settings.model_copy(update={"wake_enabled": True}), [])
    assert (await AppSettingsRepository.get()).wake_enabled is False
