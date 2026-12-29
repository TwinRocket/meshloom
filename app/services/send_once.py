"""One transmission per ``Idempotency-Key`` on ``POST /api/messages/direct`` and ``/channel``.

A client that loses the answer of a send cannot know whether the message left. It repeats the
request with the same key (optional header, ``KEY_PATTERN``) and gets the first result, with
``Idempotency-Replayed: true``, without a second transmission. Contract:
``docs/dev/device-pairing.md``, "Sending once".

- **Scope.** The key belongs to the account, not to the token: a phone paired again with the
  same account may still repeat a send. The two routes share the keys. The same key with another
  request is 409 ``idempotency_key_reused``.
- **Written before the radio is asked.** ``send_keys`` (``app/repository/send_keys.py``) holds
  the key before anything is transmitted, so it survives a restart. The send runs in its own
  task: a client that hangs up does not stop it, and repeats received meanwhile wait for it.
- **What ends a key.** ``on_transmit`` is called just before the radio gets the send command. An
  error before it frees the key: nothing was transmitted, and a repeat really sends. After it,
  the key stays whatever happens: the message, or the refusal the first request got, is given
  again. A send cut short (a crash, a stop, an unexpected error) has no known outcome: 409
  ``send_outcome_unknown``, never a transmission.
- **Window.** ``WINDOW_S`` by the server's clock, then the key is forgotten and the same request
  sends again (also after a clock jump: ``app/repository/send_keys.py``). At most ``MAX_KEYS`` per account; past it a new key is refused (429
  ``idempotency_limit``) rather than an older one forgotten early.
- **No text is kept**: the hash of the request and the id of the message. The answer of a repeat
  is that message as it is now (its acknowledgements may have grown); 410
  ``idempotency_message_deleted`` once it was deleted.

A request without the header is handled as before, and never reaches this module.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Header, HTTPException, Request, Response
from pydantic import BaseModel

from app.auth.principal import get_principal
from app.background_tasks import spawn
from app.models import Message
from app.repository import ChannelRepository, MessageRepository
from app.repository.send_keys import SendKey, SendKeyLimitError, SendKeyRepository

logger = logging.getLogger(__name__)

KEY_HEADER = "Idempotency-Key"
REPLAYED_HEADER = "Idempotency-Replayed"
KEY_PATTERN = r"^[A-Za-z0-9_-]{16,64}$"
WINDOW_S = 24 * 3600
MAX_KEYS = 2000

OnTransmit = Callable[[], None]
Send = Callable[[OnTransmit], Awaitable[Message]]
Slot = tuple[int, str]

_MESSAGES = {
    "idempotency_key_reused": "This Idempotency-Key was already used for another request",
    "idempotency_limit": "Too many Idempotency-Keys in use for this account",
    "idempotency_message_deleted": "This message was sent, then deleted",
    "send_outcome_unknown": "This message may or may not have been sent. It was not sent again.",
}


def _error(status: int, code: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": _MESSAGES[code]})


def _limit_error(retry_after: int) -> HTTPException:
    error = _error(429, "idempotency_limit")
    error.detail["params"] = {"max": MAX_KEYS, "retry_after": retry_after}  # type: ignore[index]
    error.headers = {"Retry-After": str(retry_after)}
    return error


@dataclass(frozen=True)
class _Outcome:
    """How a send ended. An error is carried, not raised: it is an answer, not a failed task."""

    message: Message | None = None
    error: Exception | None = None
    replayed: bool = False
    # The key holds this result. False when the key was freed: the requests that waited for the
    # attempt then get its error, but no first result is being given again.
    kept: bool = False


@dataclass(frozen=True)
class _Running:
    request_sha256: str
    task: asyncio.Task[_Outcome]


# The sends in progress. Taken without an ``await`` between the look-up and the write.
_running: dict[Slot, _Running] = {}


def _digest(route: str, key: str, body: BaseModel) -> str:
    # Without the fields left at their default: a later version that adds an optional field still
    # recognises the requests hashed before it.
    request = body.model_dump(mode="json", exclude_defaults=True)
    text = json.dumps([route, key, request], sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def _replay(stored: SendKey, digest: str) -> _Outcome:
    if not hmac.compare_digest(stored.request_sha256, digest):
        return _Outcome(error=_error(409, "idempotency_key_reused"))
    if stored.error is not None:
        refusal = json.loads(stored.error)
        return _Outcome(
            error=HTTPException(status_code=refusal["status"], detail=refusal["detail"]),
            replayed=True,
        )
    if stored.message_id is None:
        return _Outcome(error=_error(409, "send_outcome_unknown"))
    message = await MessageRepository.get_by_id(stored.message_id)
    if message is None:
        return _Outcome(error=_error(410, "idempotency_message_deleted"))
    if message.type == "CHAN":
        channel = await ChannelRepository.get_by_key(message.conversation_key)
        message.channel_name = channel.name if channel is not None else None
    return _Outcome(message=message, replayed=True)


async def _quietly(write: Awaitable[None]) -> None:
    """The row keeps "outcome unknown" when this fails, which never sends twice."""
    try:
        await write
    except Exception:
        logger.exception("Could not record how a send ended")


async def _first(slot: Slot, digest: str, send: Send) -> _Outcome:
    """Take the key and send, or give what the key already holds."""
    try:
        stored = await SendKeyRepository.claim(
            *slot, digest, now=int(time.time()), window=WINDOW_S, max_keys=MAX_KEYS
        )
    except SendKeyLimitError as limit:
        return _Outcome(error=_limit_error(limit.retry_after))
    if stored is not None:
        return await _replay(stored, digest)

    transmitting = False

    def on_transmit() -> None:
        nonlocal transmitting
        transmitting = True

    try:
        message = await send(on_transmit)
    except BaseException as exc:
        if not transmitting:
            await _quietly(SendKeyRepository.release(*slot))
        elif isinstance(exc, HTTPException):
            refusal = json.dumps({"status": exc.status_code, "detail": exc.detail})
            await _quietly(SendKeyRepository.settle(*slot, error=refusal))
        if isinstance(exc, Exception):
            return _Outcome(error=exc, kept=transmitting)
        raise
    await _quietly(SendKeyRepository.settle(*slot, message_id=message.id))
    return _Outcome(message=message, kept=True)


class SendOnce:
    """The key of one request (the ``send_once`` dependency)."""

    def __init__(self, user_id: int, key: str, response: Response) -> None:
        self._slot: Slot = (user_id, key)
        self._response = response

    async def run(self, route: str, body: BaseModel, send: Send) -> Message:
        """``send``'s message, or the first result of this key. ``send`` calls its argument
        just before it asks the radio to transmit."""
        slot = self._slot
        digest = _digest(route, slot[1], body)
        running = _running.get(slot)
        repeated = running is not None
        if running is None:
            task = spawn(_first(slot, digest, send), name="send-once")
            running = _running[slot] = _Running(digest, task)
            task.add_done_callback(lambda _task: _running.pop(slot, None))
        elif not hmac.compare_digest(running.request_sha256, digest):
            raise _error(409, "idempotency_key_reused")
        # Shielded: a client that hangs up never stops a send, nor the others waiting for it.
        outcome = await asyncio.shield(running.task)
        replayed = outcome.replayed or (repeated and outcome.kept)
        if outcome.error is not None:
            if replayed and isinstance(outcome.error, HTTPException):
                raise HTTPException(
                    status_code=outcome.error.status_code,
                    detail=outcome.error.detail,
                    headers={**(outcome.error.headers or {}), REPLAYED_HEADER: "true"},
                )
            raise outcome.error
        assert outcome.message is not None
        if replayed:
            self._response.headers[REPLAYED_HEADER] = "true"
        return outcome.message


def send_once(
    request: Request,
    response: Response,
    idempotency_key: Annotated[
        str | None,
        Header(
            alias=KEY_HEADER,
            pattern=KEY_PATTERN,
            description=(
                "Optional, 16 to 64 of A-Z a-z 0-9 _ -, random (a UUID), one per message. For 24"
                " hours the same key with the same request returns the first result, with"
                " `Idempotency-Replayed: true`, without a second transmission. 409"
                " `idempotency_key_reused` with another request, 409 `send_outcome_unknown` when"
                " the first send was cut short, 410 `idempotency_message_deleted`, 429"
                " `idempotency_limit`."
            ),
        ),
    ] = None,
) -> SendOnce | None:
    """The request's ``Idempotency-Key``, None without one."""
    principal = get_principal(request)
    if idempotency_key is None or principal is None:
        return None
    return SendOnce(principal.user_id, idempotency_key, response)


async def purge_send_keys() -> int:
    """Forget the keys past their window (hourly housekeeping)."""
    return await SendKeyRepository.purge(now=int(time.time()), window=WINDOW_S)
