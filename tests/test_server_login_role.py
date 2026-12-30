"""The role a repeater or room server grants on login, and what it changes.

The firmware runs a text CLI command only for an admin client
(``ClientInfo::isAdmin()``) and drops it without a reply otherwise, so a guest
login used to look like a success and then every admin pane timed out.
"""

import asyncio
import time
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from meshcore import EventType

from app.models import Contact
from app.radio import radio_manager
from app.repository import ContactRepository, RepeaterPaneCacheRepository
from app.routers.repeaters import (
    prepare_repeater_connection,
    repeater_advert_intervals,
    repeater_node_info,
    repeater_radio_settings,
)
from app.routers.server_control import (
    SESSION_RENEWAL_COOLDOWN_SECONDS,
    batch_cli_fetch,
    reset_server_session_roles_for_tests,
    server_cli_refused,
    server_login_role,
    server_session_role,
)
from app.services.loomguard import read_settings

KEY_A = "aa" * 32


@pytest.fixture(autouse=True)
def _reset_radio_state():
    prev = radio_manager._meshcore
    prev_lock = radio_manager._operation_lock
    yield
    radio_manager._meshcore = prev
    radio_manager._operation_lock = prev_lock


def _result(event_type, payload=None):
    result = MagicMock()
    result.type = event_type
    result.payload = payload or {}
    return result


def _contact() -> Contact:
    return Contact(public_key=KEY_A, name="Repeater", type=2)


def _mc_answering(event_type: EventType | None, payload: dict | None = None):
    """A radio whose login draws ``event_type`` with ``payload`` (None: no reply)."""
    mc = MagicMock()
    mc.commands = MagicMock()
    mc.commands.add_contact = AsyncMock(return_value=_result(EventType.OK))
    mc.commands.reset_path = AsyncMock(return_value=_result(EventType.OK))
    mc.commands.send_cmd = AsyncMock(return_value=_result(EventType.OK))
    mc.stop_auto_message_fetching = AsyncMock()
    mc.start_auto_message_fetching = AsyncMock()
    subscriptions: dict = {}

    def _subscribe(kind, callback, attribute_filters=None):
        subscriptions[kind] = callback
        return MagicMock(unsubscribe=MagicMock())

    async def _send_login(*_args, **_kwargs):
        if event_type is not None:
            subscriptions[event_type](_result(event_type, payload))
        return _result(EventType.MSG_SENT)

    mc.subscribe = MagicMock(side_effect=_subscribe)
    mc.commands.send_login = AsyncMock(side_effect=_send_login)
    return mc


class TestServerLoginRole:
    @pytest.mark.parametrize(
        ("acl", "role"),
        [(0, "guest"), (1, "read_only"), (2, "read_write"), (3, "admin"), (0x83, "admin")],
    )
    def test_role_comes_from_the_acl_low_bits(self, acl, role):
        payload = {"permissions": 0, "is_admin": False, "acl_permissions": acl}
        assert server_login_role(payload) == role

    def test_admin_flag_without_acl_byte_is_admin(self):
        assert server_login_role({"permissions": 1, "is_admin": True}) == "admin"

    def test_non_admin_flag_without_acl_byte_is_unknown(self):
        # The legacy "OK" reply always reports is_admin false.
        assert server_login_role({"permissions": 0, "is_admin": False}) == "unknown"

    @pytest.mark.parametrize("payload", [None, {}, "x", {"acl_permissions": True}])
    def test_anything_else_is_unknown(self, payload):
        assert server_login_role(payload) == "unknown"


class TestLoginReportsRole:
    @pytest.mark.asyncio
    async def test_guest_login_reports_guest_and_is_remembered(self):
        mc = _mc_answering(
            EventType.LOGIN_SUCCESS,
            {"pubkey_prefix": KEY_A[:12], "is_admin": False, "acl_permissions": 0},
        )

        response = await prepare_repeater_connection(mc, _contact(), "")

        assert response.authenticated is True
        assert response.role == "guest"
        assert server_session_role(KEY_A) == "guest"
        assert server_cli_refused(KEY_A) is True

    @pytest.mark.asyncio
    async def test_admin_login_reports_admin(self):
        mc = _mc_answering(
            EventType.LOGIN_SUCCESS,
            {"pubkey_prefix": KEY_A[:12], "is_admin": True, "acl_permissions": 3},
        )

        response = await prepare_repeater_connection(mc, _contact(), "secret")

        assert response.role == "admin"
        assert server_cli_refused(KEY_A) is False

    @pytest.mark.asyncio
    async def test_rejected_login_is_unknown_and_forgets_the_old_role(self):
        guest = _mc_answering(
            EventType.LOGIN_SUCCESS, {"pubkey_prefix": KEY_A[:12], "acl_permissions": 0}
        )
        await prepare_repeater_connection(guest, _contact(), "")
        assert server_cli_refused(KEY_A) is True

        rejected = _mc_answering(EventType.LOGIN_FAILED, {"pubkey_prefix": KEY_A[:12]})
        response = await prepare_repeater_connection(rejected, _contact(), "wrong")

        assert response.authenticated is False
        assert response.role == "unknown"
        assert server_cli_refused(KEY_A) is False

    @pytest.mark.asyncio
    async def test_timeout_forgets_the_old_role(self):
        guest = _mc_answering(
            EventType.LOGIN_SUCCESS, {"pubkey_prefix": KEY_A[:12], "acl_permissions": 0}
        )
        await prepare_repeater_connection(guest, _contact(), "")

        silent = _mc_answering(None)
        with patch("app.routers.repeaters.REPEATER_LOGIN_RESPONSE_TIMEOUT_SECONDS", 0):
            response = await prepare_repeater_connection(silent, _contact(), "secret")

        assert response.status == "timeout"
        assert response.role == "unknown"
        assert server_session_role(KEY_A) == "unknown"


class TestCliSkippedForNonAdmin:
    @pytest.mark.asyncio
    async def test_batch_sends_nothing_after_a_guest_login(self):
        mc = _mc_answering(
            EventType.LOGIN_SUCCESS, {"pubkey_prefix": KEY_A[:12], "acl_permissions": 0}
        )
        await prepare_repeater_connection(mc, _contact(), "")
        mc.commands.send_cmd.reset_mock()

        with patch.object(radio_manager, "_meshcore", mc):
            results = await batch_cli_fetch(
                _contact(), "test_op", [("get name", "name"), ("clock", "clock_utc")]
            )

        assert results == {"name": None, "clock_utc": None}
        mc.commands.send_cmd.assert_not_awaited()
        mc.commands.add_contact.assert_awaited_once()  # only the login's

    @pytest.mark.asyncio
    async def test_batch_still_sends_when_the_role_is_unknown(self):
        mc = _mc_answering(None)
        mc.commands.get_msg = AsyncMock(
            return_value=_result(
                EventType.CONTACT_MSG_RECV,
                {"pubkey_prefix": KEY_A[:12], "text": "> Node", "txt_type": 1},
            )
        )

        with (
            patch.object(radio_manager, "_meshcore", mc),
            patch("app.routers.server_control._flush_pending_messages", new_callable=AsyncMock),
            patch("app.routers.server_control.asyncio.sleep", new_callable=AsyncMock),
        ):
            results = await batch_cli_fetch(_contact(), "test_op", [("get name", "name")])

        assert results == {"name": "Node"}
        mc.commands.send_cmd.assert_awaited_once()


class _SilentCliRepeater:
    """A repeater whose CLI replies get lost until a flood login renews the session.

    ``acl``: role bits its ACL holds for this radio (None: the login is not answered).
    """

    def __init__(self, acl: int | None, *, healed_by_login: bool = True):
        self.acl = acl
        self.healed_by_login = healed_by_login
        self.calls: list[str] = []
        self.reachable = False
        self.reply: str | None = None
        self.flood = False
        self.subscriptions: dict = {}
        self.deaf_to: set[str] = set()
        self.learnt = {"out_path": "bb", "out_path_len": 1, "out_path_hash_mode": 0}
        self.staged: list[tuple[str, int]] = []
        self.mc = MagicMock()
        self.mc.stop_auto_message_fetching = AsyncMock()
        self.mc.start_auto_message_fetching = AsyncMock()
        self.mc.subscribe = MagicMock(side_effect=self._subscribe)
        commands = self.mc.commands = MagicMock()
        commands.add_contact = AsyncMock(side_effect=self._add_contact)
        commands.reset_path = AsyncMock(side_effect=self._reset_path)
        commands.send_login = AsyncMock(side_effect=self._login)
        commands.send_cmd = AsyncMock(side_effect=self._cmd)
        commands.get_msg = AsyncMock(side_effect=self._get_msg)
        commands.get_contact_by_key = AsyncMock(
            side_effect=lambda key: _result(
                EventType.NEXT_CONTACT, {"public_key": key.hex(), **self.learnt}
            )
        )

    def _subscribe(self, kind, callback, attribute_filters=None):
        self.subscriptions[kind] = callback
        return MagicMock(unsubscribe=MagicMock())

    async def _add_contact(self, contact):
        self.flood = False
        self.staged.append((contact["out_path"], contact["out_path_len"]))
        return _result(EventType.OK)

    async def _reset_path(self, _key):
        self.flood = True
        return _result(EventType.OK)

    async def _login(self, _key, password):
        self.calls.append(f"login:{password}:{'flood' if self.flood else 'routed'}")
        if self.acl is not None:
            self.reachable = self.healed_by_login and self.acl == 3
            self.subscriptions[EventType.LOGIN_SUCCESS](
                _result(
                    EventType.LOGIN_SUCCESS,
                    {"pubkey_prefix": KEY_A[:12], "acl_permissions": self.acl},
                )
            )
        return _result(EventType.MSG_SENT)

    async def _refuse(self, *_args):
        return _result(EventType.ERROR, {"error_code": 3})

    async def _cmd(self, _dst, cmd):
        self.calls.append(cmd)
        self.reply = f"> {cmd}!" if self.reachable and cmd not in self.deaf_to else None
        return _result(EventType.MSG_SENT)

    async def _get_msg(self, timeout=None):
        if self.reply is None:
            return _result(EventType.NO_MORE_MSGS)
        text, self.reply = self.reply, None
        return _result(
            EventType.CONTACT_MSG_RECV,
            {"pubkey_prefix": KEY_A[:12], "text": text, "txt_type": 1},
        )


@pytest.fixture
def fast_cli():
    """Let the 10 s waits for a reply elapse at once."""
    ticks = iter(range(0, 1_000_000, 6))
    with (
        patch("app.routers.server_control._monotonic", side_effect=lambda: next(ticks)),
        patch("app.routers.server_control.asyncio.sleep", new_callable=AsyncMock),
        patch("app.routers.server_control.SERVER_LOGIN_RESPONSE_TIMEOUT_SECONDS", 0.01),
    ):
        yield


@pytest.mark.usefixtures("fast_cli")
class TestResumedSession:
    """A dashboard resumed from the browser runs CLI panes without any login first."""

    COMMANDS = [("get name", "name"), ("clock", "clock_utc")]

    async def _fetch(self, repeater: _SilentCliRepeater, contact: Contact | None = None):
        with patch.object(radio_manager, "_meshcore", repeater.mc):
            return await batch_cli_fetch(contact or _contact(), "test_op", self.COMMANDS)

    @pytest.mark.asyncio
    async def test_silence_renews_the_session_by_flood_and_resends(self, test_db):
        repeater = _SilentCliRepeater(acl=3)

        results = await self._fetch(repeater)

        assert results == {"name": "get name!", "clock_utc": "clock!"}
        assert repeater.calls == ["get name", "login::flood", "get name", "clock"]
        assert server_session_role(KEY_A) == "admin"

    @pytest.mark.asyncio
    async def test_a_non_admin_session_is_learnt_and_stops_the_batch(self, test_db):
        repeater = _SilentCliRepeater(acl=0)

        results = await self._fetch(repeater)

        assert results == {"name": None, "clock_utc": None}
        assert repeater.calls == ["get name", "login::flood"]
        assert server_cli_refused(KEY_A) is True

    @pytest.mark.asyncio
    async def test_a_mute_repeater_is_not_asked_the_whole_batch(self, test_db):
        repeater = _SilentCliRepeater(acl=None)
        assert await self._fetch(repeater) == {"name": None, "clock_utc": None}
        assert repeater.calls == ["get name", "login::flood"]

        reset_server_session_roles_for_tests()  # past the cooldown
        deaf_cli = _SilentCliRepeater(acl=3, healed_by_login=False)
        assert await self._fetch(deaf_cli) == {"name": None, "clock_utc": None}
        assert deaf_cli.calls == ["get name", "login::flood", "get name"]

    @pytest.mark.asyncio
    async def test_a_room_is_never_logged_in_behind_the_user(self, test_db):
        room = _SilentCliRepeater(acl=3)
        await self._fetch(room, Contact(public_key=KEY_A, name="Room", type=3))
        assert room.calls == ["get name", "clock"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("acl", "status", "code"),
        [(None, 422, "repeater_cli_no_reply"), (1, 403, "repeater_admin_required")],
    )
    async def test_pane_reports_it_and_keeps_the_cached_values(self, test_db, acl, status, code):
        await ContactRepository.upsert({"public_key": KEY_A, "name": "Repeater", "type": 2})
        await RepeaterPaneCacheRepository.put(KEY_A, "node_info", {"name": "Known"})
        repeater = _SilentCliRepeater(acl=acl)

        with (
            patch.object(radio_manager, "_meshcore", repeater.mc),
            patch("app.routers.repeaters.radio_manager.require_connected"),
            pytest.raises(HTTPException) as exc,
        ):
            await repeater_node_info(KEY_A)

        assert exc.value.status_code == status
        assert exc.value.detail["code"] == code
        if acl is not None:
            assert exc.value.detail["params"] == {"role": "read_only"}
        cached = await RepeaterPaneCacheRepository.get_all(KEY_A)
        assert cached["node_info"]["data"] == {"name": "Known"}

    @pytest.mark.asyncio
    async def test_every_pane_shares_one_renewal_and_one_cooldown(self, test_db):
        repeater = _SilentCliRepeater(acl=None)
        with patch("app.routers.server_control._renewal_clock", return_value=1000.0) as clock:
            for _ in range(5):
                await self._fetch(repeater)
            assert repeater.calls == ["get name", "login::flood"] + ["get name"] * 4

            clock.return_value = 1000.0 + SESSION_RENEWAL_COOLDOWN_SECONDS - 1
            await self._fetch(repeater)
            assert repeater.calls.count("login::flood") == 1

            clock.return_value = 1000.0 + SESSION_RENEWAL_COOLDOWN_SECONDS
            await self._fetch(repeater)
            assert repeater.calls.count("login::flood") == 2

    @pytest.mark.asyncio
    async def test_concurrent_panes_renew_once(self, test_db):
        repeater = _SilentCliRepeater(acl=None)
        with patch.object(radio_manager, "_meshcore", repeater.mc):
            await asyncio.gather(
                *(batch_cli_fetch(_contact(), f"pane_{i}", self.COMMANDS) for i in range(3))
            )
        assert repeater.calls.count("login::flood") == 1

    @pytest.mark.asyncio
    async def test_a_user_login_is_never_held_back_and_lifts_the_cooldown(self, test_db):
        repeater = _SilentCliRepeater(acl=None)
        await self._fetch(repeater)

        repeater.acl = 3
        response = await prepare_repeater_connection(repeater.mc, _contact(), "secret")
        assert response.role == "admin"

        repeater.reachable = False
        assert (await self._fetch(repeater))["name"] == "get name!"
        assert repeater.calls.count("login::flood") == 2

    @pytest.mark.asyncio
    async def test_an_unconfirmed_user_login_does_not_lift_the_cooldown(self, test_db):
        repeater = _SilentCliRepeater(acl=None)
        await self._fetch(repeater)
        with patch("app.routers.repeaters.REPEATER_LOGIN_RESPONSE_TIMEOUT_SECONDS", 0):
            await prepare_repeater_connection(repeater.mc, _contact(), "wrong")
        await self._fetch(repeater)
        assert repeater.calls.count("login::flood") == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("error", "logins"),
        [({"error_code": 3}, 2), ({"reason": "no_event_received"}, 1)],
    )
    async def test_a_login_the_radio_refused_starts_no_cooldown(self, test_db, error, logins):
        """Refused: nothing went on air. No answer from the radio: it may have been sent."""
        repeater = _SilentCliRepeater(acl=3)
        login = repeater.mc.commands.send_login = AsyncMock(
            return_value=_result(EventType.ERROR, error)
        )
        await self._fetch(repeater)
        await self._fetch(repeater)
        assert login.await_count == logins

    @pytest.mark.asyncio
    async def test_a_session_lost_after_a_good_renewal_stops_batches_again(self, test_db):
        repeater = _SilentCliRepeater(acl=3)
        await self._fetch(repeater)
        repeater.reachable = False
        await self._fetch(repeater)
        repeater.calls.clear()
        await self._fetch(repeater)
        assert repeater.calls == ["get name"]

    @pytest.mark.asyncio
    async def test_the_old_route_is_not_taken_for_a_learnt_one(self, test_db):
        """The path reset failed: what the radio holds may still be the dead route."""
        repeater = _SilentCliRepeater(acl=3)
        repeater.mc.commands.reset_path = AsyncMock(side_effect=repeater._refuse)
        await self._fetch(repeater)
        repeater.mc.commands.get_contact_by_key.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_only_a_contact_reply_gives_a_route(self, test_db):
        await ContactRepository.upsert({"public_key": KEY_A, "name": "Repeater", "type": 2})
        repeater = _SilentCliRepeater(acl=3)
        repeater.mc.commands.get_contact_by_key = AsyncMock(
            return_value=_result(EventType.ERROR, repeater.learnt)
        )
        await self._fetch(repeater)
        assert repeater.staged[-1] == ("", -1)
        after = await ContactRepository.get_by_key(KEY_A)
        assert after is not None and after.direct_path_len == -1

    @pytest.mark.asyncio
    async def test_a_lost_reply_later_in_the_batch_is_not_a_dead_session(self, test_db):
        repeater = _SilentCliRepeater(acl=3)
        repeater.reachable = True
        repeater.deaf_to = {"clock"}
        assert await self._fetch(repeater) == {"name": "get name!", "clock_utc": None}
        assert repeater.calls == ["get name", "clock"]

    @pytest.mark.asyncio
    async def test_after_a_renewal_that_worked_one_loss_does_not_end_the_batch(self, test_db):
        repeater = _SilentCliRepeater(acl=3)
        await self._fetch(repeater)
        repeater.calls.clear()
        repeater.deaf_to = {"get name"}
        assert await self._fetch(repeater) == {"name": None, "clock_utc": "clock!"}
        assert repeater.calls == ["get name", "clock"]

    @pytest.mark.asyncio
    async def test_a_failed_renewal_keeps_the_known_role(self, test_db):
        repeater = _SilentCliRepeater(acl=3)
        await prepare_repeater_connection(repeater.mc, _contact(), "secret")
        repeater.acl, repeater.reachable = None, False
        await self._fetch(repeater)
        assert server_session_role(KEY_A) == "admin"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("learnt", "route"),
        [
            ({"out_path": "bb", "out_path_len": 1, "out_path_hash_mode": 0}, ("bb", 1)),
            ({"out_path": "", "out_path_len": -1, "out_path_hash_mode": -1}, ("", -1)),
        ],
    )
    async def test_the_dead_stored_route_is_not_put_back(self, test_db, learnt, route):
        await ContactRepository.upsert({"public_key": KEY_A, "name": "Repeater", "type": 2})
        await ContactRepository.update_direct_path(KEY_A, "dd", 1, 0)
        stored = await ContactRepository.get_by_key(KEY_A)
        assert stored is not None
        repeater = _SilentCliRepeater(acl=3)
        repeater.learnt = learnt

        await self._fetch(repeater, stored)

        # First try, then the renewal, on the stored route; the resend and the rest on the new one.
        assert repeater.staged == [("dd", 1), ("dd", 1), route, route]
        after = await ContactRepository.get_by_key(KEY_A)
        assert after is not None
        assert after.direct_path == ("bb" if route[1] >= 0 else "dd")

    @pytest.mark.asyncio
    async def test_the_radio_is_free_between_the_steps_of_a_renewal(self, test_db):
        repeater = _SilentCliRepeater(acl=3)
        held: list[list[str]] = []
        real = radio_manager.radio_operation

        @asynccontextmanager
        async def _recording(*args, **kwargs):
            start = len(repeater.calls)
            async with real(*args, **kwargs) as mc:
                yield mc
            held.append(repeater.calls[start:])

        with patch.object(radio_manager, "radio_operation", _recording):
            await self._fetch(repeater)
        assert held == [["get name"], ["login::flood"], ["get name"], ["clock"]]


@pytest.mark.usefixtures("fast_cli")
class TestPartialAnswer:
    """A field left out keeps its last known value, with the time it was read."""

    async def _node_info(self, repeater: _SilentCliRepeater):
        repeater.reachable = True
        with (
            patch.object(radio_manager, "_meshcore", repeater.mc),
            patch("app.routers.repeaters.radio_manager.require_connected"),
        ):
            return await repeater_node_info(KEY_A)

    @pytest.mark.asyncio
    async def test_keeps_the_value_and_its_real_age(self, test_db):
        await ContactRepository.upsert({"public_key": KEY_A, "name": "Repeater", "type": 2})
        now = int(time.time())
        clock = "app.repository.repeater_pane_cache.time.time"
        with patch(clock, return_value=now - 500):
            await RepeaterPaneCacheRepository.put(
                KEY_A, "node_info", {"name": "Old", "lat": "1.5", "lon": None}
            )
        repeater = _SilentCliRepeater(acl=3)
        repeater.deaf_to = {"get lat", "get lon"}

        for _ in range(2):  # the age does not restart with a second partial answer
            response = await self._node_info(repeater)
            assert response.name == "get name!"
            assert response.lat == "1.5"
            assert response.lon is None
            assert response.stale == {"lat": now - 500}
        cached = await RepeaterPaneCacheRepository.get_all(KEY_A)
        assert cached["node_info"]["data"]["stale"] == {"lat": now - 500}

        repeater.deaf_to = set()
        response = await self._node_info(repeater)
        assert response.lat == "get lat!"
        assert response.stale == {}

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("route", "pane", "field", "command"),
        [
            (repeater_radio_settings, "radio_settings", "tx_power", "get tx"),
            (
                repeater_advert_intervals,
                "advert_intervals",
                "flood_advert_interval",
                "get flood.advert.interval",
            ),
        ],
    )
    async def test_the_other_panes_date_it_too(self, test_db, route, pane, field, command):
        await ContactRepository.upsert({"public_key": KEY_A, "name": "Repeater", "type": 2})
        await RepeaterPaneCacheRepository.put(KEY_A, pane, {field: "7"})
        read_at = (await RepeaterPaneCacheRepository.get_all(KEY_A))[pane]["fetched_at"]
        repeater = _SilentCliRepeater(acl=3)
        repeater.reachable, repeater.deaf_to = True, {command}
        with (
            patch.object(radio_manager, "_meshcore", repeater.mc),
            patch("app.routers.repeaters.radio_manager.require_connected"),
        ):
            response = await route(KEY_A)
        assert getattr(response, field) == "7"
        assert response.stale == {field: read_at}

    @pytest.mark.asyncio
    async def test_a_value_older_than_the_cache_limit_is_dropped(self, test_db):
        await ContactRepository.upsert({"public_key": KEY_A, "name": "Repeater", "type": 2})
        await RepeaterPaneCacheRepository.put(
            KEY_A, "node_info", {"lat": "1.5", "stale": {"lat": 1}}
        )
        repeater = _SilentCliRepeater(acl=3)
        repeater.deaf_to = {"get lat"}
        response = await self._node_info(repeater)
        assert response.lat is None
        assert response.stale == {}


@pytest.mark.usefixtures("fast_cli")
class TestSilentPanes:
    @pytest.mark.asyncio
    async def test_radio_settings_report_silence(self, test_db):
        await ContactRepository.upsert({"public_key": KEY_A, "name": "Repeater", "type": 2})
        repeater = _SilentCliRepeater(acl=None)
        with (
            patch.object(radio_manager, "_meshcore", repeater.mc),
            patch("app.routers.repeaters.radio_manager.require_connected"),
            pytest.raises(HTTPException) as exc,
        ):
            await repeater_radio_settings(KEY_A)
        assert exc.value.detail["code"] == "repeater_cli_no_reply"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("acl", "status", "code"),
        [(None, 422, "loomguard_no_reply"), (0, 403, "loomguard_admin_required")],
    )
    async def test_loomguard_settings_tell_silence_from_refusal(self, test_db, acl, status, code):
        repeater = _SilentCliRepeater(acl=acl)
        with (
            patch.object(radio_manager, "_meshcore", repeater.mc),
            pytest.raises(HTTPException) as exc,
        ):
            await read_settings(_contact())
        assert exc.value.status_code == status
        assert exc.value.detail["code"] == code
