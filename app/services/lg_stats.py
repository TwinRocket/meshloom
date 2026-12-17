"""Decoder for ``LG_STATS``, the hourly statistics a LoomGuard repeater serves.

LoomGuard is a MeshCore repeater firmware; its version string contains ``-lg.``
(for example ``v1.19.0-lg.1``). It answers a binary request of type ``0xA0``
with one page of counters for one hourly slot. The format is fixed to the byte by
the LoomGuard ``LG_STATS`` specification, ``spec_version`` 3; this module is a
port of its reference decoder and decodes versions 2 and 3. Any other version is
read as a header only (it may still carry ``RATE_LIMITED`` or ``PAGE_FORBIDDEN``).

Pure functions only: no radio, no database. The golden vectors of the
specification are copied in ``tests/fixtures/lg_stats_v3_vectors.json`` and
pinned by ``tests/test_lg_stats.py``.

Offsets in the specification include the 4-byte request tag that the firmware
echoes first. The meshcore library strips it from ``BINARY_RESPONSE`` events, so
callers with library data use ``decode(data, tag_included=False)``.
"""

from __future__ import annotations

import struct
from typing import Any

REQ_TYPE_LG_STATS = 0xA0
MAGIC = b"LG"
VERSIONS = (2, 3)
# The version this client asks for: the firmware answers the highest version it
# implements that is not above it (a lot 5 firmware answers in version 2).
REQUEST_VERSION = 3
# Page 9 joined v3 under the specification's "new page" rule (lot 9): a firmware
# without it answers PAGE_UNKNOWN.
PAGES = tuple(range(10))
# Pages that identify senders: the firmware serves them to admin sessions only.
ADMIN_PAGES = frozenset({2, 8})
# Pages that exist from spec_version 3 on; a version 2 firmware has none of them.
V3_ONLY_PAGES = frozenset({5, 6, 7, 8, 9})
MAX_SLOT_OFFSET = 2

REQ = struct.Struct("<B2sBBBH")  # 8 bytes: request payload, after the 4-byte timestamp
HDR = struct.Struct("<I2sBBBBHII")  # 20 bytes: common header of every response
HDR_NAMES = (
    "tag",
    "magic",
    "version",
    "page",
    "slot_offset",
    "body_len",
    "flags",
    "boot_id",
    "slot_start_uptime_s",
)

FLAGS = (
    "ADMIN_VIEW",
    "CLOCK_VALID",
    "SLOT_MISSING",
    "SLOT_PARTIAL",
    "TRUNCATED",
    "PAGE_FORBIDDEN",
    "APPROX",
    "CONFIG_CHANGED",
    "STATS_CLEARED",
    "RATE_LIMITED",
    "PAGE_UNKNOWN",
)
FLAG_ADMIN_VIEW = 1 << 0
FLAG_SLOT_MISSING = 1 << 2
FLAG_PAGE_FORBIDDEN = 1 << 5
FLAG_RATE_LIMITED = 1 << 9
FLAG_PAGE_UNKNOWN = 1 << 10

FEATURES: dict[int, tuple[str | None, ...]] = {
    2: (
        "flood_dataprio",
        "flood_fair",
        "txq_expiry",
        "powersaving",
        "gps_sched",
        "cad",
        "int_thr",
        "loop_detect",
        "dedup_long",
        "fwd_off",
    ),
    3: (
        "flood_dataprio",
        None,
        "txq_expiry",
        "powersaving",
        "gps_sched",
        "cad",
        "int_thr",
        "loop_detect",
        "dedup_long",
        "fwd_off",
    ),
}

Fields = tuple[tuple[str, str], ...]

_P0_COMMON_A: Fields = (
    ("slot_start_unix", "I"),
    ("slot_len_s", "H"),
    ("duty_permille", "H"),
    ("sf", "B"),
    ("cr", "B"),
    ("bw_10hz", "H"),
    ("features", "H"),
    ("txq_expiry_s", "H"),
    ("noise_min_dbm", "b"),
    ("noise_avg_dbm", "b"),
    ("noise_max_dbm", "b"),
    ("entry_prefixes", "B"),
    ("budget_start_ms", "I"),
    ("budget_min_ms", "I"),
    ("budget_blocked_ms", "I"),
    ("tx_air_ms", "I"),
    ("rx_air_ms", "I"),
    ("tx_relay_flood_ds", "H"),
    ("tx_relay_direct_ds", "H"),
    ("tx_self_ds", "H"),
    ("tx_lgstats_ds", "H"),
    ("n_tx_relay_flood", "H"),
    ("n_tx_relay_direct", "H"),
    ("n_tx_self", "H"),
    ("drop_expired", "H"),
    ("drop_expired_ds", "H"),
    ("drop_rx_pool_full", "H"),
    ("drop_self_alloc", "H"),
)
_P0_COMMON_B: Fields = (
    ("tx_fail", "H"),
    ("cad_wait_ds", "H"),
    ("cad_events", "H"),
    ("cad_timeouts", "H"),
    ("rx_flood", "H"),
    ("rx_direct", "H"),
    ("rx_flood_dups", "H"),
    ("rx_crc_errors", "H"),
    ("batt_min_mv", "H"),
    ("batt_max_mv", "H"),
    ("slots_avail", "B"),
    ("queue_max", "B"),
)
P0_FIELDS: dict[int, Fields] = {
    # 90 bytes
    2: _P0_COMMON_A
    + (("drop_data_quota", "H"), ("drop_pool_evicted", "H"), ("drop_fair", "H"))
    + _P0_COMMON_B,
    # 94 bytes
    3: _P0_COMMON_A
    + (("drop_class_quota", "H"), ("drop_pool_evicted", "H"), ("lg_withheld", "H"))
    + _P0_COMMON_B
    + (("lg_modes", "H"), ("lg_withheld_ds", "H")),
}
LIMIT_MODES = ("off", "observe", "soft", "strict")
SUPPRESS_MODES = ("off", "observe", "on", "reserved")
SHED_MODES = ("off", "observe", "on", "reserved")

ROW_NAMES = ("dem", "dem_ds", "lost", "lost_ds", "wait_avg_q", "wait_max_q")
HOP_ROW = struct.Struct("<HHHHBB")  # 10 bytes
SCOPE_ROW = struct.Struct("<HHHHBBH")  # 12 bytes (+ lost_far)
HOP_CLASSES = ("F0", "F1", "F2_3", "F4_7", "F8P", "DIRECT", "SELF")
SCOPES = ("REGION", "UNSCOPED", "OTHER")
P1H = struct.Struct("<BB")

P2H = struct.Struct("<BBBBH")  # 6 bytes
HIST = struct.Struct("<HH")
HIST_BUCKETS = ("lt_10min", "lt_1h", "lt_6h", "ge_6h_or_unknown")
ADV = struct.Struct("<6sH")
REQC = struct.Struct("<BBH")

P3H = struct.Struct("<BBH")
TYPE_ROW = struct.Struct("<HH")
CHAN = struct.Struct("<BBH")

P4H = struct.Struct("<BBHHHHH")  # 12 bytes
ENTRY = struct.Struct("<3sBH")  # 6 bytes

# ---- spec_version 3 only ----
OOP_KINDS = ("ADVERT", "PEER", "ANON_REQ", "GRP_TXT", "GRP_DATA", "OTHER")
P5_FIELDS: Fields = (
    ("parts", "B"),
    ("cfg_bucket_s", "B"),
    ("cfg_refill_s", "H"),
    ("cfg_wait_pct", "H"),
    ("cfg_newflows", "B"),
    ("reserved", "B"),
    ("flows_now", "H"),
    ("flows_max", "H"),
    ("flows_created", "H"),
    ("flows_new_empty", "H"),
    ("flows_evicted", "H"),
    ("flows_limited", "H"),
    ("exempt", "H"),
    ("exempt_ds", "H"),
    ("in_profile", "H"),
    ("in_profile_ds", "H"),
    ("data_bucket2", "H"),
    ("out_profile", "H"),
    ("out_profile_ds", "H"),
    ("fallback_sent", "H"),
    ("fallback_sent_ds", "H"),
    ("fallback_cancelled", "H"),
    ("fallback_cancelled_ds", "H"),
    ("strict_dropped", "H"),
    ("strict_dropped_ds", "H"),
    ("refunds", "H"),
    ("refund_ds", "H"),
    ("fallback_wait_avg_q", "B"),
    ("fallback_wait_max_q", "B"),
)  # 52 bytes, then oop_by_kind
OOP_ROW = struct.Struct("<HH")
P5_PARTS = ("limiter",)

COPY_BUCKETS = ("c0", "c1", "c2", "c3", "c4", "c5p")
P6_FIELDS: Fields = (("parts", "B"), ("bridge_nbrs", "B"), ("relays_tracked", "H"))
P6_TAIL: Fields = (
    ("eligible", "H"),
    ("would_cancel_2", "H"),
    ("would_cancel_2_ds", "H"),
    ("would_cancel_3", "H"),
    ("would_cancel_3_ds", "H"),
    ("same_suppressed", "H"),
    ("same_suppressed_ds", "H"),
    ("same_suppressed_hop0", "H"),
    ("same_peer_not_relayed", "H"),
    ("taken_up_tracked", "H"),
    ("taken_up", "H"),
    ("local_relays", "H"),
    ("local_other_first_hop", "H"),
    ("bridge_nbrs_seen", "B"),
    ("reserved", "B"),
    ("bridge_max_permille", "H"),
    ("sector_copies_ignored", "H"),
    ("dedup_size", "H"),
    ("dedup_ttl_min", "H"),
    ("dedup_ttl_expiries", "H"),
    ("dedup_lru_evictions", "H"),
    ("dedup_oldest_min", "H"),
)
P6_PARTS = ("dedup", "redundancy_observe", "suppression")
U16 = struct.Struct("<H")

SHARE_CLASSES = ("CHAT", "REQ", "ADVERT", "DATA", "OTHER")
P7_HEAD: Fields = (
    ("parts", "B"),
    ("cfg_reserve", "B"),
    ("cfg_txq_expiry_s", "H"),
    ("reserve_hits", "H"),
    ("reserve_refused", "H"),
    ("reserve_refused_ds", "H"),
    ("evicted_for_rx", "H"),
    ("budget_bite_s", "H"),
)  # then 5 share rows
SHARE_ROW = struct.Struct("<HH")
P7_TAIL: Fields = (
    ("shed_l1_s", "H"),
    ("shed_l2_s", "H"),
    ("shed_would", "H"),
    ("shed_would_ds", "H"),
    ("shed_did", "H"),
    ("shed_did_ds", "H"),
    ("occ_avg_permille", "H"),
    ("occ_max_permille", "H"),
    ("shed_thr1_permille", "H"),
    ("shed_thr2_permille", "H"),
    ("expiry_drops", "H"),
    ("expiry_drops_ds", "H"),
    ("expiry_drops_far", "H"),
)
P7_PARTS = ("txq_expiry", "congestion", "shedding")

P8H = struct.Struct("<BBHH")  # 6 bytes
TALKER = struct.Struct("<BB6sHHH")  # 14 bytes

P9H = struct.Struct("<BBH")  # 4 bytes
NBR = struct.Struct("<BBHHbbbbbb")  # 12 bytes


def _st(fields: Fields) -> struct.Struct:
    return struct.Struct("<" + "".join(f for _, f in fields))


P0 = {v: _st(f) for v, f in P0_FIELDS.items()}


class DecodeError(ValueError):
    """The bytes are not a well-formed ``LG_STATS`` response."""


def build_request(slot_offset: int, page: int, nonce: int, version: int = REQUEST_VERSION) -> bytes:
    """The 8-byte request payload, request type byte first (after the timestamp)."""
    if not 0 <= slot_offset <= MAX_SLOT_OFFSET:
        raise ValueError(f"slot_offset out of range: {slot_offset}")
    if page not in PAGES:
        raise ValueError(f"page out of range: {page}")
    return REQ.pack(REQ_TYPE_LG_STATS, MAGIC, version, slot_offset, page, nonce & 0xFFFF)


def _list(
    body: bytes, off: int, count: int, st: struct.Struct
) -> tuple[list[tuple[Any, ...]], int]:
    end = off + count * st.size
    if end > len(body):
        raise DecodeError("list overruns body_len")
    return [st.unpack_from(body, off + i * st.size) for i in range(count)], end


def _fixed(body: bytes, off: int, fields: Fields, out: dict[str, Any]) -> int:
    """Fixed fields; trailing fields missing from a shorter body are left out (append-only rule)."""
    pos = off
    for name, fmt in fields:
        size = struct.calcsize("<" + fmt)
        if pos + size > len(body):
            break
        if name != "reserved":
            out[name] = struct.unpack_from("<" + fmt, body, pos)[0]
        pos += size
    return pos


def _head(body: bytes, st: struct.Struct) -> tuple[Any, ...]:
    if len(body) < st.size:
        raise DecodeError("page header overruns body_len")
    return st.unpack_from(body, 0)


def _bits(value: int, names: tuple[str | None, ...]) -> list[str]:
    return [n for i, n in enumerate(names) if n and value >> i & 1]


def decode(buf: bytes, tag_included: bool = True) -> dict[str, Any]:
    """Decode one ``LG_STATS`` response (the decrypted ``RESPONSE`` content).

    The buffer may be longer than the reply (zero padding to 16 bytes): bytes past
    the header plus ``body_len`` are ignored. The result is JSON-ready: ``magic``
    is hex, and ``tag`` is ``None`` when the caller had no tag.
    """
    if not tag_included:
        buf = b"\0\0\0\0" + bytes(buf)
    if len(buf) < HDR.size:
        raise DecodeError("shorter than the header")
    out: dict[str, Any] = dict(zip(HDR_NAMES, HDR.unpack_from(buf, 0), strict=True))
    if not tag_included:
        out["tag"] = None
    if out["magic"] != MAGIC:
        raise DecodeError("not an LG_STATS response")
    out["magic"] = MAGIC.hex()
    out["flag_names"] = _bits(out["flags"], FLAGS)
    v = out["version"]
    if v not in VERSIONS:
        return out  # unknown format: header only
    if HDR.size + out["body_len"] > len(buf):
        raise DecodeError("body_len beyond the received buffer")
    body = bytes(buf[HDR.size : HDR.size + out["body_len"]])
    if not body:
        return out  # SLOT_MISSING, PAGE_FORBIDDEN, RATE_LIMITED...
    page = out["page"]
    if page == 0:
        if len(body) < P0[2].size:
            raise DecodeError("page 0 body too short")
        _fixed(body, 0, P0_FIELDS[v], out)
        out["feature_names"] = _bits(out["features"], FEATURES[v])
        out["bw_khz"] = out["bw_10hz"] / 100
        out["budget_max_ms"] = 3600 * out["duty_permille"]
        out["refill_ms"] = out["slot_len_s"] * out["duty_permille"]
        if "lg_modes" in out:
            m = out["lg_modes"]
            out["modes"] = {
                "limit": LIMIT_MODES[m & 3],
                "suppress": SUPPRESS_MODES[m >> 2 & 3],
                "colocated": bool(m >> 4 & 1),
                "colocated_mode": "same" if m >> 5 & 1 else "sector",
                "congestion": bool(m >> 6 & 1),
                "shed": SHED_MODES[m >> 7 & 3],
            }
    elif page == 1:
        n_scope, n_hop = _head(body, P1H)
        rows, off = _list(body, P1H.size, n_scope, SCOPE_ROW)
        out["by_scope"] = {
            SCOPES[i]: dict(zip((*ROW_NAMES, "lost_far"), r, strict=True))
            for i, r in enumerate(rows[:3])
        }
        rows, off = _list(body, off, n_hop, HOP_ROW)
        out["by_hops"] = {
            HOP_CLASSES[i]: dict(zip(ROW_NAMES, r, strict=True)) for i, r in enumerate(rows[:7])
        }
    elif page == 2:
        n_adv, n_req, adv_err, req_err, lru_ev = _head(body, P2H)
        out.update(adv_err=adv_err, req_err=req_err, adv_lru_evictions=lru_ev)
        hist, off = _list(body, P2H.size, 4, HIST)
        out["advert_intervals"] = {
            HIST_BUCKETS[i]: {"count": c, "ds": d} for i, (c, d) in enumerate(hist)
        }
        advs, off = _list(body, off, n_adv, ADV)
        out["adverts"] = [{"pubkey_prefix": p.hex(), "count": c} for p, c in advs]
        reqs, off = _list(body, off, n_req, REQC)
        out["reqs"] = [{"dst_hash": d, "src_hash": s, "count": c} for d, s, c in reqs]
    elif page == 3:
        n_types, n_chans, chan_err = _head(body, P3H)
        out["chan_err_ds"] = chan_err
        types, off = _list(body, P3H.size, n_types, TYPE_ROW)
        # String keys: the payload type index, as it reads once serialised to JSON.
        out["by_type"] = {str(i): {"dem_ds": d, "lost": lost} for i, (d, lost) in enumerate(types)}
        chans, off = _list(body, off, n_chans, CHAN)
        out["channels"] = [
            {"chan_hash": h, "kind": "GRP_DATA" if k & 1 else "GRP_TXT", "dem_ds": d}
            for h, k, d in chans
        ]
    elif page == 4:
        n, _r, err, hop0, self_ds, direct, total = _head(body, P4H)
        out.update(
            err_bound_ds=err, hop0_ds=hop0, self_ds=self_ds, direct_ds=direct, total_ds=total
        )
        ents, off = _list(body, P4H.size, n, ENTRY)
        out["entries"] = [
            {"hash": h[: k & 3].hex(), "hash_len": k & 3, "dem_ds": d} for h, k, d in ents
        ]
    elif v >= 3 and page == 5:
        off = _fixed(body, 0, P5_FIELDS, out)
        rows, off = _list(body, off, len(OOP_KINDS), OOP_ROW)
        out["oop_by_kind"] = {OOP_KINDS[i]: {"count": c, "ds": d} for i, (c, d) in enumerate(rows)}
        out["part_names"] = _bits(out["parts"], P5_PARTS)
    elif v >= 3 and page == 6:
        off = _fixed(body, 0, P6_FIELDS, out)
        before, off = _list(body, off, 6, U16)
        within, off = _list(body, off, 6, U16)
        out["copies_before_tx"] = dict(zip(COPY_BUCKETS, (x for (x,) in before), strict=True))
        out["copies_3s"] = dict(zip(COPY_BUCKETS, (x for (x,) in within), strict=True))
        _fixed(body, off, P6_TAIL, out)
        out["part_names"] = _bits(out["parts"], P6_PARTS)
    elif v >= 3 and page == 7:
        off = _fixed(body, 0, P7_HEAD, out)
        rows, off = _list(body, off, len(SHARE_CLASSES), SHARE_ROW)
        out["shares"] = {
            SHARE_CLASSES[i]: {"sent_ds": s, "deferred": d} for i, (s, d) in enumerate(rows)
        }
        _fixed(body, off, P7_TAIL, out)
        out["part_names"] = _bits(out["parts"], P7_PARTS)
    elif v >= 3 and page == 8:
        n, _r, err, total = _head(body, P8H)
        out.update(err_bound_ds=err, total_ds=total)
        rows, off = _list(body, P8H.size, n, TALKER)
        out["talkers"] = [
            {
                "payload_type": t,
                "key": k[: m & 7].hex(),
                "key_len": m & 7,
                "path_hash_size": m >> 3 & 3,
                "limited": bool(m >> 5 & 1),
                "exempt_seen": bool(m >> 6 & 1),
                "dem_ds": d,
                "pkts": p,
                "oop": o,
            }
            for t, m, k, d, p, o in rows
        ]
    elif v >= 3 and page == 9:
        n, n_tracked, untracked = _head(body, P9H)
        out.update(n_tracked=n_tracked, frames_untracked=untracked)
        rows, off = _list(body, P9H.size, n, NBR)
        out["nbrs"] = [
            {
                "hash": h,
                "colocated_peer": bool(f & 1),
                "bridge": bool(f >> 1 & 1),
                "copies": c,
                "via_us": u,
                "snr_avg": sa / 4,
                "snr_min": sn / 4,
                "snr_max": sx / 4,
                "rssi_avg": ra,
                "rssi_min": rn,
                "rssi_max": rx,
            }
            for h, f, c, u, sa, sn, sx, ra, rn, rx in rows
        ]
    return out


# Fields of each ``parts`` bit of pages 5, 6 and 7 (spec sections 2.6 to 2.8). A
# field of a part whose bit is 0 is sent as 0 but means "not built", not "zero".
# Page 6 bit 2 (lot 12) will append its own fields; none are recorded yet.
PART_FIELDS: dict[int, dict[int, tuple[str, ...]]] = {
    5: {0: tuple(n for n, _ in P5_FIELDS if n not in ("parts", "reserved")) + ("oop_by_kind",)},
    6: {
        0: (
            "dedup_size",
            "dedup_ttl_min",
            "dedup_ttl_expiries",
            "dedup_lru_evictions",
            "dedup_oldest_min",
        ),
        1: ("bridge_nbrs", "relays_tracked", "copies_before_tx", "copies_3s")
        + tuple(n for n, _ in P6_TAIL if n != "reserved" and not n.startswith("dedup_")),
    },
    7: {
        0: ("cfg_txq_expiry_s", "expiry_drops", "expiry_drops_ds", "expiry_drops_far"),
        1: (
            "cfg_reserve",
            "reserve_hits",
            "reserve_refused",
            "reserve_refused_ds",
            "evicted_for_rx",
            "budget_bite_s",
            "shares",
        ),
        2: (
            "shed_l1_s",
            "shed_l2_s",
            "shed_would",
            "shed_would_ds",
            "shed_did",
            "shed_did_ds",
            "occ_avg_permille",
            "occ_max_permille",
            "shed_thr1_permille",
            "shed_thr2_permille",
        ),
    },
}


def drop_unbuilt_parts(decoded: dict[str, Any]) -> dict[str, Any]:
    """Remove the fields of every part whose ``parts`` bit is 0 (pages 5, 6 and 7).

    Not part of the reference decoder: ``decode`` keeps every field, as the golden
    vectors do. Callers that show a page apply this step so that a part the firmware
    does not build reads as absent rather than as zeros. Changes ``decoded`` in place
    and returns it.
    """
    parts = decoded.get("parts")
    groups = PART_FIELDS.get(decoded.get("page", -1))
    if groups is None or not isinstance(parts, int):
        return decoded
    for bit, names in groups.items():
        if not parts >> bit & 1:
            for name in names:
                decoded.pop(name, None)
    return decoded


def is_loomguard_firmware(firmware_version: str | None) -> bool:
    """A LoomGuard firmware reports a version containing ``-lg.``."""
    return bool(firmware_version) and "-lg." in str(firmware_version)
