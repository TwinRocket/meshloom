"""The role a repeater or room server grants on login, and what it changes.

The firmware runs a text CLI command only for an admin client
(``ClientInfo::isAdmin()``) and drops it without a reply otherwise, so a guest
login used to look like a success and then every admin pane timed out.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from meshcore import EventType

from app.models import Contact
from app.radio import radio_manager
from app.routers.repeaters import prepare_repeater_connection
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
