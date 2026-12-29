import asyncio
import logging
import time
from enum import Enum
from typing import TYPE_CHECKING

from fastapi import HTTPException
from meshcore import EventType

from app.log_redaction import cli_command_for_log, cli_command_hidden_values, secret_scope
from app.models import (
    CONTACT_TYPE_REPEATER,
    CONTACT_TYPE_ROOM,
    CommandResponse,
    Contact,
    RepeaterLoginResponse,
    ServerLoginRole,
)
from app.radio_sync import (
    _store_pending_channel_message,
    _store_pending_direct_message,
    drain_pending_messages,
)
from app.repository import ContactRepository
from app.services.contact_access import ensure_on_radio
from app.services.radio_runtime import radio_runtime as radio_manager

if TYPE_CHECKING:
    from collections.abc import Callable

    from meshcore.events import Event

logger = logging.getLogger(__name__)

SERVER_LOGIN_RESPONSE_TIMEOUT_SECONDS = 5.0

# Firmware ACL roles (``ClientACL.h``: ``PERM_ACL_ROLE_MASK`` is the low 2 bits).
# Only ``PERM_ACL_ADMIN`` passes ``ClientInfo::isAdmin()``, and the repeater and
# room firmware run a text CLI command only for an admin client: anything else
# is dropped without a reply.
_ACL_ROLE_MASK = 0x03
_ACL_ROLES: dict[int, ServerLoginRole] = {
    0: "guest",
    1: "read_only",
    2: "read_write",
    3: "admin",
}
_NON_ADMIN_ROLES: frozenset[ServerLoginRole] = frozenset({"guest", "read_only", "read_write"})

# Role the last confirmed login on each server contact granted, keyed by the
# lowercase public key. The server's ACL is keyed by this radio's identity, so
# the role belongs to the radio, not to a browser or an account. In memory only:
# after a restart nothing is known and every CLI command is sent as before.
_server_session_roles: dict[str, ServerLoginRole] = {}


def server_login_role(payload: object) -> ServerLoginRole:
    """Read the granted role from a ``LOGIN_SUCCESS`` payload (meshcore 2.3.17).

    The firmware's new-style login reply carries ``is_admin`` (``reply_data[6]``)
    and, since the ACL permissions landed, the client's permission byte
    (``reply_data[7]``, ``acl_permissions`` here), whose low 2 bits are the role.
    Without ``acl_permissions`` only an admin flag can be trusted: the legacy
    ``"OK"`` reply always says not admin, so a non-admin flag there is unknown.
    """
    if not isinstance(payload, dict):
        return "unknown"
    acl = payload.get("acl_permissions")
    if isinstance(acl, int) and not isinstance(acl, bool):
        return _ACL_ROLES[acl & _ACL_ROLE_MASK]
    if payload.get("is_admin") is True:
        return "admin"
    return "unknown"


def _record_login_outcome(public_key: str, response: RepeaterLoginResponse) -> None:
    """Remember the role of a confirmed login; forget it on any other outcome.

    An unconfirmed login may still have changed the server's ACL (the reply can
    be lost in transit), so it must not leave an older role behind.
    """
    key = public_key.lower()
    if response.authenticated and response.role != "unknown":
        _server_session_roles[key] = response.role
    else:
        _server_session_roles.pop(key, None)


def server_session_role(public_key: str) -> ServerLoginRole:
    """Role of the last confirmed login on this contact, ``unknown`` if none."""
    return _server_session_roles.get(public_key.lower(), "unknown")


def server_cli_refused(public_key: str) -> bool:
    """True when the last confirmed login granted a role the firmware refuses CLI to."""
    return server_session_role(public_key) in _NON_ADMIN_ROLES


# A silent repeater gets at most one flood login per this delay, whoever asks and
# through whichever pane. Ten minutes outlasts a whole Load All against a silent
# repeater (eleven panes, most of them one or two 10 s waits), so a run can never send
# two, and is short enough to retry a repeater that comes back.
SESSION_RENEWAL_COOLDOWN_SECONDS = 600.0

# Last renewal per repeater: when it was sent, and whether the CLI answered since.
_session_renewals: dict[str, tuple[float, bool]] = {}


def _renewal_clock() -> float:
    """Wrapper around time.monotonic() for testability."""
    return time.monotonic()


def _session_renewal_due(key: str) -> bool:
    last = _session_renewals.get(key)
    return last is None or _renewal_clock() - last[0] >= SESSION_RENEWAL_COOLDOWN_SECONDS


def _last_renewal_worked(key: str) -> bool:
    last = _session_renewals.get(key)
    return last is not None and last[1]


def _note_cli_outcome(key: str, *, answered: bool) -> None:
    last = _session_renewals.get(key)
    if last is not None:
        _session_renewals[key] = (last[0], answered)


def reset_server_session_roles_for_tests() -> None:
    _server_session_roles.clear()
    _session_renewals.clear()


def _monotonic() -> float:
    """Wrapper around time.monotonic() for testability."""
    return time.monotonic()


def get_server_contact_label(contact: Contact) -> str:
    """Return a user-facing label for server-capable contacts."""
    if contact.type == CONTACT_TYPE_REPEATER:
        return "repeater"
    if contact.type == CONTACT_TYPE_ROOM:
        return "room server"
    return "server"


def _send_cmd_destination(contact: Contact) -> dict:
    """Build the destination meshcore ``send_cmd`` needs to pick the text type.

    ``send_cmd`` reads ``dst["type"]`` to pick ``CLI_CMD`` (chat) vs
    ``CLI_DATA`` (repeater/room/sensor). With a public-key string, meshcore
    2.3.15 assumes a repeater (2.3.9.1 raised ``TypeError``), so the full
    contact dict is still required.
    """
    return contact.to_radio_dict()


def require_server_capable_contact(
    contact: Contact,
    *,
    allowed_types: tuple[int, ...] = (CONTACT_TYPE_REPEATER, CONTACT_TYPE_ROOM),
) -> None:
    """Raise 400 if the contact does not support server control/login features."""
    if contact.type not in allowed_types:
        expected = ", ".join(str(value) for value in allowed_types)
        raise HTTPException(
            status_code=400,
            detail=f"Contact is not a supported server contact (type={contact.type}, expected one of {expected})",
        )


def _login_rejected_message(label: str) -> str:
    return (
        f"The {label} replied but did not confirm this login. "
        f"Existing access may still allow some {label} operations, but privileged actions may fail."
    )


def _login_send_failed_message(label: str) -> str:
    return (
        f"The login request could not be sent to the {label}. "
        f"You're free to attempt interaction; try logging in again if authenticated actions fail."
    )


def _login_timeout_message(label: str) -> str:
    return (
        f"No login confirmation was heard from the {label}. "
        "That can mean the password was wrong or the reply was missed in transit. "
        "You're free to attempt interaction; try logging in again if authenticated actions fail."
    )


def _login_flood_retry_timeout_message(label: str) -> str:
    return (
        f"No login confirmation was heard from the {label}, including a retry sent as flood "
        "in case the stored route was stale. That can mean the password was wrong, the "
        f"{label} is out of range, or the reply was missed in transit. "
        "You're free to attempt interaction; try logging in again if authenticated actions fail."
    )


def extract_response_text(event) -> str:
    """Extract text from a CLI response event, stripping the firmware '> ' prefix."""
    text = event.payload.get("text", str(event.payload))
    if text.startswith("> "):
        text = text[2:]
    return text


async def _flush_pending_messages(mc) -> None:
    """Drain the radio's pending-message buffer before issuing a CLI command.

    A CLI response that arrived after a previous command already returned can
    sit buffered in the radio. Without this flush, the next command's fetch
    could pull that stale response and mis-attribute it as the new command's
    answer (the firmware does not correlate responses to requests). Draining
    first routes any real DMs/channel messages to storage and lets stale CLI
    responses (txt_type=1) be dropped by ``event_handlers.on_contact_message``,
    so they cannot be returned as this command's answer.

    This shrinks — but cannot fully eliminate — same-contact straddle
    mis-attribution: a reply that is still in flight when we send can only be
    bounded by a protocol-level request id, which the wire format lacks.
    """
    try:
        drained = await drain_pending_messages(mc)
        if drained:
            logger.debug("Flushed %d buffered message(s) before CLI send", drained)
    except Exception:
        logger.debug("Pre-send message flush failed", exc_info=True)


async def fetch_contact_cli_response(
    mc,
    target_pubkey_prefix: str,
    timeout: float = 20.0,
) -> "Event | None":
    """Fetch a CLI response (txt_type=1) from a specific contact.

    CLI responses arrive as ``CONTACT_MSG_RECV`` events, and the dispatcher
    clones every such event to *all* subscribers. The permanent handler in
    ``event_handlers.on_contact_message`` can therefore consume (and drop) a
    response in the gap between this loop's ``get_msg`` polls, producing a
    spurious timeout even though the response was delivered.

    To close that race we hold a request-scoped subscription for the target's
    CLI responses for the whole window. Whichever path observes the response
    first wins — ``get_msg``'s return value on the happy path, or the
    subscription when ``get_msg`` misses it — and the subscription is torn down
    in ``finally`` so nothing outlives this call (no global state, so a late or
    duplicate response cannot leak into an unrelated later fetch).

    ``get_msg`` is still polled to pump the radio into delivering buffered
    frames and to route any unrelated DMs/channel messages to storage.
    """
    loop = asyncio.get_running_loop()
    response_future: asyncio.Future = loop.create_future()

    def _capture(event: "Event") -> None:
        # Dispatcher invokes sync callbacks inline with a cloned event; the
        # attribute filter guarantees this only fires for the target's CLI
        # responses, so we resolve with the first one seen.
        if not response_future.done():
            response_future.set_result(event)

    subscription = mc.subscribe(
        EventType.CONTACT_MSG_RECV,
        _capture,
        attribute_filters={"pubkey_prefix": target_pubkey_prefix, "txt_type": 1},
    )

    try:
        deadline = _monotonic() + timeout

        while _monotonic() < deadline:
            if response_future.done():
                return response_future.result()

            try:
                result = await mc.commands.get_msg(timeout=2.0)
            except TimeoutError:
                continue
            except Exception as exc:
                logger.debug("get_msg() exception: %s", exc)
                await asyncio.sleep(1.0)
                continue

            if result.type == EventType.NO_MORE_MSGS:
                # The subscription may have captured a late delivery the radio
                # didn't hand back through this poll; prefer it over sleeping.
                if response_future.done():
                    return response_future.result()
                await asyncio.sleep(1.0)
                continue

            if result.type == EventType.ERROR:
                logger.debug("get_msg() error: %s", result.payload)
                await asyncio.sleep(1.0)
                continue

            if result.type == EventType.CONTACT_MSG_RECV:
                msg_prefix = result.payload.get("pubkey_prefix", "")
                txt_type = result.payload.get("txt_type", 0)
                if msg_prefix == target_pubkey_prefix and txt_type == 1:
                    return result
                logger.debug(
                    "Storing non-target DM (from=%s, txt_type=%d) consumed while waiting for %s",
                    msg_prefix,
                    txt_type,
                    target_pubkey_prefix,
                )
                await _store_pending_direct_message(result)
                continue

            if result.type == EventType.CHANNEL_MSG_RECV:
                logger.debug(
                    "Storing channel message (channel_idx=%s) consumed during CLI fetch",
                    result.payload.get("channel_idx"),
                )
                await _store_pending_channel_message(mc, result.payload)
                continue

            logger.debug("Unexpected event type %s during CLI fetch, skipping", result.type)

        # Final grace check in case a delivery raced the deadline.
        if response_future.done():
            return response_future.result()
        logger.warning(
            "No CLI response from contact %s within %.1fs", target_pubkey_prefix, timeout
        )
        return None
    finally:
        subscription.unsubscribe()


async def _attempt_server_login(
    mc,
    contact: Contact,
    password: str,
    *,
    contact_label: str,
    response_timeout: float,
    on_send_error: "Callable[[Event], None] | None" = None,
) -> RepeaterLoginResponse:
    """Send one login and wait for the reply.

    ``on_send_error`` gets the radio's answer when it did not accept the login.

    Subscriptions are per-attempt because the resolving future can only be
    settled once — a retry needs a fresh pair.
    """
    pubkey_prefix = contact.public_key[:12].lower()
    loop = asyncio.get_running_loop()
    login_future = loop.create_future()

    def _resolve_login(
        event_type: EventType,
        message: str | None = None,
        role: ServerLoginRole = "unknown",
    ) -> None:
        if login_future.done():
            return
        login_future.set_result(
            RepeaterLoginResponse(
                status="ok" if event_type == EventType.LOGIN_SUCCESS else "error",
                authenticated=event_type == EventType.LOGIN_SUCCESS,
                message=message,
                role=role,
            )
        )

    success_subscription = mc.subscribe(
        EventType.LOGIN_SUCCESS,
        lambda event: _resolve_login(
            EventType.LOGIN_SUCCESS,
            role=server_login_role(getattr(event, "payload", None)),
        ),
        attribute_filters={"pubkey_prefix": pubkey_prefix},
    )
    failed_subscription = mc.subscribe(
        EventType.LOGIN_FAILED,
        lambda _event: _resolve_login(
            EventType.LOGIN_FAILED,
            _login_rejected_message(contact_label),
        ),
        attribute_filters={"pubkey_prefix": pubkey_prefix},
    )

    try:
        logger.info("Sending login to %s %s", contact_label, contact.public_key[:12])
        with secret_scope(password):
            login_result = await mc.commands.send_login(contact.public_key, password)

        if login_result.type == EventType.ERROR:
            if on_send_error is not None:
                on_send_error(login_result)
            return RepeaterLoginResponse(
                status="error",
                authenticated=False,
                message=f"{_login_send_failed_message(contact_label)} ({login_result.payload})",
            )

        try:
            return await asyncio.wait_for(login_future, timeout=response_timeout)
        except TimeoutError:
            logger.warning(
                "No login response from %s %s within %.1fs",
                contact_label,
                contact.public_key[:12],
                response_timeout,
            )
            return RepeaterLoginResponse(
                status="timeout",
                authenticated=False,
                message=_login_timeout_message(contact_label),
            )
    finally:
        success_subscription.unsubscribe()
        failed_subscription.unsubscribe()


async def prepare_authenticated_contact_connection(
    mc,
    contact: Contact,
    password: str,
    *,
    label: str | None = None,
    response_timeout: float = SERVER_LOGIN_RESPONSE_TIMEOUT_SECONDS,
) -> RepeaterLoginResponse:
    """Log in to a server-capable contact and remember the role it granted.

    The role feeds ``server_cli_refused`` (see ``batch_cli_fetch``).
    """
    response = await _login_with_flood_retry(
        mc, contact, password, label=label, response_timeout=response_timeout
    )
    _record_login_outcome(contact.public_key, response)
    if response.authenticated:
        # A login the user asked for opens a new session: the cooldown belonged to the old one.
        _session_renewals.pop(contact.public_key.lower(), None)
    return response


async def _login_with_flood_retry(
    mc,
    contact: Contact,
    password: str,
    *,
    label: str | None,
    response_timeout: float,
) -> RepeaterLoginResponse:
    """Prepare connection to a server-capable contact by adding it to the radio and logging in.

    A login that draws no reply at all may mean the stored direct route has gone
    stale, so it escalates to one flood retry — mirroring the DM send path, which
    already resets the path before its final attempt. This is deliberately more
    than the reference clients do: firmware ``sendLogin`` and ``send_login_sync``
    are both single-shot, and firmware only clears a stale path when the *host*
    asks it to (``CMD_RESET_PATH``). Escalating is still the right call because
    the server side treats an inbound flood as its cue to relearn the return path
    (``simple_repeater``/``simple_room_server``: ``if (is_flood)
    client->out_path_len = OUT_PATH_UNKNOWN``), so a flood login is exactly what
    repairs a broken route in both directions.

    Escalation is bounded to a single extra attempt and only fires when:
      - the first attempt timed out. An explicit ``LOGIN_FAILED`` means the
        server heard us and refused, so the route is fine and retrying would
        just hammer it with bad credentials. A send error is a local radio
        problem that a different route will not fix.
      - the first attempt actually used a route. If the contact was already on
        flood, the retry would be byte-identical for no gain.

    ``reset_path`` clears the route on the radio only; the stored contact route
    is left alone, so the next ``add_contact`` re-stages it. That matches the DM
    retry and keeps a single bad login from discarding a route that may be fine.
    """
    contact_label = label or get_server_contact_label(contact)

    try:
        logger.info("Adding %s %s to radio", contact_label, contact.public_key[:12])
        await ensure_on_radio(mc, contact)

        response = await _attempt_server_login(
            mc,
            contact,
            password,
            contact_label=contact_label,
            response_timeout=response_timeout,
        )
        if response.status != "timeout":
            return response

        if contact.effective_route_source == "flood":
            logger.debug(
                "Login to %s %s timed out on flood; no route to escalate from",
                contact_label,
                contact.public_key[:12],
            )
            return response

        logger.info(
            "Login to %s %s timed out on the %s route; resetting path and retrying as flood",
            contact_label,
            contact.public_key[:12],
            contact.effective_route_source,
        )
        reset_result = await mc.commands.reset_path(contact.public_key)
        if reset_result is None:
            logger.warning(
                "No response from radio for reset_path to %s before flood login retry",
                contact.public_key[:12],
            )
            return response
        if reset_result.type == EventType.ERROR:
            logger.warning(
                "Failed to reset path before flood login retry to %s: %s",
                contact.public_key[:12],
                reset_result.payload,
            )
            return response

        # Deliberately no ensure_on_radio here — re-adding the contact would
        # restore the very route we just cleared, and the retry would go direct.
        flood_response = await _attempt_server_login(
            mc,
            contact,
            password,
            contact_label=contact_label,
            response_timeout=response_timeout,
        )
        if flood_response.status == "timeout":
            return RepeaterLoginResponse(
                status="timeout",
                authenticated=False,
                message=_login_flood_retry_timeout_message(contact_label),
            )
        return flood_response
    except HTTPException as exc:
        logger.warning(
            "%s login setup failed for %s: %s",
            contact_label.capitalize(),
            contact.public_key[:12],
            exc.detail,
        )
        return RepeaterLoginResponse(
            status="error",
            authenticated=False,
            message=f"{_login_send_failed_message(contact_label)} ({exc.detail})",
        )


async def _send_cli_and_wait(mc, contact: Contact, cmd: str) -> "tuple[bool, Event | None]":
    """Send one CLI command and wait for its reply: ``(sent, reply)``."""
    # Clear any stale buffered CLI response from a prior command so it
    # cannot be pulled and mis-attributed to this one.
    await _flush_pending_messages(mc)

    shown = cli_command_for_log(cmd)
    with secret_scope(*cli_command_hidden_values(cmd)):
        send_result = await mc.commands.send_cmd(_send_cmd_destination(contact), cmd)
        if send_result.type == EventType.ERROR:
            logger.debug("Command '%s' send error: %s", shown, send_result.payload)
            return False, None
        return True, await fetch_contact_cli_response(mc, contact.public_key[:12], timeout=10.0)


async def _renew_repeater_session(mc, contact: Contact) -> tuple[ServerLoginRole | None, Contact]:
    """Log in again with the access the repeater's ACL already holds, by flood.

    A dashboard resumed from the browser sends no login, so nothing had checked the
    session a CLI command relies on. A command can go unanswered while the binary
    requests still work, because the repeater firmware (``simple_repeater``):

    - drops a text command from a client that is not admin, without a reply;
    - answers a flooded request along the flood, but sends a CLI reply down the
      return route it stored for this client, which only a flood login (or a path
      return from us) replaces.

    An empty password never changes the role of an existing ACL entry, the reply only
    states it; a radio without an entry can at most get guest access. Hence no
    password is needed here, and none is kept. It does not help when
    the replay guard refuses our commands (radio clock behind an earlier command);
    nothing short of the clock catching up, or a repeater restart, does.

    Returns the role granted (``None``: no reply, and the role known so far is kept)
    and the contact to use for the rest of the batch. Must run inside a
    ``radio_operation``.
    """
    await ensure_on_radio(mc, contact)
    reset = await mc.commands.reset_path(contact.public_key)
    reset_ok = reset is not None and reset.type != EventType.ERROR
    if not reset_ok:
        logger.debug("Could not reset the path to %s before renewing", contact.public_key[:12])

    key = contact.public_key.lower()

    def _lift_cooldown(error: "Event") -> None:
        # Refused by our own radio: nothing went on air. Without any answer from it
        # (the library's "no_event_received") the login may have been sent.
        if (error.payload or {}).get("reason") != "no_event_received":
            _session_renewals.pop(key, None)

    # The cooldown starts here: a failure before this line sent nothing.
    _session_renewals[key] = (_renewal_clock(), False)
    response = await _attempt_server_login(
        mc,
        contact,
        "",
        contact_label=get_server_contact_label(contact),
        response_timeout=SERVER_LOGIN_RESPONSE_TIMEOUT_SECONDS,
        on_send_error=_lift_cooldown,
    )
    if not response.authenticated:
        return None, contact
    _record_login_outcome(contact.public_key, response)
    return response.role, await _contact_on_learnt_route(mc, contact) if reset_ok else contact


async def _contact_on_learnt_route(mc, contact: Contact) -> Contact:
    """The contact on the route its flood login just taught the radio.

    ``ensure_on_radio`` writes the stored route back before every command, so a dead
    one would undo the repair. The RF path packet refreshes the stored route only when
    the radio's private key is available, and the PATH_UPDATE push carries no path:
    read the route from the radio and store it. Without one, flood. A route override is
    left untouched in the database and ignored for the rest of this batch only, as the
    flood retry of a login does.
    """
    learnt = await mc.commands.get_contact_by_key(bytes.fromhex(contact.public_key))
    payload = learnt.payload if learnt is not None else None
    path, path_len, hash_mode = "", -1, -1
    if (
        learnt is not None
        and learnt.type == EventType.NEXT_CONTACT
        and isinstance(payload, dict)
        and payload.get("out_path_len", -1) >= 0
    ):
        path = payload.get("out_path", "")
        path_len = payload["out_path_len"]
        hash_mode = payload.get("out_path_hash_mode", 0)
        await ContactRepository.update_direct_path(contact.public_key, path, path_len, hash_mode)
    return Contact(
        public_key=contact.public_key,
        name=contact.name,
        type=contact.type,
        flags=contact.flags,
        direct_path=path,
        direct_path_len=path_len,
        direct_path_hash_mode=hash_mode,
        lat=contact.lat,
        lon=contact.lon,
        last_advert=contact.last_advert,
    )


async def _run_cli_command(
    operation_name: str, contact: Contact, cmd: str
) -> "tuple[bool, Event | None]":
    """One command under its own hold of the radio lock: ``(sent, reply)``."""
    async with radio_manager.radio_operation(
        operation_name,
        pause_polling=True,
        suspend_auto_fetch=True,
    ) as mc:
        # Re-ensure contact is loaded each time; another operation may have
        # evicted it while we didn't hold the lock.
        await ensure_on_radio(mc, contact)
        await asyncio.sleep(1.0)  # settle after add_contact
        return await _send_cli_and_wait(mc, contact, cmd)


async def batch_cli_fetch(
    contact: Contact,
    operation_name: str,
    commands: list[tuple[str, str]],
) -> dict[str, str | None]:
    """Send a batch of CLI commands to a server-capable contact and collect responses.

    Each command acquires and releases the radio lock independently so that
    other operations (sends, syncs) can slip in between commands.

    When the last confirmed login on this contact granted a non-admin role, the
    firmware would drop every command without a reply, so nothing is sent and
    every field reads ``None`` at once, as it would after each 10 s timeout.

    When a repeater leaves the first command unanswered, the session is renewed
    (``_renew_repeater_session``) and that command sent again, each step under its own
    hold of the lock. At most one renewal per repeater and per
    ``SESSION_RENEWAL_COOLDOWN_SECONDS``, shared by every pane and user. While the last
    renewal did not bring the replies back, a batch stops at its first silence. Every
    command passed here must be safe to send twice (reads only). Rooms are left alone:
    their login also restarts the delivery of posts.
    """
    results: dict[str, str | None] = {field: None for _, field in commands}
    key = contact.public_key.lower()
    answered = False

    for index, (cmd, field) in enumerate(commands):
        # Checked each time: a renewal, here or for another pane, can reveal the role.
        if server_cli_refused(key):
            logger.info(
                "Skipping %s for %s: the last login granted %s access, which runs no CLI",
                operation_name,
                key[:12],
                server_session_role(key),
            )
            break
        if index > 0:
            # Yield briefly so queued operations can acquire the lock.
            await asyncio.sleep(0.25)

        sent, response_event = await _run_cli_command(operation_name, contact, cmd)
        if not sent:
            continue

        if response_event is None and not answered and contact.type == CONTACT_TYPE_REPEATER:
            role: ServerLoginRole | None = None
            if _session_renewal_due(key):
                async with radio_manager.radio_operation(
                    operation_name, pause_polling=True, suspend_auto_fetch=True
                ) as mc:
                    # Another pane may have renewed while this one waited for the lock.
                    if _session_renewal_due(key):
                        role, contact = await _renew_repeater_session(mc, contact)
                        logger.info(
                            "No reply to '%s' from %s; session renewed, access: %s",
                            cli_command_for_log(cmd),
                            key[:12],
                            role or "no reply",
                        )
            if role is not None and role not in _NON_ADMIN_ROLES:
                await asyncio.sleep(0.25)
                _, response_event = await _run_cli_command(operation_name, contact, cmd)
            if response_event is None and not _last_renewal_worked(key):
                logger.warning(
                    "No response for command '%s' (%s), batch stopped",
                    cli_command_for_log(cmd),
                    field,
                )
                break

        if response_event is not None:
            answered = True
            _note_cli_outcome(key, answered=True)
            results[field] = extract_response_text(response_event)
        else:
            logger.warning("No response for command '%s' (%s)", cli_command_for_log(cmd), field)

    if not answered:
        _note_cli_outcome(key, answered=False)
    return results


def require_cli_answer(contact: Contact, results: dict[str, str | None]) -> None:
    """Raise when a repeater answered none of a batch.

    Without this a silent repeater read as a successful fetch of empty values, which
    also replaced the last known ones in the pane cache.
    """
    if any(value is not None for value in results.values()):
        return
    if server_cli_refused(contact.public_key):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "repeater_admin_required",
                "message": "The repeater runs commands for an administrator login only.",
                "params": {"role": server_session_role(contact.public_key)},
            },
        )
    raise HTTPException(
        status_code=422,
        detail={
            "code": "repeater_cli_no_reply",
            "message": "The repeater did not answer the commands.",
        },
    )


class _RepeaterBinaryReqType(Enum):
    """Binary request types not (yet) wrapped by the installed meshcore library.

    ``REQ_TYPE_GET_OWNER_INFO`` (0x07) was added at repeater ``FIRMWARE_VER_LEVEL >= 2``.
    The firmware serves it from ``handleRequest`` with no admin gate, so any
    logged-in client — including a guest — can fetch it, unlike the CLI
    ``get owner.info`` / ``ver`` path which the firmware only routes for admins.

    ``LG_STATS`` (0xA0) is the hourly statistics request of LoomGuard repeaters
    (``app/services/lg_stats.py``); official repeaters never answer it.
    """

    OWNER_INFO = 0x07
    LG_STATS = 0xA0


def _parse_owner_info_payload(data_hex: str) -> dict[str, str | None] | None:
    """Parse a REQ_TYPE_GET_OWNER_INFO (0x07) binary response payload.

    The repeater replies with ``"{firmware}\\n{name}\\n{owner_info}"`` (the 4-byte
    request tag is already stripped by the library's frame parser, so
    ``payload["data"]`` starts at the firmware string). ``owner_info`` may itself
    contain newlines, so only the first two separators are split.
    """
    if not data_hex:
        return None
    try:
        raw = bytes.fromhex(data_hex)
    except ValueError:
        return None
    text = raw.decode("utf-8", "ignore").strip("\x00")
    if not text.strip():
        return None
    parts = text.split("\n", 2)
    firmware = parts[0].strip() if len(parts) > 0 else ""
    name = parts[1].strip() if len(parts) > 1 else ""
    owner = parts[2].strip() if len(parts) > 2 else ""
    return {
        "firmware_version": firmware or None,
        "name": name or None,
        "owner_info": owner or None,
    }


async def fetch_repeater_owner_info_binary(
    contact: Contact,
    *,
    operation_name: str = "repeater_owner_info_binary",
    timeout: float = 10.0,
    min_timeout: float = 5.0,
) -> dict[str, str | None] | None:
    """Fetch firmware/name/owner via the guest-accessible binary request (0x07).

    This is the path Liam and other apps use to show owner info + firmware for a
    guest: a binary ``REQ_TYPE_GET_OWNER_INFO`` request rather than an admin-only
    CLI command. Returns ``None`` when the repeater does not answer — older
    firmware (level < 2), not logged in, or out of range — so callers can fall
    back or leave the fields blank. See issue #306.
    """
    async with radio_manager.radio_operation(
        operation_name, pause_polling=True, suspend_auto_fetch=True
    ) as mc:
        # Ensure contact is on radio for reply routing.
        await ensure_on_radio(mc, contact)
        await asyncio.sleep(1.0)  # settle after add_contact

        send_result = await mc.commands.send_binary_req(
            contact.public_key,
            _RepeaterBinaryReqType.OWNER_INFO,
            timeout=timeout,
            min_timeout=min_timeout,
        )
        if send_result.type == EventType.ERROR:
            logger.debug("owner-info binary req send error: %s", send_result.payload)
            return None

        expected_ack = send_result.payload.get("expected_ack")
        if expected_ack is None:
            logger.debug("owner-info binary req missing expected_ack: %s", send_result.payload)
            return None
        exp_tag = expected_ack.hex()

        wait_timeout = (
            timeout if timeout > 0 else send_result.payload.get("suggested_timeout", 4000) / 800
        )
        wait_timeout = max(wait_timeout, min_timeout)

        response = await mc.wait_for_event(
            EventType.BINARY_RESPONSE,
            attribute_filters={"tag": exp_tag},
            timeout=wait_timeout,
        )
        if response is None:
            logger.info(
                "No owner-info binary response from %s within %.1fs",
                contact.public_key[:12],
                wait_timeout,
            )
            return None

    return _parse_owner_info_payload(response.payload.get("data", ""))


async def send_contact_cli_command(
    contact: Contact,
    command: str,
    *,
    operation_name: str,
) -> CommandResponse:
    """Send a CLI command to a server-capable contact and return the text response.

    The command may set or read a password: the log shows what ``cli_command_for_log`` allows,
    and never the answer, which may be the late one of an earlier command.
    """
    shown = cli_command_for_log(command)
    with secret_scope(*cli_command_hidden_values(command)):
        return await _send_contact_cli_command(
            contact, command, shown=shown, operation_name=operation_name
        )


async def _send_contact_cli_command(
    contact: Contact, command: str, *, shown: str, operation_name: str
) -> CommandResponse:
    label = get_server_contact_label(contact)

    async with radio_manager.radio_operation(
        operation_name,
        pause_polling=True,
        suspend_auto_fetch=True,
    ) as mc:
        logger.info("Adding %s %s to radio", label, contact.public_key[:12])
        await ensure_on_radio(mc, contact)
        await asyncio.sleep(1.0)

        # Clear any stale buffered CLI response from a prior command so it
        # cannot be pulled and mis-attributed to this one.
        await _flush_pending_messages(mc)

        logger.info("Sending command to %s %s: %s", label, contact.public_key[:12], shown)
        send_result = await mc.commands.send_cmd(_send_cmd_destination(contact), command)

        if send_result.type == EventType.ERROR:
            raise HTTPException(
                status_code=422, detail=f"Failed to send command: {send_result.payload}"
            )

        response_event = await fetch_contact_cli_response(mc, contact.public_key[:12])

        if response_event is None:
            logger.warning(
                "No response from %s %s for command: %s",
                label,
                contact.public_key[:12],
                shown,
            )
            return CommandResponse(
                command=command,
                response="(no response - command may have been processed)",
            )

        response_text = extract_response_text(response_event)
        sender_timestamp = response_event.payload.get(
            "sender_timestamp",
            response_event.payload.get("timestamp"),
        )
        logger.info(
            "Received response from %s %s to command: %s",
            label,
            contact.public_key[:12],
            shown,
        )

        return CommandResponse(
            command=command,
            response=response_text,
            sender_timestamp=sender_timestamp,
        )
