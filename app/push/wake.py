"""Wakes of paired phones: a signed request without content, so a closed phone app reads its base.

``docs/dev/wake.md`` has the whole picture; the relay side is the wake relay part of the
Community API contract. A phone paired with this instance registers at the wake relay
(``wake.meshloom.link``) with a credential this instance signs, then gives the instance the
address it got. The instance posts nothing but a VAPID signature to that address, the relay
wakes the phone, and the phone reads its base with its own device token.

- **What may leave.** Nothing while no phone registered (no row, no request), while Community
  is off or waiting for a position, or while the administrator turned wakes off
  (``app_settings.wake_enabled``, on by default). Checked again before each request
  (``_attempt``, ``_tell_relay``), and every request goes through ``app/push/send.py`` to
  ``WAKE_HOST`` only. Turning wakes off still sends one ``DELETE`` per phone.
- **Members only.** The relay takes a registration only with a Community attestation of the
  wake key (``community_attestation``, audience ``wake``). No exemption on this side either:
  no attestation, no credential.
- **Who is woken.** ``dispatch`` runs behind the Web Push channel: the notification rules, the
  account's own rules, mutes, pauses, quiet hours and limits already decided. The automatic pause
  of that channel, about browsers that fail, does not hold wakes (``Dispatcher._phones_only``). Only messages (and
  the summaries that count some) wake a phone, since that is what it reads. The token's scopes, narrowed
  by its owner's current role, decide the rest: ``read``, and ``read_private`` for a direct
  message.
- **One pending wake per phone** (``PhoneSchedule``). Wakes are at least ``GAP_S`` apart, ``BURST``
  in a row then one every ``REFILL_S``: messages arriving meanwhile join the pending wake, none
  is lost. While a WebSocket of the token is open the wake waits: a frame from the phone after
  the message drops it, a close sends it at once, ``SOCKET_GRACE_S`` sends it anyway (a
  suspended phone can leave its socket open).
- **Answers** (``WakeAnswer``). 201 is done. ``wake_key_mismatch`` and ``wake_gone`` delete the
  subscription, only if it still holds the address that was called. Anything else keeps it and
  the wake: ``Retry-After``, else a back-off up to ``BACKOFF_MAX_S``. No failure count.
- **End of a subscription.** Its expiry, its token's end, wakes turned off, or the phone's
  request; the relay is told when it can be (best effort, one try).

Schedules live in memory: a restart loses the pending wakes, and the next message wakes the
phone. Never log an address, a credential or an attestation.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import logging
import re
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException

from app.auth.permissions import token_permissions
from app.background_tasks import spawn
from app.net.egress_guard import EgressBlocked
from app.notifications.user_rules import PushAudience, is_message_payload
from app.push.send import WAKE_ORIGIN, WakeAnswer, delete_wake_address, send_wake
from app.push.vapid import get_vapid_private_key, get_vapid_public_key
from app.repository.settings import AppSettingsRepository
from app.repository.wake_subscriptions import (
    WakeSubscription,
    WakeSubscriptionRepository,
    WakeTarget,
)
from app.websocket import ws_manager

logger = logging.getLogger(__name__)

# Limits of the contract, per phone.
GAP_S = 10.0
BURST = 20
REFILL_S = 180.0
SOCKET_GRACE_S = 60.0
BACKOFF_MIN_S = 60.0
BACKOFF_MAX_S = 3600.0
# The relay's longest Retry-After is the time to the next UTC day.
RETRY_AFTER_MAX_S = 86400.0
# One request, both address families included.
REQUEST_TIMEOUT_S = 30.0
# Threads of the shared notification pool (four) that wakes may hold at once.
MAX_CONCURRENT_REQUESTS = 2
# Requests of one token per minute, for each of the two routes that cost something elsewhere.
CREDENTIALS_PER_MINUTE = 5
REGISTRATIONS_PER_MINUTE = 10
_LIMITER_TOKENS_MAX = 1024
# A phone may report a refused attestation: at most one early renewal per this many seconds for
# the whole instance, so that no phone can spend the hourly budget of the others.
FORCED_RENEWAL_GAP_S = 3600.0

_CODE_RE = re.compile(r"[a-z_]{1,40}")
_VAPID_KEY_RE = re.compile(r"[A-Za-z0-9_-]{87}")

WAKE_ERRORS: dict[str, tuple[int, str]] = {
    "wake_disabled": (409, "Wakes are off on this Meshloom"),
    "wake_community_off": (409, "Wakes need Community: turn Community on first"),
    "wake_radio_not_heard": (409, "No other station heard this radio recently"),
    "wake_community_opted_out": (409, "This radio left Meshloom Community"),
    "wake_community_banned": (409, "Meshloom Community blocked this radio"),
    "rate_limited": (429, "Too many requests: try again later"),
    "wake_unavailable": (503, "Meshloom Community could not vouch for this radio: try later"),
}
_ATTESTATION_CODES = {
    "radio_not_heard": "wake_radio_not_heard",
    "opted_out": "wake_community_opted_out",
    "banned": "wake_community_banned",
}


class WakeError(HTTPException):
    """A coded refusal: ``detail = {code, message, params}``. Never a 401 or a 403: the phone
    would take it for the end of its token."""

    def __init__(self, code: str, *, retry_after: int | None = None) -> None:
        status, message = WAKE_ERRORS[code]
        if status == 409:
            retry_after = None  # a state to change, not a delay to wait
        params = {} if retry_after is None else {"retry_after": retry_after}
        super().__init__(
            status_code=status,
            detail={"code": code, "message": message, "params": params},
            headers=None if retry_after is None else {"Retry-After": str(retry_after)},
        )
        self.code = code


@dataclass
class PhoneSchedule:
    """When the pending wake of one phone may leave. Pure: the caller gives the time
    (monotonic seconds)."""

    # Arrival of the oldest message no wake covered yet, None when there is nothing to send.
    oldest: float | None = None
    last_frame: float = float("-inf")
    last_sent: float = float("-inf")
    allowance: float = float(BURST)
    allowance_at: float = float("-inf")
    blocked_until: float = float("-inf")
    failures: int = 0

    def message(self, now: float) -> None:
        if self.oldest is None:
            self.oldest = now

    def frame(self, now: float) -> None:
        """The phone is there and reading: it saw every message up to now."""
        self.last_frame = now
        self.oldest = None

    def _refill(self, now: float) -> None:
        if self.allowance_at != float("-inf"):
            gained = (now - self.allowance_at) / REFILL_S
            self.allowance = min(float(BURST), self.allowance + gained)
        self.allowance_at = now

    def ready_at(self, now: float, *, socket_open: bool) -> float:
        """When the pending wake may leave (``now`` or earlier: at once)."""
        assert self.oldest is not None
        self._refill(now)
        at = max(self.blocked_until, self.last_sent + GAP_S)
        if self.allowance < 1 - 1e-6:
            at = max(at, now + (1 - self.allowance) * REFILL_S)
        if socket_open:
            at = max(at, self.oldest + SOCKET_GRACE_S)
        return at

    def begin(self, now: float) -> float:
        """A wake leaves now: what arrives from here on needs another one. Returns the
        arrival time to give back to ``restore``."""
        assert self.oldest is not None
        self._refill(now)
        self.allowance = max(0.0, self.allowance - 1)
        self.last_sent = now
        oldest, self.oldest = self.oldest, None
        return oldest

    def accepted(self) -> None:
        self.failures, self.blocked_until = 0, float("-inf")

    def restore(self, oldest: float) -> None:
        """The wake did not go through: it is pending again, unless the phone showed up since."""
        if self.last_frame < self.last_sent:
            self.oldest = oldest

    def back_off(self, now: float, retry_after: int | None) -> float:
        """Wait before the next try. Returns the delay."""
        self.failures += 1
        if retry_after is not None:
            delay = min(max(float(retry_after), 1.0), RETRY_AFTER_MAX_S)
        else:
            delay = min(BACKOFF_MAX_S, BACKOFF_MIN_S * 2 ** min(self.failures - 1, 10))
        self.blocked_until = now + delay
        return delay

    def new_address(self) -> None:
        """What the relay said about the old address says nothing about this one."""
        self.failures, self.blocked_until = 0, float("-inf")

    def idle(self, now: float) -> bool:
        """Nothing pending and nothing worth remembering."""
        self._refill(now)
        return self.oldest is None and self.blocked_until <= now and self.allowance >= BURST


@dataclass
class _Phone:
    schedule: PhoneSchedule = field(default_factory=PhoneSchedule)
    # Set when something may change the time of the pending wake.
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[None] | None = None
    # Bumped by each registration: an answer about the previous address does not count.
    generation: int = 0
    # The last refusal logged at WARNING: a relay that is down says it once.
    logged: str | None = None


@dataclass(frozen=True)
class WakeCredential:
    relay: str
    credential: str
    attestation: str


def wakes(payload: Mapping[str, Any], target: WakeTarget) -> bool:
    """Whether a Web Push payload is worth waking ``target``: it tells of at least one message
    its token may read."""
    from app.notifications.dispatcher import GROUPED_EVENT
    from app.notifications.quiet_hours import DIGEST_EVENT

    granted = token_permissions(target.role, target.scopes)
    if "read" not in granted:
        return False
    private = "read_private" in granted
    if is_message_payload(payload):
        if payload.get("keyword") and target.role != "admin":
            return False  # a keyword rule is the administrators' (user_rules.INSTANCE_RULE_EVENTS)
        return private or payload.get("type") != "PRIV"
    event = payload.get("event")
    if event == GROUPED_EVENT:
        return bool(
            payload.get("private") or payload.get("channels") or (private and payload.get("dms"))
        )
    if event == DIGEST_EVENT:
        # ``count`` is every message, ``directs`` those of them that are direct.
        directs = 0 if private else int(payload.get("directs") or 0)
        return int(payload.get("count") or 0) > directs
    return False


async def _may_leave() -> bool:
    """Whether a request to the relay may leave: Community on and not waiting for a position."""
    from app.services.meshloom_community import community_active

    return await community_active()


class WakeManager:
    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        socket_open: Callable[[str], bool] | None = None,
    ) -> None:
        self._clock = clock
        self._socket_open = socket_open or ws_manager.has_token_socket
        self._phones: dict[str, _Phone] = {}
        self._slots: asyncio.Semaphore | None = None

    def _slot(self) -> asyncio.Semaphore:
        if self._slots is None:
            self._slots = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)
        return self._slots

    # -- what happens to a phone -------------------------------------------------

    async def dispatch(
        self,
        payload: Mapping[str, Any],
        audience: PushAudience | None = None,
    ) -> None:
        """Note a wake for every phone this Web Push delivery concerns. Sends nothing itself."""
        try:
            targets = await WakeSubscriptionRepository.targets(int(time.time()))
        except Exception:
            logger.debug("Wake: subscriptions unreadable", exc_info=True)
            return
        for target in targets:
            own = payload if audience is None else audience.payload_for(target.user_id)
            if own is not None and wakes(own, target):
                self.note_message(target.token_id)

    def note_message(self, token_id: str) -> None:
        phone = self._phones.setdefault(token_id, _Phone())
        phone.schedule.message(self._clock())
        if phone.task is None or phone.task.done():
            phone.task = spawn(self._run(token_id, phone), name="wake-phone")

    def note_frame(self, token_id: str) -> None:
        phone = self._phones.get(token_id)
        if phone is not None:
            phone.schedule.frame(self._clock())
            phone.changed.set()

    def note_socket_closed(self, token_id: str) -> None:
        phone = self._phones.get(token_id)
        if phone is not None:
            phone.changed.set()

    def note_registered(self, token_id: str) -> None:
        phone = self._phones.get(token_id)
        if phone is not None:
            phone.generation += 1
            phone.logged = None
            phone.schedule.new_address()
            phone.changed.set()

    def error(self) -> str | None:
        """Why the wakes of a phone do not go through now, None when none is refused."""
        return next(
            (p.logged for p in self._phones.values() if p.logged and p.schedule.failures), None
        )

    def forget(self, token_id: str) -> None:
        phone = self._phones.pop(token_id, None)
        if phone is not None:
            phone.changed.set()  # its task sees it is no longer the phone's, and ends

    def forget_all(self) -> None:
        for token_id in list(self._phones):
            self.forget(token_id)

    def prune(self) -> None:
        """Drop the schedules that hold nothing."""
        now = self._clock()
        for token_id, phone in list(self._phones.items()):
            if phone.schedule.idle(now) and (phone.task is None or phone.task.done()):
                del self._phones[token_id]

    # -- sending -----------------------------------------------------------------

    async def _run(self, token_id: str, phone: _Phone) -> None:
        """Until the phone has no pending wake (or was forgotten): wait for its time, send."""
        schedule = phone.schedule
        while self._phones.get(token_id) is phone and schedule.oldest is not None:
            phone.changed.clear()
            now = self._clock()
            wait = schedule.ready_at(now, socket_open=self._socket_open(token_id)) - now
            if wait > 0:
                await self._wait(phone, wait)
                continue
            async with self._slot():
                # Waiting for the slot may have changed everything.
                if self._phones.get(token_id) is phone and schedule.oldest is not None:
                    await self._attempt(token_id, phone)

    async def _wait(self, phone: _Phone, seconds: float) -> None:
        try:
            async with asyncio.timeout(seconds):
                await phone.changed.wait()
        except TimeoutError:
            pass

    async def _attempt(self, token_id: str, phone: _Phone) -> None:
        schedule = phone.schedule
        generation = phone.generation
        oldest = schedule.begin(self._clock())
        answer: WakeAnswer | None = None
        endpoint = ""
        try:
            targets = await WakeSubscriptionRepository.targets(int(time.time()), token_id)
            key = get_vapid_private_key()
            if not targets:
                if phone.generation == generation:
                    self.forget(token_id)
                return
            if not key or not await _may_leave():
                return  # nothing may leave: the wake is dropped, the subscription kept
            endpoint = targets[0].endpoint
            async with asyncio.timeout(REQUEST_TIMEOUT_S):
                answer = await send_wake(endpoint, key)
            reason = f"HTTP {answer.status} {_shown(answer.code)}"
        except EgressBlocked as exc:
            reason = exc.code
        except Exception as exc:
            reason = type(exc).__name__  # the type only: the text may name the address
        if answer is not None and answer.accepted:
            schedule.accepted()
            phone.logged = None
            return
        if (
            answer is not None
            and answer.gone
            and await WakeSubscriptionRepository.delete(token_id, endpoint) is not None
        ):
            logger.info("Wake: the relay dropped a phone (%s), subscription removed", reason)
            if phone.generation == generation:
                self.forget(token_id)
            return
        schedule.restore(oldest)
        if phone.generation != generation:
            return  # about the previous address: try the new one
        delay = schedule.back_off(self._clock(), answer.retry_after if answer else None)
        level = logging.DEBUG if phone.logged == reason else logging.WARNING
        phone.logged = reason
        logger.log(level, "Wake: not sent (%s), next try in %d s", reason, delay)

    # -- telling the relay ---------------------------------------------------------

    def tell_relay(self, endpoints: Iterable[str]) -> None:
        """Ask the relay to forget these addresses, in the background: one try each."""
        waiting = list(endpoints)
        if waiting:
            spawn(self._tell_relay(waiting), name="wake-forget")

    async def _tell_relay(self, endpoints: list[str]) -> None:
        for endpoint in endpoints:
            async with self._slot():
                if not await _may_leave():
                    return  # the relay drops them at their expiry, 30 days at most
                try:
                    async with asyncio.timeout(REQUEST_TIMEOUT_S):
                        answer = await delete_wake_address(endpoint)
                    logger.debug("Wake: address deletion answered HTTP %d", answer.status)
                except Exception as exc:
                    logger.debug("Wake: address deletion failed (%s)", type(exc).__name__)


def _shown(code: str | None) -> str:
    return code if code is not None and _CODE_RE.fullmatch(code) else "-"


wake_manager = WakeManager()


# ---------------------------------------------------------------- the routes' side


class _PerTokenLimiter:
    """``limit`` calls per minute and token."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._calls: OrderedDict[str, deque[float]] = OrderedDict()

    def take(self, token_id: str) -> None:
        now = time.monotonic()
        calls = self._calls.setdefault(token_id, deque())
        self._calls.move_to_end(token_id)
        while len(self._calls) > _LIMITER_TOKENS_MAX:
            self._calls.popitem(last=False)
        while calls and now - calls[0] >= 60:
            calls.popleft()
        if len(calls) >= self._limit:
            raise WakeError("rate_limited", retry_after=max(1, round(60 - (now - calls[0]))))
        calls.append(now)

    def clear(self) -> None:
        self._calls.clear()


_credentials = _PerTokenLimiter(CREDENTIALS_PER_MINUTE)
_registrations = _PerTokenLimiter(REGISTRATIONS_PER_MINUTE)
_last_forced_renewal = float("-inf")


def reset_wake_for_tests() -> None:
    global _last_forced_renewal
    _last_forced_renewal = float("-inf")
    wake_manager.forget_all()
    wake_manager._slots = None
    _credentials.clear()
    _registrations.clear()


async def wakes_enabled() -> bool:
    return (await AppSettingsRepository.get()).wake_enabled


def _usable_vapid_public_key() -> str | None:
    """The VAPID public key when it has the form the relay takes (65 bytes, first byte 04)."""
    key = get_vapid_public_key()
    if not _VAPID_KEY_RE.fullmatch(key):
        return None
    try:
        raw = base64.urlsafe_b64decode(key + "=")
    except (ValueError, binascii.Error):
        return None
    return key if len(raw) == 65 and raw[0] == 4 else None


async def _attestation(refused: str | None) -> str:
    """The attestation to hand out; ``refused`` is the one the relay just refused to a phone."""
    global _last_forced_renewal
    from app.services.community_attestation import (
        AUDIENCE_WAKE,
        attestation_for,
        renew_after_rejection,
    )

    current = await attestation_for(AUDIENCE_WAKE)
    now = time.monotonic()
    if refused != current or now - _last_forced_renewal < FORCED_RENEWAL_GAP_S:
        return current
    _last_forced_renewal = now
    return await renew_after_rejection(AUDIENCE_WAKE, refused)


async def issue_credential(token_id: str, refused_attestation: str | None = None) -> WakeCredential:
    """What a phone needs to register at the relay: a credential signed by the wake key, and
    the Community attestation of that key. Raises ``WakeError``."""
    from app.services.community_attestation import AttestationUnavailable
    from app.services.instance_identity import mint_wake_jwt
    from app.services.meshloom_community import community_enabled

    _credentials.take(token_id)
    if not await wakes_enabled():
        raise WakeError("wake_disabled")
    if not await community_enabled():
        raise WakeError("wake_community_off")
    vapid_public_key = _usable_vapid_public_key()
    if vapid_public_key is None or not get_vapid_private_key():
        logger.warning("Wake: no usable VAPID key, no credential")
        raise WakeError("wake_unavailable")
    try:
        attestation = await _attestation(refused_attestation)
    except AttestationUnavailable as exc:
        code = "rate_limited" if exc.rate_limited else _ATTESTATION_CODES.get(exc.reason)
        raise WakeError(code or "wake_unavailable", retry_after=exc.retry_after) from None
    return WakeCredential(WAKE_ORIGIN, await mint_wake_jwt(vapid_public_key), attestation)


async def register(token_id: str, endpoint: str, expires_at: int) -> bool:
    """Store the address a phone got from the relay. False when the token ended meanwhile."""
    _registrations.take(token_id)
    stored, replaced = await WakeSubscriptionRepository.put(
        token_id, endpoint, expires_at, now=int(time.time())
    )
    if not stored:
        if not await wakes_enabled():
            raise WakeError("wake_disabled")
        return False
    wake_manager.note_registered(token_id)
    if replaced is not None:
        wake_manager.tell_relay([replaced])
    return True


async def subscription_of(token_id: str) -> WakeSubscription | None:
    return await WakeSubscriptionRepository.get(token_id, int(time.time()))


async def forget_token(token_id: str) -> None:
    """The phone asked for it, or its token was revoked."""
    endpoint = await WakeSubscriptionRepository.delete(token_id)
    wake_manager.forget(token_id)
    if endpoint is not None:
        wake_manager.tell_relay([endpoint])


def forget_deleted(rows: Iterable[WakeSubscription]) -> None:
    """The rows are gone from the database (an account deleted, the hourly purge)."""
    gone = list(rows)
    for row in gone:
        wake_manager.forget(row.token_id)
    wake_manager.tell_relay(row.endpoint for row in gone)


async def note_wake_enabled_changed(enabled: bool) -> None:
    """Called after every write of ``wake_enabled``: off forgets every phone, here and at the
    relay."""
    if enabled:
        return
    forget_deleted(await WakeSubscriptionRepository.delete_all())
    wake_manager.forget_all()


async def purge_wake_subscriptions() -> int:
    """Hourly housekeeping: expired subscriptions, tokens ended by another process."""
    now = int(time.time())
    gone = await WakeSubscriptionRepository.purge(now)
    # The relay already dropped the expired ones.
    for row in gone:
        wake_manager.forget(row.token_id)
    wake_manager.tell_relay(row.endpoint for row in gone if row.expires_at > now)
    wake_manager.prune()
    return len(gone)


ws_manager.set_token_listeners(wake_manager.note_frame, wake_manager.note_socket_closed)
