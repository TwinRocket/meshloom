"""Radio work for the LoomGuard block of the repeater dashboard.

Two things, both on demand from the dashboard (no automatic collection):

- ``fetch_stats``: ``LG_STATS`` pages (request ``0xA0``, decoded by
  ``app/services/lg_stats.py``). One request at a time, all pages of a call inside
  one ``radio_operation``, at least ``PAGE_SPACING_S`` apart: the repeater drops a
  request whose timestamp (whole seconds of the companion clock) is not above the
  previous one of the same client.
- ``read_settings`` / ``write_setting``: the LoomGuard CLI keys
  (``app/services/loomguard_settings.py``), admin sessions only.

Rules that come from the firmware and its specification:

- A guest never asks for pages 2 and 8 (they identify senders), and by flood a
  guest only gets page 0, so other pages are not sent at all then. Page 9
  (neighbours, by the first byte of their hash) is open to guests in direct.
- A ``RATE_LIMITED`` reply (the guest limit: 6 replies per 10 minutes, shared by
  every guest) holds this repeater's refreshes for ``RATE_LIMIT_HOLD_S``.
- ``PAGE_UNKNOWN`` means "not built in this firmware": the page is not asked again
  for the same boot (a firmware change always reboots, and ``boot_id`` changes).
- Pages are kept by the slot their own header names, ``(boot_id,
  slot_start_uptime_s)``, never by the request sent: the slot may roll over (or the
  repeater restart) between two pages. A read keeps the slot of its first page with
  data; a page of another slot is answered ``slot_changed`` without its data and
  ends the sweep, and only cached pages of the kept slot are merged.

The holds live in process memory, like the login roles of ``server_control``.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from typing import Any

from fastapi import HTTPException
from meshcore import EventType

from app.data.meshcore_channels import channel_key_hash_byte
from app.models import (
    CONTACT_TYPE_REPEATER,
    Contact,
    LoomGuardPageStatus,
    LoomGuardSetting,
    LoomGuardSettingsResponse,
    LoomGuardSettingUpdateResponse,
    LoomGuardSkipReason,
    LoomGuardStatsPage,
    LoomGuardStatsResponse,
)
from app.repository import ChannelRepository, ContactRepository, RepeaterPaneCacheRepository
from app.routers.server_control import (
    _RepeaterBinaryReqType,
    batch_cli_fetch,
    send_contact_cli_command,
    server_cli_refused,
    server_session_role,
)
from app.services import lg_stats
from app.services import loomguard_settings as lgs
from app.services.contact_access import ensure_on_radio
from app.services.radio_runtime import radio_runtime as radio_manager

logger = logging.getLogger(__name__)

STATS_PANE = "loomguard_stats"
SETTINGS_PANE = "loomguard_settings"

RATE_LIMIT_HOLD_S = 600
# More than one second: the firmware compares whole-second timestamps.
PAGE_SPACING_S = 1.2
# Two silences in a row end a sweep: the rest would most likely be silent too.
MAX_CONSECUTIVE_SILENCES = 2
_TIMEOUT_BASE_S = 10.0
_TIMEOUT_PER_HOP_S = 4.0
_TIMEOUT_MAX_S = 30.0
_MAX_CANDIDATES = 8
_MAX_PREFIX_MATCHES = 500
_LG_LIST_MAX_PAGES = 8

# public key (lowercase) -> Unix time until which refreshes are held.
_rate_limited_until: dict[str, int] = {}
# public key -> (boot_id, pages PAGE_UNKNOWN in that boot)
_unbuilt: dict[str, tuple[int, set[int]]] = {}
# public key -> whether the last reply said ADMIN_VIEW
_admin_view: dict[str, bool] = {}


def reset_loomguard_state_for_tests() -> None:
    _rate_limited_until.clear()
    _unbuilt.clear()
    _admin_view.clear()


def rate_limited_until(public_key: str, now: float | None = None) -> int | None:
    until = _rate_limited_until.get(public_key.lower())
    if until is None:
        return None
    if (now if now is not None else time.time()) >= until:
        _rate_limited_until.pop(public_key.lower(), None)
        return None
    return until


def _reply_timeout(contact: Contact) -> float:
    hops = contact.direct_path_len if contact.direct_path_len > 0 else 0
    return min(_TIMEOUT_MAX_S, _TIMEOUT_BASE_S + hops * _TIMEOUT_PER_HOP_S)


def _session_is_admin(public_key: str) -> bool:
    """The confirmed login role when known; the last ``ADMIN_VIEW`` only otherwise.

    A guest login after an admin one must not inherit the remembered admin view:
    pages 2 and 8 would be asked and answered ``PAGE_FORBIDDEN``, which still
    counts against the guest limit.
    """
    role = server_session_role(public_key)
    if role != "unknown":
        return role == "admin"
    return _admin_view.get(public_key.lower(), False)


def _known_unbuilt(public_key: str) -> set[int]:
    entry = _unbuilt.get(public_key.lower())
    return set(entry[1]) if entry else set()


def _note_boot(public_key: str, boot_id: int) -> set[int]:
    key = public_key.lower()
    entry = _unbuilt.get(key)
    if entry is None or entry[0] != boot_id:
        entry = (boot_id, set())
        _unbuilt[key] = entry
    return entry[1]


def _status_of(decoded: dict[str, Any]) -> LoomGuardPageStatus:
    flags = decoded.get("flags", 0)
    if flags & lg_stats.FLAG_RATE_LIMITED:
        return "rate_limited"
    if flags & lg_stats.FLAG_PAGE_FORBIDDEN:
        return "forbidden"
    if flags & lg_stats.FLAG_PAGE_UNKNOWN:
        return "unknown"
    if flags & lg_stats.FLAG_SLOT_MISSING:
        return "slot_missing"
    if decoded.get("version") not in lg_stats.VERSIONS:
        # A version this decoder does not know: the header only, say so.
        return "decode_error"
    return "ok"


async def _request_page(mc, contact: Contact, slot_offset: int, page: int) -> dict[str, Any] | None:
    """Send one request and wait for its reply. ``None`` on silence."""
    payload = lg_stats.build_request(slot_offset, page, secrets.randbits(16))
    timeout = _reply_timeout(contact)
    send_result = await mc.commands.send_binary_req(
        contact.public_key,
        _RepeaterBinaryReqType.LG_STATS,
        data=payload[1:],  # the library writes the request type byte itself
        timeout=timeout,
        min_timeout=5,
    )
    if send_result.type == EventType.ERROR:
        logger.debug("LG_STATS send error for %s: %s", contact.public_key[:12], send_result.payload)
        return None
    expected_ack = send_result.payload.get("expected_ack")
    if expected_ack is None:
        return None
    response = await mc.wait_for_event(
        EventType.BINARY_RESPONSE,
        attribute_filters={"tag": expected_ack.hex()},
        timeout=timeout,
    )
    if response is None:
        logger.info(
            "No LG_STATS reply from %s for page %d within %.0fs",
            contact.public_key[:12],
            page,
            timeout,
        )
        return None
    return {"data": response.payload.get("data", "")}


def _decode(data_hex: str) -> dict[str, Any] | None:
    """Decode a reply and drop the fields of the parts this firmware does not build."""
    try:
        decoded = lg_stats.decode(bytes.fromhex(data_hex), tag_included=False)
    except (ValueError, lg_stats.DecodeError) as exc:
        logger.info("Undecodable LG_STATS reply: %s", exc)
        return None
    return lg_stats.drop_unbuilt_parts(decoded)


async def fetch_stats(
    contact: Contact, slot_offset: int, pages: list[int] | None
) -> LoomGuardStatsResponse:
    """Read ``LG_STATS`` pages of one slot, merged with what is cached for that slot."""
    public_key = contact.public_key
    now = int(time.time())
    held = rate_limited_until(public_key)
    if held is not None:
        cached = await _cached_stats(public_key)
        base = (
            cached
            if cached is not None
            else LoomGuardStatsResponse(
                outcome="rate_limited", slot_offset=slot_offset, fetched_at=now
            )
        )
        return base.model_copy(update={"outcome": "rate_limited", "rate_limited_until": held})

    auto = pages is None
    wanted: list[int] = [0] if auto else sorted(set(pages or []))
    is_admin = _session_is_admin(public_key)
    by_flood = contact.effective_route_source == "flood"
    results: dict[int, LoomGuardStatsPage] = {}

    def skip(page: int, reason: LoomGuardSkipReason) -> None:
        results[page] = LoomGuardStatsPage(page=page, status="skipped", skip_reason=reason)

    # (boot_id, slot_start_uptime_s) of the first page with data: the slot this read keeps.
    kept: tuple[int, int] | None = None
    missing_boot_id: int | None = None
    version: int | None = None
    admin_view: bool | None = None
    unbuilt = _known_unbuilt(public_key)
    rate_limited = False
    slot_changed = False
    answered = 0
    silences = 0

    async with radio_manager.radio_operation(
        "repeater_loomguard_stats", pause_polling=True, suspend_auto_fetch=True
    ) as mc:
        await ensure_on_radio(mc, contact)
        queue = list(wanted)
        index = 0
        while index < len(queue):
            page = queue[index]
            index += 1
            if page in lg_stats.ADMIN_PAGES and not is_admin:
                skip(page, "admin_only")
                continue
            if page != 0 and by_flood and not is_admin:
                skip(page, "flood_guest")
                continue
            if page in unbuilt:
                skip(page, "unbuilt")
                continue
            if slot_changed:
                skip(page, "slot_changed")
                continue
            if rate_limited or silences >= MAX_CONSECUTIVE_SILENCES:
                skip(page, "stopped")
                continue

            await asyncio.sleep(PAGE_SPACING_S)
            reply = await _request_page(mc, contact, slot_offset, page)
            fetched_at = int(time.time())
            if reply is None:
                silences += 1
                results[page] = LoomGuardStatsPage(page=page, status="no_reply")
                continue
            silences = 0
            decoded = _decode(reply["data"])
            if decoded is None:
                results[page] = LoomGuardStatsPage(
                    page=page, status="decode_error", fetched_at=fetched_at
                )
                continue
            answered += 1
            status = _status_of(decoded)
            admin_view = bool(decoded["flags"] & lg_stats.FLAG_ADMIN_VIEW)
            is_admin = is_admin or admin_view
            _admin_view[public_key.lower()] = admin_view
            if status == "rate_limited":
                rate_limited = True
                until = fetched_at + RATE_LIMIT_HOLD_S
                _rate_limited_until[public_key.lower()] = until
            if decoded.get("boot_id"):
                unbuilt = _note_boot(public_key, decoded["boot_id"])
            if status == "unknown":
                unbuilt.add(page)
            if decoded.get("version") == 2:
                unbuilt.update(lg_stats.V3_ONLY_PAGES)
            if status == "ok":
                identity = (decoded["boot_id"], decoded["slot_start_uptime_s"])
                if kept is None:
                    kept = identity
                elif identity != kept:
                    # The hour rolled over (or the repeater restarted) since the
                    # first page: this page belongs to another slot, and so would
                    # every page after it.
                    logger.info(
                        "LG_STATS slot of %s changed during a read (page %d): %s, kept %s",
                        public_key[:12],
                        page,
                        identity,
                        kept,
                    )
                    slot_changed = True
                    results[page] = LoomGuardStatsPage(
                        page=page, status="slot_changed", fetched_at=fetched_at
                    )
                    continue
            if status == "slot_missing" and decoded.get("boot_id"):
                missing_boot_id = decoded["boot_id"]
            if (
                status in ("ok", "slot_missing")
                and decoded.get("version") in lg_stats.VERSIONS
                and (version is None or page == 0)
            ):
                version = decoded.get("version")
            results[page] = LoomGuardStatsPage(
                page=page, status=status, data=decoded, fetched_at=fetched_at
            )
            # Auto mode: page 0 told us the session; an admin then reads every page.
            if auto and page == 0 and admin_view and status == "ok":
                queue.extend(p for p in lg_stats.PAGES if p != 0)

    # Once the radio is free: names are a local lookup, and never worth a lost reply.
    await _annotate([r.data for r in results.values() if r.status == "ok" and r.data])

    if answered == 0 and not results:
        outcome = "no_reply"
    elif rate_limited:
        outcome = "rate_limited"
    elif answered == 0:
        outcome = "no_reply"
    elif any(r.status in ("no_reply", "slot_changed") for r in results.values()):
        outcome = "partial"
    else:
        outcome = "ok"

    response = LoomGuardStatsResponse(
        outcome=outcome,
        slot_offset=slot_offset,
        boot_id=kept[0] if kept else missing_boot_id,
        slot_start_uptime_s=kept[1] if kept else None,
        spec_version=version,
        admin_view=admin_view,
        pages=[results[p] for p in sorted(results)],
        unbuilt_pages=sorted(unbuilt),
        rate_limited_until=rate_limited_until(public_key),
        fetched_at=now,
    )
    merged = _merge(await _cached_stats(public_key), response)
    if answered:
        await _cache(public_key, STATS_PANE, merged.model_dump())
    return merged


def _page_slot(page: LoomGuardStatsPage) -> tuple[int | None, int | None]:
    """The slot a page's own header names: ``(boot_id, slot_start_uptime_s)``."""
    data = page.data or {}
    return data.get("boot_id"), data.get("slot_start_uptime_s")


def _merge(
    cached: LoomGuardStatsResponse | None, fresh: LoomGuardStatsResponse
) -> LoomGuardStatsResponse:
    """Keep the cached pages of the same slot that this call did not refresh.

    A guest reads page 0, then other pages one at a time: each answer adds to
    the block instead of replacing it. A call that got no page of its own (silence,
    a rate limit) keeps what was shown. Each cached page is checked against the
    slot by the header it was received with, never by the response it was stored
    in: pages of another boot, slot or offset go.
    """
    if cached is None or cached.slot_offset != fresh.slot_offset:
        return fresh
    if fresh.boot_id is None:
        boot_id, slot_start = cached.boot_id, cached.slot_start_uptime_s
    else:
        boot_id = fresh.boot_id
        slot_start = fresh.slot_start_uptime_s
        if slot_start is None and cached.boot_id == fresh.boot_id:
            slot_start = cached.slot_start_uptime_s

    def same_slot(page: LoomGuardStatsPage) -> bool:
        page_boot, page_start = _page_slot(page)
        return page_boot == boot_id and (slot_start is None or page_start == slot_start)

    pages = {p.page: p for p in cached.pages if p.status == "ok" and same_slot(p)}
    for page in fresh.pages:
        if page.status == "ok" or page.page not in pages:
            pages[page.page] = page
    return fresh.model_copy(
        update={
            "pages": [pages[p] for p in sorted(pages)],
            "boot_id": boot_id,
            "slot_start_uptime_s": slot_start,
            "spec_version": fresh.spec_version or cached.spec_version,
            "admin_view": fresh.admin_view if fresh.admin_view is not None else cached.admin_view,
        }
    )


async def _cached_stats(public_key: str) -> LoomGuardStatsResponse | None:
    try:
        cached = await RepeaterPaneCacheRepository.get_all(public_key)
        entry = cached.get(STATS_PANE)
        return LoomGuardStatsResponse.model_validate(entry["data"]) if entry else None
    except Exception as exc:  # a stale or unreadable cache is no reason to fail
        logger.debug("Ignoring the cached LoomGuard stats of %s: %s", public_key[:12], exc)
        return None


async def _cache(public_key: str, pane: str, data: dict) -> None:
    try:
        await RepeaterPaneCacheRepository.put(public_key, pane, data)
    except Exception as exc:  # a cache miss must never fail the request
        logger.debug("Could not cache pane %s for %s: %s", pane, public_key[:12], exc)


# --- Hashes and key prefixes, matched to what Meshloom knows ---------------------


def _contact_ref(contact: Contact) -> dict[str, str]:
    return {"name": contact.name or contact.public_key[:12], "public_key": contact.public_key}


class _NameLookup:
    """Contacts by key prefix, each prefix read once per answer."""

    def __init__(self) -> None:
        self._found: dict[str, list[Contact]] = {}

    async def into(
        self, row: dict[str, Any], role: str, prefix_hex: str, repeaters_only: bool = False
    ) -> None:
        """Add to ``row`` the known contacts ``prefix_hex`` may name.

        ``candidates[role]`` holds the most recently heard, ``candidate_totals[role]``
        how many match in all.
        """
        prefix = prefix_hex.lower()
        if prefix and prefix not in self._found:
            self._found[prefix] = await ContactRepository.list_by_key_prefix(
                prefix, limit=_MAX_PREFIX_MATCHES
            )
        found = [
            c
            for c in self._found.get(prefix, [])
            if not repeaters_only or c.type == CONTACT_TYPE_REPEATER
        ]
        found.sort(key=lambda c: c.last_seen or 0, reverse=True)
        row.setdefault("candidates", {})[role] = [_contact_ref(c) for c in found[:_MAX_CANDIDATES]]
        row.setdefault("candidate_totals", {})[role] = len(found)


async def _channel_names_by_hash() -> dict[str, list[str]]:
    """Stored channel names by the one-byte hash the air carries (never a key)."""
    names: dict[str, list[str]] = {}
    try:
        for channel in await ChannelRepository.get_all():
            try:
                hb = channel_key_hash_byte(bytes.fromhex(channel.key))
            except ValueError:
                continue
            names.setdefault(hb, []).append(channel.name)
    except Exception as exc:
        logger.debug("No channel list for the LoomGuard statistics: %s", exc)
    return names


async def _annotate(pages: list[dict[str, Any]]) -> None:
    lookup = _NameLookup()
    for decoded in pages:
        try:
            await annotate_page(decoded, lookup)
        except Exception as exc:  # the figures stay readable without names
            logger.warning("No names for LoomGuard page %s: %s", decoded.get("page"), exc)


async def annotate_page(decoded: dict[str, Any], lookup: _NameLookup | None = None) -> None:
    """Add ``candidates`` to each row that names a node or a channel by a few bytes.

    Pages 2 (adverts, requests), 3 (channels), 4 (entry repeaters), 8 (talkers) and
    9 (neighbours). Candidates, never a guess shown as certain: a one-byte hash
    usually matches several contacts. Channel names only (never a key).
    """
    lookup = lookup or _NameLookup()
    page = decoded.get("page")
    if page == 2:
        for advert in decoded.get("adverts") or []:
            await lookup.into(advert, "node", advert["pubkey_prefix"])
        for req in decoded.get("reqs") or []:
            await lookup.into(req, "destination", f"{req['dst_hash']:02x}")
            await lookup.into(req, "source", f"{req['src_hash']:02x}")
    elif page == 3 and decoded.get("channels"):
        names = await _channel_names_by_hash()
        for row in decoded["channels"]:
            found = names.get(f"{row['chan_hash']:02x}", [])
            row["candidates"] = {"channel": [{"name": n} for n in found]}
    elif page == 4:
        for entry in decoded.get("entries") or []:
            await lookup.into(entry, "first_repeater", entry["hash"], repeaters_only=True)
    elif page == 8:
        await _annotate_talkers(decoded, lookup)
    elif page == 9:
        for nbr in decoded.get("nbrs") or []:
            await lookup.into(nbr, "node", f"{nbr['hash']:02x}", repeaters_only=True)


async def _annotate_talkers(page8: dict[str, Any], lookup: _NameLookup) -> None:
    talkers = page8.get("talkers") or []
    if not talkers:
        return
    channels_by_hash = await _channel_names_by_hash()

    for talker in talkers:
        key: str = talker.get("key", "")
        ptype = talker.get("payload_type")
        phs = int(talker.get("path_hash_size") or 0)
        talker["candidates"] = {}
        if ptype == 4:  # ADVERT: 6 bytes of public key
            await lookup.into(talker, "node", key)
        elif ptype in (0, 1, 2, 8):  # REQ, RESPONSE, TXT_MSG, PATH
            await lookup.into(talker, "destination", key[0:2])
            await lookup.into(talker, "source", key[2:4])
        elif ptype == 7:  # ANON_REQ: destination hash, then 5 bytes of the sender key
            await lookup.into(talker, "destination", key[0:2])
            await lookup.into(talker, "source", key[2:12])
        elif ptype in (5, 6):  # GRP_TXT, GRP_DATA: channel hash (+ first repeater)
            found = channels_by_hash.get(key[0:2], [])
            talker["candidates"]["channel"] = [{"name": n} for n in found]
            if ptype == 5 and phs:
                await lookup.into(
                    talker, "first_repeater", key[2 : 2 + 2 * phs], repeaters_only=True
                )
        elif phs:
            await lookup.into(talker, "first_repeater", key[0 : 2 * phs], repeaters_only=True)


# --- Settings -------------------------------------------------------------------


def _require_admin_cli(public_key: str) -> None:
    if server_cli_refused(public_key):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "loomguard_admin_required",
                "message": "LoomGuard settings need an administrator login on the repeater.",
            },
        )


def _setting(key: str, values: dict[str, str]) -> LoomGuardSetting:
    spec = lgs.BY_KEY[key]
    value = values[key]
    view = lgs.setting_view(spec, values)
    return LoomGuardSetting(
        key=key,
        group=spec.group,
        kind=spec.kind,
        value=value,
        values=view["values"],  # type: ignore[arg-type]
        minimum=spec.minimum,
        maximum=spec.maximum,
        default=view["default"],  # type: ignore[arg-type]
        unit=spec.unit,
        operator_only_values=view["operator_only_values"],  # type: ignore[arg-type]
        operator_only_key=spec.operator_only_key,
    )


async def _read_keys(contact: Contact, keys: list[str]) -> tuple[dict[str, str], list[str]]:
    """``get`` each key (``powersaving`` with its own command). Absent keys are dropped."""
    commands = [(lgs.read_command(key), key) for key in keys]
    replies = await batch_cli_fetch(contact, "repeater_loomguard_settings", commands)
    values: dict[str, str] = {}
    unanswered: list[str] = []
    for key in keys:
        state, value = lgs.classify_read(key, replies.get(key))
        if state == "value" and value is not None:
            values[key] = value
        elif state == "no_reply":
            unanswered.append(key)
    return values, unanswered


async def read_settings(contact: Contact) -> LoomGuardSettingsResponse:
    """Every LoomGuard key this firmware knows, with ``lg list`` when it has it."""
    _require_admin_cli(contact.public_key)
    first = await batch_cli_fetch(contact, "repeater_loomguard_settings", [("lg list", "list")])
    listed = lgs.parse_lg_list(first.get("list"))
    values: dict[str, str] = {}
    unanswered: list[str] = []
    source: str
    if listed is not None:
        source = "lg_list"
        values.update(listed.values)
        pages = 1
        while listed is not None and listed.next_index is not None and pages < _LG_LIST_MAX_PAGES:
            more = await batch_cli_fetch(
                contact,
                "repeater_loomguard_settings",
                [(f"lg list {listed.next_index}", "list")],
            )
            listed = lgs.parse_lg_list(more.get("list"))
            pages += 1
            if listed is not None:
                values.update(listed.values)
        extra, unanswered = await _read_keys(contact, ["powersaving"])
        values.update(extra)
    elif first.get("list") is None:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "loomguard_no_reply",
                "message": "The repeater did not answer.",
            },
        )
    else:
        # A build before `lg list` answers "Unknown command": one get per key.
        source = "get"
        values, unanswered = await _read_keys(contact, [s.key for s in lgs.CATALOGUE])

    if lgs.lacks_dm_limit(values):
        values.pop("flood.limit.dm", None)
        unanswered = [key for key in unanswered if key != "flood.limit.dm"]
    settings = [_setting(spec.key, values) for spec in lgs.CATALOGUE if spec.key in values]
    response = LoomGuardSettingsResponse(
        source=source,  # type: ignore[arg-type]
        settings=settings,
        unanswered=unanswered,
    )
    await _cache(contact.public_key, SETTINGS_PANE, response.model_dump())
    return response


async def write_setting(contact: Contact, key: str, value: str) -> LoomGuardSettingUpdateResponse:
    """Validate, send ``set``, then read the key back (and ``gps.sched`` after ``powersaving``)."""
    _require_admin_cli(contact.public_key)
    try:
        canonical = lgs.validate_value(key, value)
    except lgs.SettingValueError as exc:
        raise HTTPException(
            status_code=400, detail={"code": exc.code, "message": str(exc)}
        ) from exc
    result = await send_contact_cli_command(
        contact, lgs.set_command(key, canonical), operation_name="repeater_loomguard_set"
    )
    outcome, message = lgs.classify_set(result.response)
    if outcome in ("absent", "unavailable"):
        # Nothing to read back, and -lg.2 would answer `get flood.limit.dm` with the
        # value of `flood.limit`.
        return LoomGuardSettingUpdateResponse(
            key=key, outcome=outcome, message=message, settings=[]
        )
    reread = [key, "gps.sched"] if key == "powersaving" else [key]
    if key == "flood.limit":
        # `flood.limit.wait` answers only up to -lg.2: it tells which choices to offer.
        reread.append("flood.limit.wait")
    if "gps.sched" in reread:
        # Same for `gps.periodmode`, up to -lg.3-rc.3 (`auto`).
        reread.append("gps.periodmode")
    await asyncio.sleep(0.25)
    values, _ = await _read_keys(contact, reread)
    return LoomGuardSettingUpdateResponse(
        key=key,
        outcome=outcome,
        message=message,
        settings=[_setting(k, values) for k in reread if k in values],
    )
