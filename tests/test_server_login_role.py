"""The role a repeater or room server grants on login, and what it changes.

The firmware runs a text CLI command only for an admin client
(``ClientInfo::isAdmin()``) and drops it without a reply otherwise, so a guest
login used to look like a success and then every admin pane timed out.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from meshcore import EventType

from app.models import Contact
from app.radio import radio_manager
from app.repository import ContactRepository, RepeaterPaneCacheRepository
from app.routers.repeaters import prepare_repeater_connection, repeater_node_info
from app.routers.server_control import (
    batch_cli_fetch,
    server_cli_refused,
    server_login_role,
    server_session_role,
)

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

    def _subscribe(self, kind, callback, attribute_filters=None):
        self.subscriptions[kind] = callback
        return MagicMock(unsubscribe=MagicMock())

    async def _add_contact(self, _contact):
        self.flood = False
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

    async def _cmd(self, _dst, cmd):
        self.calls.append(cmd)
        self.reply = f"> {cmd}!" if self.reachable else None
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
