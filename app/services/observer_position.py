"""What this radio says about its own position, and what Community gets of it.

``advert_location_broadcast`` reads the radio's advert location policy
(``self_info['adv_loc_policy']``): only an integer other than 0 means the
adverts carry the position. Anything else (absent, ``None``, a string, a bool)
is read as "off", the safe side.

``publishable_position`` is the only place the position bound with Community
is rounded: exact when the radio broadcasts it anyway, rounded to about 1 km
otherwise. ``put_iata_bind`` is the only place it leaves for a bind, in the
body of Community's ``PUT /v1/me/iata`` (``lat``, ``lon``,
``position_precision``). The one other request that carries it is the IATA
suggestion (``meshloom_community.suggest_iata``, on the user's click), always
rounded to about 1 km by ``suggestion_position``: Community stores no code for
it, but the request, through Cloudflare, shows in its access logs with the
caller's IP address and that rounded position.

Automatic re-bind: when the radio reports a new ``self_info`` (``SELF_INFO``
after a connection, a ``set_coords`` or a policy change, all followed by an
``appstart``) and what ``publishable_position`` gives differs from what the
last successful bind sent, the bind is sent again (``rebind_current_iata``):
with the stored IATA when the user chose it, so Community does not count it as
an IATA change; without any when the region is automatic, and Community may then
answer another region. An automatic region is retried until an answer arrives:
after a lost one Community may already be on the new region, and would drop the
status still published under the old one. Debounced, one worker at a time, a few bounded retries, and only
while Community is on with an IATA: off, nothing leaves. The last bound
position is kept in memory, so the first ``self_info`` after a start re-binds
once (that also replaces a position an older version sent exactly).

Opt-out: a bind lifts one, and another client of the radio may have made it at
any time, also while Meshloom was stopped. So every automatic bind first asks
Community (``key_opted_out``) and never goes out for a key that left, nor while
the answer is unknown. Only a bind the user asks for (``put_iata_bind`` from the
route) goes out without asking.

Return after a lost connection (``note_radio_connected``): another client may
have used the radio meanwhile and registered it as mobile, which clears its
position and its rank at Community. The bind is then sent again even if nothing
changed, at most once per ``RETURN_REBIND_INTERVAL_S`` (a return within it waits
for its end).
"""

from __future__ import annotations

import asyncio
import logging
import math
import time
from typing import Any, Literal, NamedTuple

from fastapi import HTTPException

from app.models import CommunityIataBindResult
from app.services.directory import is_valid_map_location

logger = logging.getLogger(__name__)


def advert_location_broadcast(info: Any) -> bool:
    """True only when the radio's adverts carry its position.

    MeshCore ``adv_loc_policy`` is 0 (no location) or a non-zero mode. A value
    that is not a plain integer (missing, ``None``, ``"x"``, ``True``) is not
    trusted and counts as off.
    """
    if not isinstance(info, dict):
        return False
    policy = info.get("adv_loc_policy")
    return isinstance(policy, int) and not isinstance(policy, bool) and policy != 0


PositionPrecision = Literal["exact", "rounded"]

# Two decimals is about 1.1 km of latitude: enough to place an ear in its town,
# not enough to find the house.
ROUNDED_DECIMALS = 2
EXACT_DECIMALS = 6


class PublishablePosition(NamedTuple):
    lat: float
    lon: float
    precision: PositionPrecision


def publishable_position(info: Any) -> PublishablePosition | None:
    """The position this radio may publish to Community, or None.

    The one place where it is rounded. A radio whose adverts carry its
    position (``advert_location_broadcast``) publishes it as heard on the air,
    to 6 decimals, ``exact``. Any other radio publishes it rounded to 2
    decimals (about 1 km), ``rounded``: Community never gets a precise position
    the radio does not broadcast itself. None when there is no usable position
    (absent, not finite, out of bounds, or MeshCore's (0, 0) "no GPS").
    """
    if not isinstance(info, dict):
        return None
    lat = _finite(info.get("adv_lat"))
    lon = _finite(info.get("adv_lon"))
    if lat is None or lon is None or not is_valid_map_location(lat, lon):
        return None
    precision: PositionPrecision = "exact" if advert_location_broadcast(info) else "rounded"
    decimals = EXACT_DECIMALS if precision == "exact" else ROUNDED_DECIMALS
    lat_out = round(lat, decimals)
    lon_out = round(lon, decimals)
    # A position within ~500 m of (0, 0) rounds onto the "no GPS" value.
    if not is_valid_map_location(lat_out, lon_out):
        return None
    return PublishablePosition(lat_out, lon_out, precision)


def suggestion_position(info: Any) -> tuple[float, float] | None:
    """The radio's position for the IATA suggestion, always rounded to 2 decimals.

    Whatever the advert location policy: Community's ``GET /v1/iata/suggest``
    only ever gets about 1 km (identity.md). None in the same cases as
    ``publishable_position``: nothing is asked without a position.
    """
    if not isinstance(info, dict):
        return None
    lat = _finite(info.get("adv_lat"))
    lon = _finite(info.get("adv_lon"))
    if lat is None or lon is None or not is_valid_map_location(lat, lon):
        return None
    lat_out = round(lat, ROUNDED_DECIMALS)
    lon_out = round(lon, ROUNDED_DECIMALS)
    if not is_valid_map_location(lat_out, lon_out):
        return None
    return lat_out, lon_out


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def radio_self_info() -> dict[str, Any] | None:
    """The connected radio's cached ``self_info``, or None."""
    from app.services.radio_runtime import radio_runtime

    try:
        meshcore = getattr(radio_runtime, "meshcore", None)
        info = getattr(meshcore, "self_info", None) if meshcore is not None else None
    except AttributeError:
        return None
    return info if isinstance(info, dict) else None


def iata_bind_body(iata: str | None, position: PublishablePosition | None) -> dict[str, Any]:
    """Body of Community's ``PUT /v1/me/iata``: the IATA if chosen, the position if any.

    The position goes out with its precision, never alone, and nothing about
    the position goes out when there is none to publish.
    """
    body: dict[str, Any] = {} if iata is None else {"iata": iata.upper()}
    if position is not None:
        body["lat"] = position.lat
        body["lon"] = position.lon
        body["position_precision"] = position.precision
    return body


async def put_iata_bind(iata: str | None) -> CommunityIataBindResult:
    """Send ``PUT /v1/me/iata`` with this radio's publishable position.

    ``iata`` None: automatic region, no code goes out and Community derives one.
    Goes through ``stats_request`` and so through the Community egress guard
    (403 while off, except inside a join). It lifts an opt-out: call it directly
    only for a user's own action, else through ``_bind_unless_opted_out``.
    """
    from app.services.meshloom_community import stats_json

    info = radio_self_info()
    position = publishable_position(info)
    if iata is None:
        result = await _put_derived_bind(info, position)
        _bind_succeeded(info, position)
        return result
    payload = await stats_json(
        "PUT",
        "/v1/me/iata",
        auth=True,
        json_body=iata_bind_body(iata, position),
        iata=iata,
    )
    if not isinstance(payload, dict):
        raise HTTPException(status_code=502, detail="Community returned an unexpected body")
    result = CommunityIataBindResult.model_validate(payload)
    _bind_succeeded(info, position)
    return result


async def _put_derived_bind(
    info: Any, position: PublishablePosition | None
) -> CommunityIataBindResult:
    global _last_bound
    from app.services.meshloom_community import (
        bind_answer_lost,
        normalize_iata,
        put_derived_bind,
        region_needs_position_exception,
    )

    if position is None:
        if info is None:
            raise HTTPException(
                status_code=423,
                detail={"code": "radio_not_connected", "message": "Radio not connected"},
            )
        raise region_needs_position_exception()
    try:
        result = CommunityIataBindResult.model_validate(
            await put_derived_bind(iata_bind_body(None, position))
        )
        if not normalize_iata(result.iata):
            raise HTTPException(status_code=502, detail="Community returned an unexpected body")
    except BaseException as exc:
        if bind_answer_lost(exc):
            # Community may hold this position's region: coming back to the
            # previous position must bind again too.
            _last_bound = _UNKNOWN
        raise
    return result


def _bind_succeeded(info: Any, position: PublishablePosition | None) -> None:
    from app.services.meshloom_community import note_position_bound, note_region_bound

    _note_bound(info)
    note_region_bound()
    if position is not None:
        # Community has the position now: packets and the rest may resume.
        note_position_bound()


# --- Automatic re-bind -------------------------------------------------------

REBIND_DEBOUNCE_S = 5.0
# After a failed re-bind (Community down, rate limit, no radio key yet). A new
# radio change cuts a retry wait short.
REBIND_RETRY_DELAYS_S = (60.0, 300.0, 1800.0)
# Once those are spent, keep trying at this pace instead of giving up until the
# next radio change: while Community waits for a position (every Community
# feature is held back until a bind carrying it succeeds), while the region is
# automatic, while the stored bind is to confirm (``confirm_stored_bind``), and
# while a radio that came back is not registered again yet.
REBIND_WAITING_RETRY_S = 1800.0
# Between two binds sent only because the radio came back: a connection that
# flaps registers once.
RETURN_REBIND_INTERVAL_S = 3600.0

_UNKNOWN: Any = object()
# (radio public key, position) sent by the last successful bind, in memory.
_last_bound: Any = _UNKNOWN
_rebind_task: asyncio.Task[None] | None = None
_rebind_retry_wait = False
# The answer to a region change was lost: bind the stored region until one arrives.
_confirm_stored = False
# Connection session (``radio_ingest_gate``) of Community's last answer about this
# radio (bound, or opted out). None before the first one.
_answered_session: int | None = None
# The radio came back after a lost connection: bind even if nothing changed.
_return_pending = False
# ``time.monotonic()`` of the last return handled (registered, or found opted out).
_last_return_at: float | None = None
# Public key Community said is opted out: no automatic bind until a user's own
# bind, a later return that finds it back, or a lost answer to confirm.
_opted_out_key: str | None = None
# ``key_left_elsewhere`` as the tabs last got it; kept while no radio is connected.
_left_shown = False

RebindOutcome = Literal["sent", "skipped", "failed"]


class _KeyOptedOut(Exception):
    """Community holds an opt-out of this key: the bind was not sent."""


def _bound_key(info: Any) -> tuple[str, PublishablePosition | None]:
    raw = info.get("public_key") if isinstance(info, dict) else None
    pubkey = raw.strip().lower() if isinstance(raw, str) else ""
    return pubkey, publishable_position(info)


def _note_bound(info: Any) -> None:
    global _last_bound, _confirm_stored, _answered_session, _return_pending, _opted_out_key
    from app.services.radio_ingest_gate import connection_session

    _last_bound = _bound_key(info)
    _confirm_stored = False
    _answered_session = connection_session()
    _return_pending = False
    _opted_out_key = None
    _announce_left_change()


def confirm_stored_bind() -> None:
    """A region change ended without an answer: Community may have applied it.

    Binds the stored region again, until Community answers, so both sides agree.
    Automatic like the others: nothing is bound if the key is opted out, which
    means the user's own bind never arrived. Without a radio, its next
    ``self_info`` does it. A known opt-out is asked about again, but still
    shows (``key_left_elsewhere``) until Community says it is lifted.
    """
    global _last_bound, _confirm_stored
    _last_bound = _UNKNOWN
    _confirm_stored = True
    _schedule_rebind()


def key_left_elsewhere(info: Any) -> bool:
    """Community said this radio is opted out, and no bind lifted it since.

    Only what the automatic binds already learned: nothing is asked here.
    Without a radio, the last answer stands until one connects.
    """
    if _opted_out_key is None:
        return False
    return _left_shown if info is None else _bound_key(info)[0] == _opted_out_key


def _announce_left_change() -> None:
    """When ``key_left_elsewhere`` changed, make every tab read ``GET /api/community``."""
    global _left_shown
    left = key_left_elsewhere(radio_self_info())
    if left == _left_shown:
        return
    _left_shown = left
    from app.background_tasks import spawn
    from app.services.community_live import broadcast_community_live_status

    spawn(broadcast_community_live_status(), name="community-opted-out-status")


def position_already_bound(info: Any) -> bool:
    """True when this radio's publishable position is what the last bind sent."""
    return publishable_position(info) is not None and _bound_key(info) == _last_bound


def note_radio_self_info(info: Any) -> None:
    """A fresh ``self_info``: schedule a re-bind if the published position moved.

    Cheap and synchronous (an event handler calls it). Nothing leaves from
    here: the worker checks the Community state, under the Community lock,
    before any request.
    """
    from app.services.meshloom_community import note_radio_position

    # The waiting-for-position state follows every self_info, bound or not.
    note_radio_position(info)
    if not isinstance(info, dict) or _bound_key(info) == _last_bound:
        return
    _schedule_rebind()


def note_radio_connected(info: Any) -> None:
    """The setup of a connection is done: a radio that came back binds again.

    Nothing to add before Community's first answer in this process, since the
    first bind is still due, nor when it already answered on this connection.
    """
    global _return_pending
    if isinstance(info, dict) and _back_since_last_answer():
        _return_pending = True
        _schedule_rebind()
    _announce_left_change()  # another radio, or the one that left is back
    note_radio_self_info(info)


def _back_since_last_answer() -> bool:
    """Community last answered on an earlier connection than the current one."""
    from app.services.radio_ingest_gate import connection_session

    return _answered_session is not None and _answered_session != connection_session()


def _return_wait_s() -> float:
    """Seconds before a return may bind again, 0 when it may now."""
    if _last_return_at is None:
        return 0.0
    return max(0.0, _last_return_at + RETURN_REBIND_INTERVAL_S - time.monotonic())


def _rebind_needed(info: Any) -> bool:
    if _return_pending and _return_wait_s() == 0:
        return True
    bound = _bound_key(info)
    return bound != _last_bound and (_confirm_stored or bound[0] != _opted_out_key)


def _schedule_rebind() -> None:
    global _rebind_task
    if _rebind_task is not None and not _rebind_task.done():
        if not _rebind_retry_wait:
            # Debouncing or binding: the worker reads the latest self_info.
            return
        _rebind_task.cancel()
    from app.background_tasks import spawn

    _rebind_task = spawn(_rebind_worker(), name="community-position-rebind")


async def _rebind_worker() -> None:
    global _rebind_retry_wait
    failures = 0
    delay = REBIND_DEBOUNCE_S
    try:
        while True:
            await asyncio.sleep(delay)
            _rebind_retry_wait = False
            outcome = await _rebind_once()
            if outcome == "skipped":
                wait = _return_wait_s() if _return_pending else 0.0
                if wait == 0:
                    return
                # Back again too soon: one bind at the end of the interval.
                delay = wait
                _rebind_retry_wait = True
                continue
            if outcome == "sent":
                # The radio may have changed again while the bind was out.
                failures = 0
                delay = REBIND_DEBOUNCE_S
                continue
            if failures < len(REBIND_RETRY_DELAYS_S):
                delay = REBIND_RETRY_DELAYS_S[failures]
                failures += 1
            elif await _keep_retrying():
                delay = REBIND_WAITING_RETRY_S
            else:
                logger.warning("Community position re-bind gave up until the next radio change")
                return
            _rebind_retry_wait = True
            logger.info("Community position re-bind failed, retrying in %.0f s", delay)
    finally:
        _rebind_retry_wait = False


async def _rebind_once() -> RebindOutcome:
    """One re-bind attempt, if one is still needed."""
    global _return_pending, _last_return_at, _opted_out_key, _answered_session, _confirm_stored
    from app.services.meshloom_community import rebind_current_iata
    from app.services.radio_ingest_gate import connection_session, ingest_allowed

    info = radio_self_info()
    # No radio, or an identity not accepted yet: the end of the post-connect
    # setup notes self_info again.
    if info is None or not ingest_allowed() or not _rebind_needed(info):
        return "skipped"
    returning = _return_pending or _back_since_last_answer()
    try:
        if publishable_position(info) is None and await _automatic_region():
            # Nothing to derive a region from, so nothing can be sent, even to
            # confirm a lost answer (``_confirm_stored`` stays set): the stored
            # code would make the region a chosen one. The next position binds.
            return "skipped"
        # Compared again under the Community lock: a join or an IATA change
        # that held it may have just sent this very position.
        result = await rebind_current_iata(
            _bind_unless_opted_out, still_needed=_rebind_still_needed
        )
    except _KeyOptedOut:
        _opted_out_key = _bound_key(info)[0]
        _answered_session = connection_session()
        _return_pending = False
        _confirm_stored = False  # Community holds no region for a key that left
        _last_return_at = time.monotonic()
        logger.info("Community bind not sent again: this radio left Community")
        _announce_left_change()
        return "skipped"
    except HTTPException as exc:
        if exc.status_code == 403:
            return "skipped"  # opted out meanwhile
        logger.warning("Community position re-bind failed: %s", exc.detail)
        return "failed"
    except Exception:
        # Anything else (an unexpected Community body failing validation, a
        # bug): logged and retried like a failure, the worker never dies.
        logger.exception("Community position re-bind failed")
        return "failed"
    if result is None:
        return "skipped"  # Community off, no IATA, or already bound: nothing was sent
    if returning:
        _last_return_at = time.monotonic()
        logger.info("Community bind refreshed after the radio came back")
    else:
        logger.info("Community bind refreshed after a radio position or policy change")
    return "sent"


async def _bind_unless_opted_out(iata: str | None) -> CommunityIataBindResult:
    """A bind nobody asked for. A failed check raises: nothing is bound in doubt."""
    from app.services.community_ban import banned_http_exception, community_banned
    from app.services.meshloom_community import key_opted_out

    if community_banned():
        raise banned_http_exception()  # the bind would be refused here: do not ask
    if await key_opted_out():
        raise _KeyOptedOut
    return await put_iata_bind(iata)


def _waiting_for_position() -> bool:
    from app.services.meshloom_community import waiting_for_position

    return waiting_for_position()


async def _keep_retrying() -> bool:
    """Whether the spent retries go on at the slow pace (``REBIND_WAITING_RETRY_S``)."""
    if _waiting_for_position() or _confirm_stored or _return_pending:
        return True
    try:
        return await _automatic_region()
    except Exception:
        # Mode unknown for now: retrying is the safe side, the worker never dies.
        logger.exception("Community region mode could not be read")
        return True


async def _automatic_region() -> bool:
    from app.services.meshloom_community import get_community_record

    return (await get_community_record()).automatic_region


def _rebind_still_needed() -> bool:
    info = radio_self_info()
    return info is not None and _rebind_needed(info)


def forget_last_bind() -> None:
    """After an opt-out: Community refuses this key until a bind lifts it.

    Coming back on is a join, whose bind sends the position again even when
    it did not move; forgetting it also keeps any later ``self_info`` from
    taking the key as already bound.
    """
    global _last_bound, _confirm_stored, _answered_session, _return_pending
    global _opted_out_key, _left_shown
    _last_bound = _UNKNOWN
    _confirm_stored = False
    _answered_session = None
    _return_pending = False
    _opted_out_key = None
    _left_shown = False


def reset_position_rebind_for_tests() -> None:
    global _rebind_task, _rebind_retry_wait, _last_return_at
    if _rebind_task is not None and not _rebind_task.done():
        _rebind_task.cancel()
    _rebind_task = None
    _rebind_retry_wait = False
    _last_return_at = None
    forget_last_bind()
