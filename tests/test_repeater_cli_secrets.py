"""No password of a repeater or a room reaches a log line: login, CLI command, answer.

The real routes on the real meshcore stack, with a fake radio that relays a fake repeater, DEBUG
everywhere, and every record and debug buffer line checked. The 3-byte password is too short for
``secret_scope()``: only the structural rules cover it.
"""

import asyncio
import logging
from unittest.mock import AsyncMock, patch

import pytest

from app.log_redaction import REDACTED, cli_command_for_log, cli_command_hidden_values, redact_text
from app.models import ContactUpsert
from app.repository import ContactRepository
from app.routers.server_control import reset_server_session_roles_for_tests
from app.services.loomguard_settings import CATALOGUE
from tests.fixtures.fake_node import FakeNode, connected_node
from tests.test_log_redaction import (  # noqa: F401 (debug_logs is a fixture)
    assert_no_secret,
    captured_text,
    debug_logs,
    find,
)

KEY = "5e" * 32
PREFIX = bytes.fromhex(KEY)[:6]
WITNESSES = ["W1tness-Pw!", "q~Z"]


def text_frame(text: str, text_type: int = 1, *, v3: bool = True) -> bytes:
    head = b"\x10\x14\x00\x00" if v3 else b"\x07"
    return head + PREFIX + b"\xff" + bytes([text_type]) + b"\x01\x02\x03\x04" + text.encode()


class RepeaterRadio(FakeNode):
    """A companion radio with one repeater in range, which answers like the firmware."""

    def __init__(self, password: str) -> None:
        super().__init__()
        self.password = password
        self.logins: list[str] = []
        self.sent: list[str] = []
        self.binary_requests = 0
        self.inbox: list[bytes] = []
        self.silent_repeater = False
        self.feed = lambda frame: None

    def __call__(self, payload: bytes) -> list[bytes]:
        if payload[0] == 0x0A and self.inbox:
            return [self.inbox.pop(0)]
        return super().__call__(payload)

    def _cmd_09(self, body: bytes) -> list[bytes]:  # ADD_UPDATE_CONTACT
        return [b"\x00"]

    def _cmd_1a(self, body: bytes) -> list[bytes]:  # SEND_LOGIN
        self.logins.append(body[32:].decode())
        push = b"\x85\x01" + PREFIX + b"\x00\x00\x00\x00\x03\x02"
        return [b"\x06\x01\xaa\xbb\xcc\xdd\x10\x27\x00\x00", push]

    def _cmd_02(self, body: bytes) -> list[bytes]:  # SEND_TXT_MSG
        assert body[0] == 1  # CLI_DATA
        command = body[12:].decode()
        self.sent.append(command)
        if not self.silent_repeater:
            self.inbox.append(text_frame(self.reply(command)))
        return [b"\x06\x00\x01\x02\x03\x04\x10\x27\x00\x00"]

    def _cmd_32(self, body: bytes) -> list[bytes]:  # SEND_BINARY_REQ
        self.binary_requests += 1
        tag = b"\x0a\x0b\x0c\x0d"
        answer = b"\x8c\x00" + tag + b"v1.18.0\nHill\nNadia"
        # Later, as over the air: the app only waits for it once the request is accepted.
        asyncio.get_running_loop().call_later(0.05, self.feed, answer)
        return [b"\x06\x00" + tag + b"\x10\x27\x00\x00"]

    def reply(self, command: str) -> str:
        if command.startswith("password "):
            return f"password now: {command[9:]}"
        if "get " in command and "password" in command or "secret" in command:
            return f"> {self.password}"
        return "OK"


@pytest.fixture(autouse=True)
def _fresh_roles():
    reset_server_session_roles_for_tests()
    yield
    reset_server_session_roles_for_tests()


@pytest.fixture
async def repeater(test_db):
    await ContactRepository.upsert(ContactUpsert(public_key=KEY, name="Hill", type=2))


def no_settling():
    return patch("app.routers.server_control.asyncio.sleep", new_callable=AsyncMock)


async def _command(client, command: str) -> dict:
    response = await client.post(f"/api/contacts/{KEY}/command", json={"command": command})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("password", WITNESSES)
async def test_the_login_password_stays_out_of_the_logs(repeater, client, debug_logs, password):  # noqa: F811
    async with connected_node(RepeaterRadio(password)) as (loop, radio):
        with no_settling():
            response = await client.post(
                f"/api/contacts/{KEY}/repeater/login", json={"password": password}
            )
        await loop.settle()
    assert response.json()["authenticated"] is True
    assert radio.logins == [password]
    assert f"Sending raw data: 1a...{REDACTED}" in captured_text(debug_logs)
    assert "sending pkt : [redacted frame 1a]" in captured_text(debug_logs)
    assert_no_secret(debug_logs, password)


@pytest.mark.parametrize("password", WITNESSES)
@pytest.mark.parametrize(
    ("command", "shown"),
    [
        ("password {}", f"password {REDACTED}"),
        ("  ab|password {}", f"password {REDACTED}"),
        ("set guest.password {}", f"set guest.password {REDACTED}"),
        ("set bridge.secret {}", f"set bridge.secret {REDACTED}"),
        ("get guest.password", "get guest.password"),
        ("get guest.passwordx", f"get guest.password {REDACTED}"),
        ("get ro.password", "get ro.password"),
        ("{}", REDACTED),
    ],
)
async def test_a_command_and_its_answer_stay_out_of_the_logs(
    repeater,
    client,
    debug_logs,  # noqa: F811
    password,
    command,
    shown,
):
    command = command.format(password)
    async with connected_node(RepeaterRadio(password)) as (loop, radio):
        with no_settling():
            body = await _command(client, command)
        await loop.settle()
    assert radio.sent == [command] and body["command"] == command
    if "get " in command:
        assert body["response"] == password
    label = f"repeater {KEY[:12]}"
    assert find(debug_logs, f"Sending command to {label}") == [
        f"Sending command to {label}: {shown}"
    ]
    assert find(debug_logs, "Received response from") == [
        f"Received response from {label} to command: {shown}"
    ]
    assert find(debug_logs, "Dispatching event: EventType.CONTACT_MSG_RECV")
    assert_no_secret(debug_logs, password)


@pytest.mark.parametrize("password", WITNESSES)
async def test_an_answer_after_the_call_stays_out_of_the_logs(
    repeater,
    client,
    debug_logs,  # noqa: F811
    password,
):
    """The late answer is read by the next command, whose own text is harmless."""
    clock = iter(range(0, 100_000, 7))
    async with connected_node(RepeaterRadio(password)) as (loop, radio):
        radio.silent_repeater = True
        with (
            no_settling(),
            patch("app.routers.server_control._monotonic", side_effect=lambda: next(clock)),
        ):
            await _command(client, "get guest.password")
            loop.feed(text_frame(f"> {password}"))
            loop.feed(text_frame(f"> {password}", v3=False))
            await loop.settle()
            radio.sent.clear()
            # Pulled as the answer of "get name": nothing on the wire tells them apart.
            radio._cmd_02 = lambda body: (
                radio.inbox.append(text_frame(f"> {password}")),
                [b"\x06\x00\x01\x02\x03\x04\x10\x27\x00\x00"],
            )[1]
            body = await _command(client, "get name")
        await loop.settle()
    assert body["response"] == password
    assert_no_secret(debug_logs, password)


async def test_owner_info_without_the_guest_password_sends_no_command(repeater, client):
    async with connected_node(RepeaterRadio("unused")) as (loop, radio):
        radio.feed = loop.feed
        with no_settling():
            response = await client.post(
                f"/api/contacts/{KEY}/repeater/owner-info", params={"guest_password": "false"}
            )
        assert response.json() == {
            "owner_info": "Nadia",
            "firmware_version": "v1.18.0",
            "name": "Hill",
            "guest_password": None,
        }
        assert radio.binary_requests == 1 and radio.sent == []

        with no_settling():
            response = await client.post(f"/api/contacts/{KEY}/repeater/owner-info")
        assert response.json()["guest_password"] == "unused"
        assert radio.sent == ["get guest.password"]


@pytest.mark.parametrize(
    ("command", "shown", "hidden"),
    [
        ("get name", "get name", ()),
        ("set freq 869.525", "set freq 869.525", ()),
        ("xy|ver", "xy|ver", ()),
        ("", REDACTED, ("",)),
        ("PASSWORD abcd", f"password {REDACTED}", ("abcd", "abcd")),
        ("password", f"password {REDACTED}", ("", "")),
        ("set guest password abcd", f"set {REDACTED}", None),
        ("set guest.passwordabcd", f"set guest.password {REDACTED}", None),
        ("passwordabcd", REDACTED, ("passwordabcd",)),
        ("ab|cd|password abcd", REDACTED, None),
        ("set name Pinewood", f"set {REDACTED}", None),
        ("set prv.key 00ff", f"set prv.key {REDACTED}", None),
        ("set gest.pssword abcd", f"set {REDACTED}", None),
        ("get gest.pssword abcd", f"get {REDACTED}", ("gest.pssword abcd",) * 2),
        ("get abcd", f"get {REDACTED}", ("abcd", "abcd")),
        ("get name abcd", f"get {REDACTED}", ("name abcd",) * 2),
        ("get", f"get {REDACTED}", ("", "")),
        ("set name Hill top", "set name Hill top", ()),
        ("SET Flood.Max 12", "SET Flood.Max 12", ()),
        ("get owner.info", "get owner.info", ()),
        ("set owner.info Nadia, 5 Elm St", f"set owner.info {REDACTED}", None),
        ("set lat 1.234567", f"set lat {REDACTED}", None),
        ("get latte", f"get {REDACTED}", ("latte", "latte")),
        ("lg list 20", "lg list 20", ()),
    ],
)
def test_what_a_log_line_shows_of_a_command(command, shown, hidden):
    assert cli_command_for_log(command) == shown
    if hidden is not None:
        assert cli_command_hidden_values(command) == hidden


def test_every_loomguard_setting_is_shown():
    keys = [spec.key for spec in CATALOGUE if spec.key != "powersaving"]
    assert len(keys) > 20
    for key in keys:
        assert cli_command_for_log(f"get {key}") == f"get {key}"
        assert cli_command_for_log(f"set {key} 1") == f"set {key} 1"


def test_the_value_of_a_set_is_registered_whole():
    assert "a b " in cli_command_hidden_values("set guest.password a b ")


def test_a_command_with_a_line_break_is_hidden_whole():
    line = "Sending command to 5e5e5e5e5e5e: password a\nsecond line"
    assert redact_text(line) == f"Sending command to 5e5e5e5e5e5e: {REDACTED}"
    assert redact_text(f"x - {line}", unanchored=True).endswith(f"5e5e: {REDACTED}")


def test_chat_messages_keep_their_debug_value():
    sent = b"\x02\x00\x00\x01\x02\x03\x04" + PREFIX + b"hello"
    assert redact_text(f"Sending raw data: {sent.hex()}") == f"Sending raw data: {sent.hex()}"
    for received in (text_frame("hello", 0), text_frame("hello", 2, v3=False)):
        line = f"Received data: {received.hex()}"
        assert redact_text(line) == line
    event = (
        "Dispatching event: EventType.CONTACT_MSG_RECV, {'type': 'PRIV', 'pubkey_prefix': "
        "'5e5e5e5e5e5e', 'path_len': 255, 'txt_type': %d, 'sender_timestamp': 1, 'text': "
        "\"'txt_type': 0, hello\"}, {'txt_type': %d}"
    )
    assert redact_text(event % (0, 0)) == event % (0, 0)
    assert redact_text(event % (1, 1)) == (
        f"Dispatching event: EventType.CONTACT_MSG_RECV, {REDACTED}"
    )


@pytest.mark.parametrize("frame", [b"\x02", b"\x02\x03", b"\x02\x01\x00"])
def test_a_text_frame_that_is_not_a_plain_message_is_hidden(frame):
    assert redact_text(f"Sending raw data: {frame.hex()}") == f"Sending raw data: 02...{REDACTED}"


def test_a_parse_error_on_an_answer_is_hidden(debug_logs):  # noqa: F811
    logging.getLogger("meshcore").error(
        "handle_rx parse error: %s: %s | raw=%s\n%s",
        "ValueError",
        f"bad {WITNESSES[1]}",
        text_frame(f"> {WITNESSES[1]}").hex(),
        "Traceback: ...",
    )
    assert_no_secret(debug_logs, WITNESSES[1])
