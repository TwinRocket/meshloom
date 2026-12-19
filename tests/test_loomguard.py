"""LoomGuard block of the repeater dashboard: stats fetching rules, settings, routes."""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from meshcore import EventType

from app.models import LoomGuardSettingUpdate, LoomGuardStatsRequest
from app.radio import radio_manager
from app.repository import ChannelRepository, ContactRepository, RepeaterPaneCacheRepository
from app.routers import repeater_loomguard as routes
from app.routers.server_control import (
    _server_session_roles,
    reset_server_session_roles_for_tests,
)
from app.services import lg_stats, loomguard
from app.services import loomguard_settings as lgs

KEY_R = "ab" * 32
VECTORS = {
    v["name"]: v
    for v in json.loads(
        (Path(__file__).parent / "fixtures" / "lg_stats_v3_vectors.json").read_text("utf-8")
    )["vectors"]
}


def _reply(
    name: str,
    *,
    guest: bool = False,
    version: int | None = None,
    parts: dict[str, int] | None = None,
    slot_start: int | None = None,
    boot_id: int | None = None,
) -> str:
    """A vector as the meshcore library hands it over: hex without the 4-byte tag."""
    raw = bytearray(bytes.fromhex(VECTORS[name]["hex"]))
    if boot_id is not None:
        struct.pack_into("<I", raw, 12, boot_id)
    if slot_start is not None:
        struct.pack_into("<I", raw, 16, slot_start)
    if parts and name in parts:
        raw[lg_stats.HDR.size] = parts[name]  # the `parts` byte of pages 5 to 7
    if guest:
        flags = struct.unpack_from("<H", raw, 10)[0] & ~lg_stats.FLAG_ADMIN_VIEW
        struct.pack_into("<H", raw, 10, flags)
    if version is not None:
        raw[6] = version
    return bytes(raw[4:]).hex()


def _page_of(vector: str) -> int:
    return VECTORS[vector]["decoded"]["page"]


def _result(event_type=EventType.OK, payload=None):
    result = MagicMock()
    result.type = event_type
    result.payload = payload or {}
    return result


def _mock_mc():
    mc = MagicMock()
    mc.commands = MagicMock()
    mc.commands.add_contact = AsyncMock(return_value=_result(EventType.OK))
    mc.commands.send_binary_req = AsyncMock(
        return_value=_result(EventType.MSG_SENT, {"expected_ack": b"\x01\x02\x03\x04"})
    )
    mc.wait_for_event = AsyncMock(return_value=None)
    mc.stop_auto_message_fetching = AsyncMock()
    mc.start_auto_message_fetching = AsyncMock()
    return mc


async def _insert_repeater(public_key: str = KEY_R, direct: bool = True, name: str = "LG"):
    await ContactRepository.upsert(
        {
            "public_key": public_key,
            "name": name,
            "type": 2,
            "flags": 0,
            "direct_path": "" if direct else None,
            "direct_path_len": 0 if direct else -1,
            "direct_path_hash_mode": 0 if direct else -1,
            "last_advert": None,
            "lat": None,
            "lon": None,
            "last_seen": None,
            "on_radio": False,
            "last_contacted": None,
            "first_seen": None,
        }
    )
    contact = await ContactRepository.get_by_key(public_key)
    assert contact is not None
    return contact


@pytest.fixture(autouse=True)
def _reset():
    prev = radio_manager._meshcore
    loomguard.reset_loomguard_state_for_tests()
    reset_server_session_roles_for_tests()
    yield
    radio_manager._meshcore = prev
    loomguard.reset_loomguard_state_for_tests()
    reset_server_session_roles_for_tests()


class FakeRepeater:
    """Answers ``_request_page`` from a table page -> vector name (None = silence)."""

    def __init__(
        self,
        answers: dict[int, str | None],
        per_page: dict[int, dict[str, Any]] | None = None,
        **reply_kwargs: Any,
    ) -> None:
        self.answers = answers
        self.per_page = per_page or {}
        self.reply_kwargs = reply_kwargs
        self.asked: list[tuple[int, int]] = []

    async def __call__(self, mc, contact, slot_offset: int, page: int):
        self.asked.append((slot_offset, page))
        name = self.answers.get(page)
        if name is None:
            return None
        return {"data": _reply(name, **{**self.reply_kwargs, **self.per_page.get(page, {})})}


def _run(fake: FakeRepeater):
    mc = _mock_mc()
    return (
        patch.object(radio_manager, "_meshcore", mc),
        patch("app.services.loomguard._request_page", new=fake),
        patch("app.services.loomguard.asyncio.sleep", new_callable=AsyncMock),
    )


ALL_PAGES = {
    0: "page0_v3",
    1: "page1",
    2: "page2_admin",
    3: "page3",
    4: "page4",
    5: "page5",
    6: "page6",
    7: "page7",
    8: "page8_admin",
    9: "page9",
}


def _hours(out) -> dict[int, list[int]]:
    """Slot start -> pages kept."""
    return {h.slot_start_uptime_s: [p.page for p in h.pages] for h in out.hours}


async def _fetch(contact, fake, slot=1, pages=None):
    a, b, c = _run(fake)
    with a, b, c:
        return await loomguard.fetch_stats(contact, slot, pages)


class TestStats:
    @pytest.mark.asyncio
    async def test_admin_reads_every_page_after_page_0(self, test_db):
        contact = await _insert_repeater()
        fake = FakeRepeater(ALL_PAGES)
        out = await _fetch(contact, fake)
        assert [p for _, p in fake.asked] == list(range(10))
        assert out.outcome == "ok"
        assert out.admin_view is True
        assert out.boot_id == 305441741
        assert out.slot_start_uptime_s == 7200
        assert [p.status for p in out.pages] == ["ok"] * 10
        assert [n["hash"] for n in out.pages[9].data["nbrs"]] == [0x3C, 0xA1, 0x52, 0x07]
        cached = await RepeaterPaneCacheRepository.get_all(KEY_R)
        assert "loomguard_stats" in cached

    @pytest.mark.asyncio
    async def test_unbuilt_parts_show_nothing_rather_than_zeros(self, test_db):
        # The lot 6 follow-up firmware: page 6 dedup only, page 7 txq.expiry only.
        contact = await _insert_repeater()
        fake = FakeRepeater(ALL_PAGES, parts={"page6": 0x01, "page7": 0x01})
        out = await _fetch(contact, fake, pages=[6, 7])
        by_page = {p.page: p.data or {} for p in out.pages}
        assert "dedup_ttl_expiries" in by_page[6]
        assert "copies_before_tx" not in by_page[6]
        assert "would_cancel_3" not in by_page[6]
        assert "bridge_nbrs" not in by_page[6]
        assert "expiry_drops" in by_page[7]
        assert "shares" not in by_page[7]
        assert "reserve_hits" not in by_page[7]
        assert "shed_would" not in by_page[7]
        assert "occ_avg_permille" not in by_page[7]

    @pytest.mark.asyncio
    async def test_confirmed_guest_login_wins_over_a_remembered_admin_view(self, test_db):
        contact = await _insert_repeater()
        await _fetch(contact, FakeRepeater(ALL_PAGES), pages=[0])  # ADMIN_VIEW remembered
        _server_session_roles[KEY_R] = "guest"
        fake = FakeRepeater(ALL_PAGES, guest=True)
        out = await _fetch(contact, fake, pages=[2, 3])
        assert [p for _, p in fake.asked] == [3]
        assert {p.page: p.skip_reason for p in out.pages}[2] == "admin_only"

    @pytest.mark.asyncio
    async def test_remembered_admin_view_counts_without_a_known_role(self, test_db):
        contact = await _insert_repeater()
        await _fetch(contact, FakeRepeater(ALL_PAGES), pages=[0])
        fake = FakeRepeater(ALL_PAGES)
        await _fetch(contact, fake, pages=[2])
        assert [p for _, p in fake.asked] == [2]

    @pytest.mark.asyncio
    async def test_guest_reads_page_0_only(self, test_db):
        contact = await _insert_repeater()
        fake = FakeRepeater(ALL_PAGES, guest=True)
        out = await _fetch(contact, fake)
        assert fake.asked == [(1, 0)]
        assert out.admin_view is False
        assert [p.page for p in out.pages] == [0]

    @pytest.mark.asyncio
    async def test_guest_never_asks_admin_pages(self, test_db):
        contact = await _insert_repeater()
        _server_session_roles[KEY_R] = "guest"
        fake = FakeRepeater(ALL_PAGES, guest=True)
        out = await _fetch(contact, fake, pages=[2, 3, 8])
        assert [p for _, p in fake.asked] == [3]
        by_page = {p.page: p for p in out.pages}
        assert by_page[2].skip_reason == "admin_only"
        assert by_page[8].skip_reason == "admin_only"
        assert by_page[3].status == "ok"

    @pytest.mark.asyncio
    async def test_guest_reads_page_9_in_direct(self, test_db):
        contact = await _insert_repeater()
        _server_session_roles[KEY_R] = "guest"
        fake = FakeRepeater(ALL_PAGES, guest=True)
        out = await _fetch(contact, fake, pages=[9])
        assert [p for _, p in fake.asked] == [9]
        assert out.pages[0].status == "ok"

    @pytest.mark.asyncio
    async def test_guest_by_flood_gets_page_0_only(self, test_db):
        contact = await _insert_repeater(direct=False)
        _server_session_roles[KEY_R] = "guest"
        fake = FakeRepeater(ALL_PAGES, guest=True)
        out = await _fetch(contact, fake, pages=[0, 1])
        assert [p for _, p in fake.asked] == [0]
        assert {p.page: p.skip_reason for p in out.pages}[1] == "flood_guest"

    @pytest.mark.asyncio
    async def test_guest_pages_merge_into_the_same_slot(self, test_db):
        contact = await _insert_repeater()
        _server_session_roles[KEY_R] = "guest"
        fake = FakeRepeater(ALL_PAGES, guest=True)
        await _fetch(contact, fake, pages=[0])
        out = await _fetch(contact, fake, pages=[1])
        assert _hours(out) == {7200: [0, 1]}

    @pytest.mark.asyncio
    async def test_rate_limited_page_keeps_what_was_shown(self, test_db):
        contact = await _insert_repeater()
        _server_session_roles[KEY_R] = "guest"
        await _fetch(contact, FakeRepeater({0: "page0_v3"}, guest=True), pages=[0])
        limited = FakeRepeater({3: "rate_limited"})
        out = await _fetch(contact, limited, slot=1, pages=[3])
        assert out.outcome == "rate_limited"
        assert {p.page: p.status for p in out.pages} == {3: "rate_limited"}
        assert _hours(out) == {7200: [0]}

    @pytest.mark.asyncio
    async def test_rate_limited_holds_for_ten_minutes(self, test_db):
        contact = await _insert_repeater()
        fake = FakeRepeater({0: "rate_limited"})
        out = await _fetch(contact, fake, slot=0)
        assert out.outcome == "rate_limited"
        assert out.rate_limited_until is not None
        held = loomguard.rate_limited_until(KEY_R)
        assert held == out.rate_limited_until

        again = FakeRepeater(ALL_PAGES)
        out2 = await _fetch(contact, again)
        assert again.asked == []
        assert out2.outcome == "rate_limited"
        assert out2.rate_limited_until == held

        assert loomguard.rate_limited_until(KEY_R, now=held + 1) is None

    @pytest.mark.asyncio
    async def test_rate_limited_stops_the_sweep(self, test_db):
        contact = await _insert_repeater()
        fake = FakeRepeater({0: "page0_v3", 1: "rate_limited"})
        out = await _fetch(contact, fake)
        assert [p for _, p in fake.asked] == [0, 1]
        assert {p.page: p.skip_reason for p in out.pages}[2] == "stopped"

    @pytest.mark.asyncio
    async def test_page_unknown_is_not_asked_again_in_the_same_boot(self, test_db):
        contact = await _insert_repeater()
        answers = {**ALL_PAGES, 5: "page_unknown"}
        fake = FakeRepeater(answers)
        out = await _fetch(contact, fake)
        assert 5 in out.unbuilt_pages
        fake.asked.clear()
        out2 = await _fetch(contact, fake)
        assert 5 not in [p for _, p in fake.asked]
        assert {p.page: p.skip_reason for p in out2.pages}[5] == "unbuilt"

    @pytest.mark.asyncio
    async def test_v2_firmware_skips_pages_5_to_9(self, test_db):
        contact = await _insert_repeater()
        fake = FakeRepeater(
            {0: "page0_v2_same_slot", 1: "page1", 2: "page2_admin", 3: "page3", 4: "page4"}
        )
        out = await _fetch(contact, fake)
        assert [p for _, p in fake.asked] == [0, 1, 2, 3, 4]
        assert out.spec_version == 2
        assert set(out.unbuilt_pages) >= {5, 6, 7, 8, 9}

    @pytest.mark.asyncio
    async def test_firmware_without_page_9(self, test_db):
        contact = await _insert_repeater()
        fake = FakeRepeater({**ALL_PAGES, 9: "page_unknown"})
        out = await _fetch(contact, fake)
        assert out.outcome == "ok"
        assert 9 in out.unbuilt_pages
        assert {p.page: p.status for p in out.pages}[9] == "unknown"

    # --- the slot rolls over between two pages (spec 1.6 and 3.4) ---------------

    @pytest.mark.asyncio
    async def test_slot_roll_over_inside_a_sweep(self, test_db):
        contact = await _insert_repeater()
        later = {"slot_start": 10800}
        fake = FakeRepeater(ALL_PAGES, per_page=dict.fromkeys(range(4, 10), later))
        out = await _fetch(contact, fake)
        # Page 4 tells the slot changed; the pages after it are not asked.
        assert [p for _, p in fake.asked] == [0, 1, 2, 3, 4]
        assert out.outcome == "partial"
        assert out.slot_start_uptime_s == 7200
        by_page = {p.page: p for p in out.pages}
        assert [by_page[p].status for p in range(4)] == ["ok"] * 4
        assert by_page[4].status == "slot_changed" and by_page[4].data is None
        assert {by_page[p].skip_reason for p in range(5, 10)} == {"slot_changed"}
        for page in out.pages:
            if page.data:
                assert (page.data["boot_id"], page.data["slot_start_uptime_s"]) == (
                    305441741,
                    7200,
                )
        cached = await loomguard._cached_stats(KEY_R)
        assert cached is not None
        assert _hours(cached) == {7200: [0, 1, 2, 3]}

    @pytest.mark.asyncio
    async def test_restart_inside_a_sweep(self, test_db):
        contact = await _insert_repeater()
        rebooted = {"boot_id": 0x0BADF00D}
        fake = FakeRepeater(ALL_PAGES, per_page=dict.fromkeys(range(2, 10), rebooted))
        out = await _fetch(contact, fake)
        assert [p for _, p in fake.asked] == [0, 1, 2]
        assert out.boot_id == 305441741
        assert {p.page: p.status for p in out.pages}[2] == "slot_changed"
        assert out.hours == []  # the hours of the boot before are gone

    # --- every hour kept apart ---------------------------------------------------

    @pytest.mark.asyncio
    async def test_hours_do_not_overwrite_each_other(self, test_db):
        contact = await _insert_repeater()
        _server_session_roles[KEY_R] = "guest"
        current = FakeRepeater(ALL_PAGES, guest=True, slot_start=10800)
        await _fetch(contact, current, slot=0, pages=[0, 3])
        await _fetch(contact, FakeRepeater(ALL_PAGES, guest=True), slot=1, pages=[0])
        out = await _fetch(contact, FakeRepeater(ALL_PAGES, guest=True), slot=1, pages=[5])
        assert _hours(out) == {10800: [0, 3], 7200: [0, 5]}
        cached = await loomguard._cached_stats(KEY_R)
        assert cached is not None
        assert _hours(cached) == {10800: [0, 3], 7200: [0, 5]}
        for hour in cached.hours:
            for page in hour.pages:
                assert page.data is not None and page.fetched_at
                assert page.data["slot_start_uptime_s"] == hour.slot_start_uptime_s

    @pytest.mark.asyncio
    async def test_hours_the_repeater_dropped_go(self, test_db):
        contact = await _insert_repeater()
        for start in (0, 3600, 7200, 10800):
            out = await _fetch(contact, FakeRepeater(ALL_PAGES, slot_start=start), pages=[0])
        assert list(_hours(out)) == [10800, 7200, 3600]

    @pytest.mark.asyncio
    async def test_a_restart_drops_the_hours_of_the_boot_before(self, test_db):
        contact = await _insert_repeater()
        await _fetch(contact, FakeRepeater(ALL_PAGES), pages=[0])
        rebooted = FakeRepeater(ALL_PAGES, boot_id=0x0BADF00D, slot_start=0)
        out = await _fetch(contact, rebooted, slot=0, pages=[0])
        assert [(h.boot_id, h.slot_start_uptime_s) for h in out.hours] == [(0x0BADF00D, 0)]

    @pytest.mark.asyncio
    async def test_a_header_only_reply_of_another_boot_drops_them_too(self, test_db):
        contact = await _insert_repeater()
        await _fetch(contact, FakeRepeater(ALL_PAGES), pages=[0])
        out = await _fetch(contact, FakeRepeater({0: "slot_missing"}, boot_id=7), slot=2, pages=[0])
        assert out.pages[0].status == "slot_missing"
        assert out.hours == []

    @pytest.mark.asyncio
    async def test_failures_are_not_kept_as_results(self, test_db):
        contact = await _insert_repeater()
        await _fetch(contact, FakeRepeater(ALL_PAGES), pages=[0, 1])
        out = await _fetch(contact, FakeRepeater({3: "page3"}), pages=[0, 3])
        assert {p.page: p.status for p in out.pages} == {0: "no_reply", 3: "ok"}
        assert _hours(out) == {7200: [0, 1, 3]}
        silent = await _fetch(contact, FakeRepeater({}), pages=[5])
        assert silent.outcome == "no_reply"
        assert silent.slot_start_uptime_s is None
        assert _hours(silent) == {7200: [0, 1, 3]}
        row = (await RepeaterPaneCacheRepository.get_all(KEY_R))["loomguard_stats"]["data"]
        assert "pages" not in row
        assert {p["status"] for hour in row["hours"] for p in hour["pages"]} == {"ok"}

    def test_a_cut_page_does_not_replace_a_whole_one(self):
        def page(body_len: int, at: int) -> loomguard.LoomGuardStatsPage:
            data = {"boot_id": 1, "slot_start_uptime_s": 7200, "body_len": body_len}
            return loomguard.LoomGuardStatsPage(page=3, status="ok", data=data, fetched_at=at)

        kept = loomguard._merge_hours([], [page(0, 1)], 1)
        assert kept[0].pages[0].fetched_at == 1
        kept = loomguard._merge_hours(kept, [page(40, 2)], 1)
        kept = loomguard._merge_hours(kept, [page(0, 3)], 1)
        assert kept[0].pages[0].fetched_at == 2

    @pytest.mark.asyncio
    async def test_a_held_refresh_returns_every_hour(self, test_db):
        contact = await _insert_repeater()
        await _fetch(contact, FakeRepeater(ALL_PAGES, slot_start=10800), slot=0, pages=[0])
        await _fetch(contact, FakeRepeater(ALL_PAGES), pages=[0])
        loomguard._rate_limited_until[KEY_R] = 2**31
        out = await _fetch(contact, FakeRepeater(ALL_PAGES), slot=0)
        assert (out.outcome, out.slot_offset, out.pages) == ("rate_limited", 0, [])
        assert _hours(out) == {10800: [0], 7200: [0]}

    @pytest.mark.asyncio
    async def test_a_cache_of_a_single_hour_is_read_by_its_page_headers(self, test_db):
        contact = await _insert_repeater()
        out = await _fetch(contact, FakeRepeater(ALL_PAGES), pages=[0, 1])
        old = out.model_dump(exclude={"hours"})
        old["pages"].append({"page": 3, "status": "no_reply"})
        await RepeaterPaneCacheRepository.put(KEY_R, loomguard.STATS_PANE, old)
        later = await _fetch(contact, FakeRepeater(ALL_PAGES, slot_start=10800), slot=0, pages=[3])
        assert _hours(later) == {10800: [3], 7200: [0, 1]}

    @pytest.mark.asyncio
    async def test_unknown_version_is_header_only(self, test_db):
        contact = await _insert_repeater()
        fake = FakeRepeater({0: "page0_v3"}, version=9)
        out = await _fetch(contact, fake, pages=[0])
        assert out.pages[0].status == "decode_error"
        assert out.pages[0].data is not None and out.pages[0].data["version"] == 9

    @pytest.mark.asyncio
    async def test_silence(self, test_db):
        contact = await _insert_repeater()
        fake = FakeRepeater({})
        out = await _fetch(contact, fake)
        assert out.outcome == "no_reply"
        assert fake.asked == [(1, 0)]

    @pytest.mark.asyncio
    async def test_two_silences_end_the_sweep(self, test_db):
        contact = await _insert_repeater()
        fake = FakeRepeater({0: "page0_v3"})
        out = await _fetch(contact, fake)
        assert [p for _, p in fake.asked] == [0, 1, 2]
        assert out.outcome == "partial"

    @pytest.mark.asyncio
    async def test_request_bytes_and_type(self, test_db):
        contact = await _insert_repeater()
        mc = _mock_mc()
        mc.wait_for_event = AsyncMock(
            return_value=_result(
                EventType.BINARY_RESPONSE, {"tag": "01020304", "data": _reply("page0_v3")}
            )
        )
        with (
            patch.object(radio_manager, "_meshcore", mc),
            patch("app.services.loomguard.asyncio.sleep", new_callable=AsyncMock),
        ):
            out = await loomguard.fetch_stats(contact, 2, [0])
        assert out.pages[0].status == "ok"
        call = mc.commands.send_binary_req.await_args
        assert call.args[1].value == 0xA0
        data = call.kwargs["data"]
        assert len(data) == 7 and data[:5] == b"LG\x03\x02\x00"
        assert mc.wait_for_event.await_args.kwargs["attribute_filters"] == {"tag": "01020304"}


class TestTalkers:
    @pytest.mark.asyncio
    async def test_candidates(self, test_db):
        await _insert_repeater("55" + "00" * 31, name="Dest")
        await _insert_repeater("66" + "11" * 31, name="Src")
        await _insert_repeater("c1c2" + "22" * 30, name="FirstHop")
        page8 = lg_stats.decode(bytes.fromhex(VECTORS["page8_admin"]["hex"]))
        with patch.object(ChannelRepository, "get_all", AsyncMock(return_value=[])):
            await loomguard.annotate_page(page8)
        txt = page8["talkers"][0]
        assert [c["name"] for c in txt["candidates"]["destination"]] == ["Dest"]
        assert [c["name"] for c in txt["candidates"]["source"]] == ["Src"]
        grp = page8["talkers"][2]
        assert [c["name"] for c in grp["candidates"]["first_repeater"]] == ["FirstHop"]

    @pytest.mark.asyncio
    async def test_other_pages_name_nodes_and_channels(self, test_db):
        await _insert_repeater("c1c2" + "22" * 30, name="FirstHop")
        await _insert_repeater("a1a2a3a4a5a6" + "33" * 26, name="Advertiser")
        await _insert_repeater("11" + "44" * 31, name="Dest")
        await _insert_repeater("3c" + "55" * 31, name="Neighbour")
        pages = {
            name: lg_stats.decode(bytes.fromhex(VECTORS[name]["hex"]))
            for name in ("page1", "page2_admin", "page3", "page4", "page9")
        }
        channel = MagicMock(key="00" * 16)
        channel.name = "#demo"
        hash_byte = f"{pages['page3']['channels'][0]['chan_hash']:02x}"
        with (
            patch.object(ChannelRepository, "get_all", AsyncMock(return_value=[channel])),
            patch("app.services.loomguard.channel_key_hash_byte", return_value=hash_byte),
        ):
            for decoded in pages.values():
                await loomguard.annotate_page(decoded)

        def names(row, role):
            return [c["name"] for c in row["candidates"][role]]

        assert names(pages["page2_admin"]["adverts"][0], "node") == ["Advertiser"]
        assert names(pages["page2_admin"]["reqs"][0], "destination") == ["Dest"]
        assert names(pages["page3"]["channels"][0], "channel") == ["#demo"]
        assert names(pages["page3"]["channels"][1], "channel") == []
        assert names(pages["page4"]["entries"][0], "first_repeater") == ["FirstHop"]
        assert names(pages["page9"]["nbrs"][0], "node") == ["Neighbour"]

    @pytest.mark.asyncio
    async def test_many_matches_keep_their_total_and_the_latest_heard(self, test_db):
        for i in range(12):
            key = f"55{i:02x}" + "00" * 30
            await _insert_repeater(key, name=f"Node {i}")
            await ContactRepository.upsert(
                {"public_key": key, "name": f"Node {i}", "type": 2, "last_seen": 1000 + i}
            )
        page4 = {"page": 4, "entries": [{"hash": "55"}, {"hash": "55"}]}
        with patch.object(
            ContactRepository,
            "list_by_key_prefix",
            AsyncMock(side_effect=ContactRepository.list_by_key_prefix),
        ) as lookup:
            await loomguard.annotate_page(page4)
        assert lookup.await_count == 1
        entry = page4["entries"][1]
        names = [c["name"] for c in entry["candidates"]["first_repeater"]]
        assert names == [f"Node {i}" for i in range(11, 3, -1)]
        assert entry["candidate_totals"]["first_repeater"] == 12

    @pytest.mark.asyncio
    async def test_a_failed_lookup_keeps_the_figures(self, test_db):
        page4 = {"page": 4, "entries": [{"hash": "55", "dem_ds": 3}]}
        with patch.object(
            ContactRepository, "list_by_key_prefix", AsyncMock(side_effect=RuntimeError("locked"))
        ):
            await loomguard._annotate([page4])
        assert page4["entries"][0]["dem_ds"] == 3


class TestSettingsCatalogue:
    @pytest.mark.parametrize(
        ("key", "value", "expected"),
        [
            ("flood.limit", "ON", "on"),
            ("flood.limit", "off", "off"),
            ("flood.limit.dm", "off", "off"),
            ("flood.limit", "observe", "observe"),  # a firmware up to lg.2 takes it
            ("flood.limit", "SOFT", "soft"),  # accepted, a firmware up to lg.2 takes it
            ("flood.limit.bucket", "15", "15"),
            ("txq.expiry", "0", "0"),
            ("txq.expiry", "30", "30"),
            ("gps.minbatt", "0", "0"),
            ("flood.colocated", "a1,B2C3,a1", "a1,b2c3"),
            ("flood.colocated", "none", "none"),
            ("powersaving", "on", "on"),
        ],
    )
    def test_valid(self, key, value, expected):
        assert lgs.validate_value(key, value) == expected

    @pytest.mark.parametrize(
        ("key", "value", "code"),
        [
            ("flood.limit", "hard", "loomguard_setting_invalid"),
            ("flood.limit.bucket", "4", "loomguard_setting_invalid"),
            ("flood.limit.bucket", "15 x", "loomguard_setting_invalid"),
            ("txq.expiry", "10", "loomguard_setting_invalid"),
            ("flood.colocated", "abc", "loomguard_setting_invalid"),
            ("flood.colocated", "a1,a2,a3,a4,a5,a6,a7", "loomguard_setting_invalid"),
            ("flood.dedup", "1", "loomguard_setting_read_only"),
            ("flood.unknown", "1", "loomguard_setting_unknown"),
            ("flood.limit", "soft\nreboot", "loomguard_setting_invalid"),
        ],
    )
    def test_invalid(self, key, value, code):
        with pytest.raises(lgs.SettingValueError) as exc:
            lgs.validate_value(key, value)
        assert exc.value.code == code

    def test_commands(self):
        assert lgs.set_command("flood.limit", "soft") == "set flood.limit soft"
        assert lgs.set_command("powersaving", "on") == "powersaving on"
        assert lgs.read_command("powersaving") == "powersaving"

    @pytest.mark.parametrize(
        ("key", "reply", "expected"),
        [
            ("flood.limit", "> soft", ("value", "soft")),
            ("gps.sched", "auto (on)", ("value", "auto (on)")),
            ("flood.limit", "??: flood.limit", ("absent", None)),
            (
                "flood.shed",
                "Error, flood.shed not available on this firmware",
                ("unavailable", None),
            ),
            ("powersaving", "on", ("value", "on")),
            ("powersaving", "Unknown command", ("absent", None)),
            ("flood.limit", None, ("no_reply", None)),
        ],
    )
    def test_classify_read(self, key, reply, expected):
        assert lgs.classify_read(key, reply) == expected

    @pytest.mark.parametrize(
        ("reply", "expected"),
        [
            ("OK", ("ok", None)),
            ("OK - takes effect after reboot", ("ok", "takes effect after reboot")),
            ("Error, out of range", ("error", "Error, out of range")),
            ("unknown config: flood.shed", ("absent", "unknown config: flood.shed")),
            ("on - Immediate effect", ("ok", "Immediate effect")),
            ("off", ("ok", None)),
            ("(no response - command may have been processed)", ("no_reply", None)),
        ],
    )
    def test_classify_set(self, reply, expected):
        assert lgs.classify_set(reply) == expected

    def test_lg_list(self):
        page = lgs.parse_lg_list("12 vars\nflood.limit=soft\nflood.limit.bucket=15\n... next:2")
        assert page is not None
        assert page.total == 12
        assert page.values == {"flood.limit": "soft", "flood.limit.bucket": "15"}
        assert page.next_index == 2
        assert lgs.parse_lg_list("no vars") == lgs.LgListPage(0, {}, None)
        assert lgs.parse_lg_list("Unknown command") is None

    def test_form_value(self):
        assert lgs.form_value("gps.sched", "auto (on)") == "auto"


def _cli(replies: dict[str, str | None]):
    async def fake(contact, operation_name, commands):
        return {field: replies.get(cmd) for cmd, field in commands}

    return fake


class TestSettingsService:
    @pytest.mark.asyncio
    async def test_lg_list_hides_unknown_keys(self, test_db):
        contact = await _insert_repeater()
        replies = {
            "lg list": "3 vars\nflood.limit=soft\nflood.limit.bucket=15\n... next:2",
            "lg list 2": "3 vars\nflood.dedup.ttl=30",
            "powersaving": "off",
        }
        with patch("app.services.loomguard.batch_cli_fetch", side_effect=_cli(replies)):
            out = await loomguard.read_settings(contact)
        assert out.source == "lg_list"
        keys = [s.key for s in out.settings]
        assert keys == ["flood.limit", "flood.limit.bucket", "flood.dedup.ttl", "powersaving"]
        assert "flood.shed" not in keys

    @pytest.mark.asyncio
    async def test_a_lost_page_is_named_and_keeps_the_cached_full_list(self, test_db):
        contact = await _insert_repeater()
        full: dict[str, str | None] = {
            "lg list": "3 vars\nflood.limit=on\nflood.congestion=on\n... next:2",
            "lg list 2": "3 vars\nflood.dedup.ttl=30",
            "powersaving": "off",
        }
        with patch("app.services.loomguard.batch_cli_fetch", side_effect=_cli(full)):
            await loomguard.read_settings(contact)
        before = await RepeaterPaneCacheRepository.get_all(KEY_R)

        lost = full | {"lg list 2": None}
        with patch("app.services.loomguard.batch_cli_fetch", side_effect=_cli(lost)):
            out = await loomguard.read_settings(contact)
        assert out.unanswered == ["flood.dedup.ttl"]
        assert await RepeaterPaneCacheRepository.get_all(KEY_R) == before

        # Nothing cached to name them: every known key not read, never a silent short list.
        await RepeaterPaneCacheRepository.clear(KEY_R)
        with patch("app.services.loomguard.batch_cli_fetch", side_effect=_cli(lost)):
            out = await loomguard.read_settings(contact)
        assert "flood.dedup.ttl" in out.unanswered
        assert not {"flood.limit", "flood.congestion", "powersaving"} & set(out.unanswered)

    @pytest.mark.asyncio
    async def test_later_pages_use_the_route_the_first_batch_stored(self, test_db):
        contact = await _insert_repeater()
        await ContactRepository.update_direct_path(KEY_R, "dd", 1, 0)
        contact = await ContactRepository.get_by_key(KEY_R) or contact
        routes: list[str | None] = []

        async def _batch(target, _name, commands):
            routes.append(target.direct_path)
            if len(routes) == 1:
                await ContactRepository.update_direct_path(KEY_R, "bb", 1, 0)
                return {"list": "2 vars\nflood.limit=on\n... next:1"}
            return {field: "2 vars\nflood.dedup.ttl=30" for _, field in commands}

        with patch("app.services.loomguard.batch_cli_fetch", side_effect=_batch):
            await loomguard.read_settings(contact)
        assert routes == ["dd", "bb", "bb"]

    @pytest.mark.asyncio
    async def test_get_fallback(self, test_db):
        contact = await _insert_repeater()
        replies: dict[str, str | None] = {"lg list": "Unknown command"}
        for spec in lgs.CATALOGUE:
            replies[lgs.read_command(spec.key)] = f"??: {spec.key}"
        replies["get flood.limit"] = "> strict"
        replies["get flood.shed"] = "Error, flood.shed not available on this firmware"
        with patch("app.services.loomguard.batch_cli_fetch", side_effect=_cli(replies)):
            out = await loomguard.read_settings(contact)
        assert out.source == "get"
        assert [(s.key, s.value) for s in out.settings] == [("flood.limit", "strict")]
        assert out.settings[0].operator_only_values == ["strict"]
        assert out.settings[0].values == ["off", "observe", "soft", "strict"]
        assert out.settings[0].default == "soft"

    @pytest.mark.asyncio
    async def test_lg3_limiter_choices(self, test_db):
        contact = await _insert_repeater()
        replies = {
            "lg list": "2 vars\nflood.limit=observe\nflood.limit.bucket=15",
            "powersaving": "off",
        }
        with patch("app.services.loomguard.batch_cli_fetch", side_effect=_cli(replies)):
            out = await loomguard.read_settings(contact)
        limit = out.settings[0]
        # A pre-release -lg.3-rc.1 may still report observe: shown as read, not offered.
        assert (limit.key, limit.value) == ("flood.limit", "observe")
        assert limit.values == ["off", "on"]
        assert limit.default == "on"
        assert limit.operator_only_values == []
        assert "flood.limit.wait" not in [s.key for s in out.settings]

    @pytest.mark.asyncio
    async def test_keys_removed_in_lg3_rc4_are_hidden(self, test_db):
        """From -lg.3-rc.4 these keys answer like any unknown key: no row, no error."""
        contact = await _insert_repeater()
        removed = (
            "flood.suppress",
            "flood.colocated",
            "flood.colocated.mode",
            "flood.congestion.reserve",
            "flood.shed",
            "txq.expiry",
            "flood.limit.bucket",
            "flood.limit.refill",
            "flood.limit.newflows",
            "gps.periodmode",
            "gps.timeout",
            "gps.minbatt",
            "gps.moved",
        )
        replies = {"lg list": "Unknown command", "powersaving": "off"}
        replies |= {f"get {spec.key}": f"??: {spec.key}" for spec in lgs.CATALOGUE}
        replies |= {"get flood.limit": "> on", "get flood.congestion": "> on"}
        with patch("app.services.loomguard.batch_cli_fetch", side_effect=_cli(replies)):
            out = await loomguard.read_settings(contact)
        assert [s.key for s in out.settings] == ["flood.limit", "flood.congestion", "powersaving"]
        assert not {s.key for s in out.settings} & set(removed)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("listed", "values"),
        [
            ("1 vars\ngps.sched=on", ["on", "off"]),
            ("2 vars\ngps.sched=on\ngps.periodmode=time", ["on", "off", "auto"]),
            ("1 vars\ngps.sched=auto (off)", ["on", "off", "auto"]),
        ],
    )
    async def test_gps_auto_is_offered_only_to_older_firmware(self, test_db, listed, values):
        """``auto`` went away in -lg.3-rc.4, together with ``gps.periodmode``."""
        contact = await _insert_repeater()
        replies = {"lg list": listed, "powersaving": "off"}
        with patch("app.services.loomguard.batch_cli_fetch", side_effect=_cli(replies)):
            out = await loomguard.read_settings(contact)
        by_key = {s.key: s for s in out.settings}
        assert by_key["gps.sched"].values == values
        assert by_key["gps.sched"].default == ("auto" if "auto" in values else "on")

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("replies", "shown"),
        [
            ({"flood.limit": "on", "flood.limit.dm": "off"}, "off"),  # from -lg.3-rc.5
            ({"flood.limit": "on"}, None),  # -lg.3-rc.4: an unknown key
            # -lg.2 answers the value of flood.limit to any flood.limit.* key it lacks.
            ({"flood.limit": "off", "flood.limit.wait": "250", "flood.limit.dm": "off"}, None),
            ({"flood.limit": "soft", "flood.limit.dm": "soft"}, None),
        ],
    )
    async def test_dm_limit_is_shown_only_by_a_firmware_that_has_it(self, test_db, replies, shown):
        contact = await _insert_repeater()
        cli: dict[str, str | None] = {"lg list": "Unknown command", "powersaving": "off"}
        cli |= {f"get {spec.key}": f"??: {spec.key}" for spec in lgs.CATALOGUE}
        cli |= {f"get {key}": f"> {value}" for key, value in replies.items()}
        with patch("app.services.loomguard.batch_cli_fetch", side_effect=_cli(cli)):
            out = await loomguard.read_settings(contact)
        by_key = {s.key: s for s in out.settings}
        if shown is None:
            assert "flood.limit.dm" not in by_key
        else:
            setting = by_key["flood.limit.dm"]
            assert (setting.value, setting.values, setting.default) == (shown, ["off", "on"], "on")

    @pytest.mark.asyncio
    async def test_legacy_limiter_detected_by_the_wait_key(self, test_db):
        contact = await _insert_repeater()
        replies = {
            "lg list": "3 vars\nflood.limit=observe\nflood.limit.wait=250",
            "powersaving": "off",
        }
        with patch("app.services.loomguard.batch_cli_fetch", side_effect=_cli(replies)):
            out = await loomguard.read_settings(contact)
        by_key = {s.key: s for s in out.settings}
        assert by_key["flood.limit"].values == ["off", "observe", "soft", "strict"]
        assert by_key["flood.limit.wait"].value == "250"

    @pytest.mark.asyncio
    async def test_write_limiter_reads_the_wait_key_back(self, test_db):
        contact = await _insert_repeater()
        sent = AsyncMock(return_value=MagicMock(response="OK"))
        replies = {
            "get flood.limit": "> on",
            "get flood.limit.wait": "unknown config: flood.limit.wait",
        }
        with (
            patch("app.services.loomguard.send_contact_cli_command", sent),
            patch("app.services.loomguard.batch_cli_fetch", side_effect=_cli(replies)),
        ):
            out = await loomguard.write_setting(contact, "flood.limit", "on")
        assert sent.await_args.args[1] == "set flood.limit on"
        assert out.outcome == "ok"
        assert [s.key for s in out.settings] == ["flood.limit"]
        assert out.settings[0].values == ["off", "on"]

    def test_retired_values_reply_is_an_error(self):
        assert lgs.classify_set("Error, soft and strict are retired, use on") == (
            "error",
            "Error, soft and strict are retired, use on",
        )

    @pytest.mark.asyncio
    async def test_non_admin_is_refused(self, test_db):
        contact = await _insert_repeater()
        _server_session_roles[KEY_R] = "guest"
        with pytest.raises(HTTPException) as exc:
            await loomguard.read_settings(contact)
        assert exc.value.status_code == 403
        with pytest.raises(HTTPException):
            await loomguard.write_setting(contact, "flood.limit", "soft")

    @pytest.mark.asyncio
    async def test_write_validates_before_the_radio(self, test_db):
        contact = await _insert_repeater()
        send = AsyncMock()
        with patch("app.services.loomguard.send_contact_cli_command", send):
            with pytest.raises(HTTPException) as exc:
                await loomguard.write_setting(contact, "flood.limit.bucket", "1000")
        assert exc.value.status_code == 400
        send.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_write_of_an_unknown_key_reads_nothing_back(self, test_db):
        contact = await _insert_repeater()
        send = AsyncMock(return_value=MagicMock(response="unknown config: flood.limit.dm off"))
        read = AsyncMock()
        with (
            patch("app.services.loomguard.send_contact_cli_command", send),
            patch("app.services.loomguard.batch_cli_fetch", read),
        ):
            out = await loomguard.write_setting(contact, "flood.limit.dm", "off")
        assert out.outcome == "absent"
        assert out.settings == []
        read.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_write_powersaving_rereads_gps_sched(self, test_db):
        contact = await _insert_repeater()
        send = AsyncMock(return_value=MagicMock(response="on - Immediate effect"))
        replies = {"powersaving": "on", "get gps.sched": "> auto (on)"}
        with (
            patch("app.services.loomguard.send_contact_cli_command", send),
            patch("app.services.loomguard.batch_cli_fetch", side_effect=_cli(replies)),
            patch("app.services.loomguard.asyncio.sleep", new_callable=AsyncMock),
        ):
            out = await loomguard.write_setting(contact, "powersaving", "on")
        assert send.await_args.args[1] == "powersaving on"
        assert out.outcome == "ok"
        assert out.message == "Immediate effect"
        assert [(s.key, s.value) for s in out.settings] == [
            ("powersaving", "on"),
            ("gps.sched", "auto (on)"),
        ]


class TestRoutes:
    @pytest.mark.asyncio
    async def test_not_a_repeater(self, test_db):
        await ContactRepository.upsert({"public_key": "cd" * 32, "name": "x", "type": 1})
        with (
            patch("app.routers.repeater_loomguard.radio_manager.require_connected"),
            pytest.raises(HTTPException) as exc,
        ):
            await routes.repeater_loomguard_stats("cd" * 32, LoomGuardStatsRequest())
        assert exc.value.status_code == 400

    @pytest.mark.asyncio
    async def test_held_refresh_needs_no_radio(self, test_db):
        await _insert_repeater()
        loomguard._rate_limited_until[KEY_R] = 2**31
        connected = MagicMock(side_effect=AssertionError("radio touched"))
        with patch("app.routers.repeater_loomguard.radio_manager.require_connected", connected):
            out = await routes.repeater_loomguard_stats(KEY_R, None)
        assert out.outcome == "rate_limited"

    def test_request_model_bounds(self):
        with pytest.raises(ValueError):
            LoomGuardStatsRequest(slot_offset=3)
        with pytest.raises(ValueError):
            LoomGuardStatsRequest(pages=[10])
        with pytest.raises(ValueError):
            LoomGuardStatsRequest(pages=list(range(10)) + [0])
        assert LoomGuardStatsRequest(pages=list(range(10))).pages == list(range(10))
        with pytest.raises(ValueError):
            LoomGuardSettingUpdate(key="flood.limit", value="x" * 81)

    def test_routes(self):
        """Their permission is checked for every route by test_auth_route_coverage."""
        paths = {getattr(r, "path", "") for r in routes.router.routes}
        for suffix in ("loomguard-stats", "loomguard-settings", "loomguard-settings/set"):
            assert f"/contacts/{{public_key}}/repeater/{suffix}" in paths
