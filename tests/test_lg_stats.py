"""LG_STATS decoder against the golden vectors of the LoomGuard specification.

Provenance: tests/fixtures/lg_stats_v3_vectors.json is a byte-for-byte copy of the
golden vectors of the LoomGuard ``LG_STATS`` specification, spec_version 3, as
published with the firmware (generated there with the reference decoder). sha256
below. To update, copy the file again and change the hash; never edit the copy to
make a test pass. A failure is a divergence between Meshloom and the firmware's
specification: report it.
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path
from typing import Any

import pytest

from app.services import lg_stats
from app.services.lg_stats import DecodeError, build_request, decode, is_loomguard_firmware

VECTORS_PATH = Path(__file__).parent / "fixtures" / "lg_stats_v3_vectors.json"
VECTORS_SHA256 = "47eb54c603a72777bb2b31cf67b3e4e2e8ec7353396f2cdc1eaae198af9d85db"
VECTORS: dict[str, Any] = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
BY_NAME: dict[str, dict[str, Any]] = {v["name"]: v for v in VECTORS["vectors"]}
DECODED = [v for v in VECTORS["vectors"] if "decoded" in v]


def _raw(name: str) -> bytes:
    return bytes.fromhex(BY_NAME[name]["hex"])


def _json(value: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(value))


def test_vectors_are_an_unedited_copy() -> None:
    digest = hashlib.sha256(VECTORS_PATH.read_bytes()).hexdigest()
    assert digest == VECTORS_SHA256, (
        "copy changed: re-copy from the LoomGuard specification and update the hash"
    )
    assert VECTORS["spec_version"] == 3


@pytest.mark.parametrize("vector", DECODED, ids=[v["name"] for v in DECODED])
def test_golden_vector(vector: dict[str, Any]) -> None:
    raw = bytes.fromhex(vector["hex"])
    assert len(raw) == vector["len"]
    assert _json(decode(raw)) == vector["decoded"]


@pytest.mark.parametrize("vector", DECODED, ids=[v["name"] for v in DECODED])
def test_without_tag_as_the_meshcore_library_gives_it(vector: dict[str, Any]) -> None:
    raw = bytes.fromhex(vector["hex"])[4:]
    expected = dict(vector["decoded"], tag=None)
    assert _json(decode(raw, tag_included=False)) == expected


@pytest.mark.parametrize("vector", DECODED, ids=[v["name"] for v in DECODED])
def test_zero_padding_to_16_bytes_is_ignored(vector: dict[str, Any]) -> None:
    raw = bytes.fromhex(vector["hex"])
    padded = raw + b"\0" * (-len(raw) % 16 or 16)
    assert _json(decode(padded)) == vector["decoded"]


def test_request_vector() -> None:
    assert build_request(1, 5, 0xBEEF) == _raw("request_p5_slot1")


def test_request_refuses_out_of_range() -> None:
    with pytest.raises(ValueError):
        build_request(3, 0, 1)
    with pytest.raises(ValueError):
        build_request(0, 10, 1)


def test_request_accepts_page_9() -> None:
    assert build_request(1, 9, 1)[5] == 9


def test_v2_and_v3_replies_of_the_same_slot() -> None:
    v3 = decode(_raw("page0_v3"))
    v2 = decode(_raw("page0_v2_same_slot"))
    assert (v2["version"], v3["version"]) == (2, 3)
    assert (v2["boot_id"], v2["slot_start_uptime_s"]) == (v3["boot_id"], v3["slot_start_uptime_s"])
    assert "modes" not in v2 and "lg_withheld" not in v2
    assert v2["drop_fair"] == 0
    assert v3["modes"]["limit"] == "soft"


@pytest.mark.parametrize(
    ("name", "flag"),
    [
        ("rate_limited", "RATE_LIMITED"),
        ("page_forbidden", "PAGE_FORBIDDEN"),
        ("slot_missing", "SLOT_MISSING"),
        ("page_unknown", "PAGE_UNKNOWN"),
    ],
)
def test_header_only_replies(name: str, flag: str) -> None:
    out = decode(_raw(name))
    assert out["body_len"] == 0
    assert flag in out["flag_names"]


def test_clock_not_valid() -> None:
    raw = bytearray(_raw("page0_v3"))
    struct.pack_into("<H", raw, 10, 0x0001)  # ADMIN_VIEW only
    out = decode(bytes(raw))
    assert "CLOCK_VALID" not in out["flag_names"]


def test_unknown_version_reads_the_header_only() -> None:
    raw = bytearray(_raw("page0_v3"))
    raw[6] = 4
    out = decode(bytes(raw))
    assert out["version"] == 4
    assert out["flag_names"] == ["ADMIN_VIEW", "CLOCK_VALID"]
    assert "slot_start_unix" not in out


def test_unknown_version_still_shows_rate_limited() -> None:
    raw = bytearray(_raw("rate_limited"))
    raw[6] = 9
    assert "RATE_LIMITED" in decode(bytes(raw))["flag_names"]


def test_wrong_magic() -> None:
    raw = bytearray(_raw("page1"))
    raw[4] = ord("X")
    with pytest.raises(DecodeError):
        decode(bytes(raw))


def test_shorter_than_the_header() -> None:
    with pytest.raises(DecodeError):
        decode(_raw("page1")[:19])


def test_buffer_shorter_than_body_len() -> None:
    with pytest.raises(DecodeError):
        decode(_raw("page1")[:-1])


def test_overrunning_list() -> None:
    raw = bytearray(_raw("page8_admin"))
    raw[20] = 9  # n_talkers beyond the body
    with pytest.raises(DecodeError):
        decode(bytes(raw))


def test_page8_truncated_keeps_five_talkers() -> None:
    out = decode(_raw("page8_truncated"))
    assert "TRUNCATED" in out["flag_names"]
    assert len(out["talkers"]) == 5


def test_page7_shorter_than_known_fields_leaves_them_absent() -> None:
    raw = bytearray(_raw("page7"))
    body_len = 14 + 20 + 6  # head, the 5 shares, then 3 of the tail fields
    raw[9] = body_len
    out = decode(bytes(raw[: 20 + body_len]))
    assert out["shed_l1_s"] == 0 and "shed_would" in out
    assert "shed_did" not in out
    assert "expiry_drops" not in out


def test_page6_shorter_than_known_fields_leaves_them_absent() -> None:
    raw = bytearray(_raw("page6"))
    body_len = 4 + 24 + 10  # head, both histograms, then 5 tail fields
    raw[9] = body_len
    out = decode(bytes(raw[: 20 + body_len]))
    assert "would_cancel_3_ds" in out
    assert "dedup_size" not in out


def test_appended_fields_are_ignored() -> None:
    """Append-only rule: unknown trailing bytes of a fixed page do not break decoding."""
    raw = bytearray(_raw("page7"))
    raw[9] += 4
    out = decode(bytes(raw) + b"\x01\x02\x03\x04")
    assert out == dict(decode(_raw("page7")), body_len=raw[9])


@pytest.mark.parametrize(("name", "key"), [("page5", "parts"), ("page9", "nbrs")])
def test_pages_5_to_9_are_v3_only(name: str, key: str) -> None:
    raw = bytearray(_raw(name))
    raw[6] = 2
    out = decode(bytes(raw))
    assert key not in out


def test_v3_only_pages_constant() -> None:
    assert frozenset({5, 6, 7, 8, 9}) == lg_stats.V3_ONLY_PAGES
    assert tuple(range(10)) == lg_stats.PAGES


# --- page 9: neighbours (spec section 2.9b) ------------------------------------------

P9_N_NBRS = lg_stats.HDR.size  # n_nbrs, the first body byte


def _page9_with(n_nbrs: int, *, truncated: bool = False) -> bytes:
    raw = bytearray(_raw("page9"))
    body_len = lg_stats.P9H.size + n_nbrs * lg_stats.NBR.size
    raw[P9_N_NBRS] = n_nbrs
    raw[9] = body_len
    if truncated:
        flags = struct.unpack_from("<H", raw, 10)[0] | 1 << 4  # TRUNCATED
        struct.pack_into("<H", raw, 10, flags)
    return bytes(raw[: lg_stats.HDR.size + body_len])


def test_page9_complete() -> None:
    out = decode(_raw("page9"))
    assert out["n_tracked"] == 4 and out["frames_untracked"] == 0
    assert [n["hash"] for n in out["nbrs"]] == [0x3C, 0xA1, 0x52, 0x07]
    assert [n["bridge"] for n in out["nbrs"]] == [False, False, True, False]
    assert out["nbrs"][1]["colocated_peer"] is True
    assert (out["nbrs"][0]["snr_min"], out["nbrs"][0]["rssi_max"]) == (7.5, -95)


def test_page9_truncated_keeps_the_first_neighbours() -> None:
    out = decode(_page9_with(2, truncated=True))
    assert "TRUNCATED" in out["flag_names"]
    assert out["nbrs"] == decode(_raw("page9"))["nbrs"][:2]


def test_page9_empty() -> None:
    out = decode(_page9_with(0))
    assert out["nbrs"] == []
    assert out["n_tracked"] == 4


def test_page9_overrunning_list() -> None:
    raw = bytearray(_raw("page9"))
    raw[P9_N_NBRS] = 5  # one neighbour beyond the body
    with pytest.raises(DecodeError):
        decode(bytes(raw))


def test_page9_shorter_than_its_header() -> None:
    raw = bytearray(_raw("page9"))
    raw[9] = 2
    with pytest.raises(DecodeError):
        decode(bytes(raw[:22]))


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("v1.19.0-lg.1", True),
        ("v1.18.0-lg.12 (Build: 2026)", True),
        ("v1.19.0", False),
        ("v1.19.0-lgx", False),
        (None, False),
        ("", False),
    ],
)
def test_is_loomguard_firmware(version: str | None, expected: bool) -> None:
    assert is_loomguard_firmware(version) is expected


def test_admin_pages_constant() -> None:
    assert {2, 8} == lg_stats.ADMIN_PAGES


# --- parts: a bit at 0 means "not built", so its fields are dropped -----------------

PARTS_OFFSET = lg_stats.HDR.size  # first body byte, with the tag included


def _with_parts(name: str, parts: int) -> bytes:
    raw = bytearray(_raw(name))
    raw[PARTS_OFFSET] = parts
    return bytes(raw)


def test_decode_itself_keeps_every_field_of_an_unbuilt_part() -> None:
    # The reference decoder is unchanged: the vectors stay the source of truth.
    out = decode(_with_parts("page6", 0x01))
    assert out["parts"] == 1
    assert "eligible" in out and "copies_before_tx" in out


def test_every_part_field_is_a_decoded_field() -> None:
    for vector, page in (("page5", 5), ("page6", 6), ("page7", 7)):
        decoded = decode(_raw(vector))
        for names in lg_stats.PART_FIELDS[page].values():
            assert set(names) <= set(decoded), (vector, set(names) - set(decoded))


def test_page6_with_dedup_only() -> None:
    out = lg_stats.drop_unbuilt_parts(decode(_with_parts("page6", 0x01)))
    assert out["part_names"] == ["dedup"]
    for name in ("dedup_size", "dedup_ttl_min", "dedup_ttl_expiries", "dedup_oldest_min"):
        assert name in out
    for name in (
        "bridge_nbrs",
        "relays_tracked",
        "copies_before_tx",
        "copies_3s",
        "eligible",
        "would_cancel_2",
        "would_cancel_3_ds",
        "same_suppressed",
        "taken_up",
        "local_relays",
        "bridge_nbrs_seen",
        "bridge_max_permille",
        "sector_copies_ignored",
    ):
        assert name not in out, name


def test_page7_with_txq_expiry_only() -> None:
    out = lg_stats.drop_unbuilt_parts(decode(_with_parts("page7", 0x01)))
    assert out["part_names"] == ["txq_expiry"]
    for name in ("cfg_txq_expiry_s", "expiry_drops", "expiry_drops_ds", "expiry_drops_far"):
        assert name in out
    for name in (
        "cfg_reserve",
        "reserve_hits",
        "reserve_refused",
        "evicted_for_rx",
        "budget_bite_s",
        "shares",
        "shed_l1_s",
        "shed_did_ds",
        "occ_avg_permille",
        "occ_max_permille",
        "shed_thr1_permille",
        "shed_thr2_permille",
    ):
        assert name not in out, name


def test_page7_with_congestion_but_no_shedding() -> None:
    out = lg_stats.drop_unbuilt_parts(decode(_with_parts("page7", 0x03)))
    assert "shares" in out and "cfg_reserve" in out
    assert "shed_would" not in out and "occ_avg_permille" not in out


def test_page5_limiter_not_built() -> None:
    out = lg_stats.drop_unbuilt_parts(decode(_with_parts("page5", 0x00)))
    assert out["part_names"] == []
    assert "flows_now" not in out and "oop_by_kind" not in out and "cfg_bucket_s" not in out


@pytest.mark.parametrize("name", ["page0_v3", "page5", "page6", "page7", "page8_admin"])
def test_fully_built_pages_are_left_alone(name: str) -> None:
    assert lg_stats.drop_unbuilt_parts(decode(_raw(name))) == decode(_raw(name))
