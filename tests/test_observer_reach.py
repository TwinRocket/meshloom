import asyncio
import hashlib
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from app.decoder import outgoing_group_text_packet_hash
from app.models import ContactUpsert, Message
from app.path_utils import calculate_packet_hash, canonical_packet_hash
from app.repository import (
    AmbiguousPublicKeyPrefixError,
    MessageRepository,
    RawPacketRepository,
)
from app.services.meshloom_community import CommunityUpstreamError
from app.services.observer_reach import (
    ParsedReach,
    get_packet_observer_reach,
    get_packet_observer_reach_counts,
    hops_from_path_json,
    parse_batch_observations,
    parse_batch_reach,
    parse_directory_observers,
    parse_packet_observations,
    parse_packet_reach,
    path_from_path_json,
    payload_sealed,
    reset_observer_reach_cache,
    resolve_origin_coords,
)


def _group_text_packet(channel_key: bytes, timestamp: int, text: str) -> bytes:
    from app.decoder import encrypt_group_text

    payload = encrypt_group_text(channel_key, timestamp, text, 0)
    return bytes([0x15, 0x00]) + payload


class TestOutgoingGroupTextHash:
    def test_matches_incoming_flood_packet(self):
        channel_key = hashlib.sha256(b"#testchannel").digest()[:16]
        timestamp = 1_700_000_000
        text = "Alice: Hello world"
        raw = _group_text_packet(channel_key, timestamp, text)
        incoming = calculate_packet_hash(raw)
        outgoing = outgoing_group_text_packet_hash(channel_key.hex(), timestamp, text)
        assert outgoing == incoming
        assert canonical_packet_hash(outgoing) == incoming

    def test_utf8_over_max_waits_for_echo(self):
        channel_key = hashlib.sha256(b"#testchannel").digest()[:16]
        text = "A" * 200
        assert outgoing_group_text_packet_hash(channel_key.hex(), 1_700_000_000, text) is None


class TestPathJsonHops:
    def test_list_and_json_string(self):
        assert hops_from_path_json(["aa", "bb", "cc"]) == 3
        assert hops_from_path_json('["aa","bb"]') == 2
        assert hops_from_path_json("[]") == 0
        assert hops_from_path_json("{") is None
        assert path_from_path_json(["aa", "bb", "cc"]) == ["aa", "bb", "cc"]
        assert path_from_path_json('["AA","bb"]') == ["aa", "bb"]
        assert path_from_path_json([{"prefix": "1A2B"}]) == ["1a2b"]
        assert path_from_path_json("{") is None


class TestObservationParsers:
    def test_packet_detail_observations(self):
        parsed = parse_packet_observations(
            {
                "observations": [
                    {
                        "observer_id": "obs-1",
                        "observer_name": "Lyon",
                        "snr": -4.5,
                        "path_json": ["ab", "cd"],
                    }
                ]
            }
        )
        assert len(parsed) == 1
        assert parsed[0].observer_id == "obs-1"
        assert parsed[0].hops == 2
        assert parsed[0].path == ("ab", "cd")
        assert parsed[0].snr == -4.5

    def test_stats_shaped_observers_use_path_field(self):
        parsed = parse_packet_observations(
            {
                "observers": [
                    {
                        "name": "Lyon",
                        "public_key": "aa" * 32,
                        "path": ["ab", "cd"],
                        "hops": 2,
                    }
                ]
            }
        )
        assert len(parsed) == 1
        assert parsed[0].observer_name == "Lyon"
        assert parsed[0].hops == 2
        assert parsed[0].path == ("ab", "cd")
        assert parsed[0].is_mlc is False

    def test_is_mlc_true_only_when_explicit(self):
        parsed = parse_packet_observations(
            {
                "observers": [
                    {"name": "Lyon", "isMLC": True},
                    {"name": "Paris", "isMLC": False},
                    {"name": "OldStats"},
                ]
            }
        )
        assert [item.is_mlc for item in parsed] == [True, False, False]

    def test_is_mlc_stays_exact_with_members_and_upstream_mixed(self):
        """Lot G: upstream observers now share real IATAs with members.

        Same packet, same region: only the member keeps the Meshloom mark, an
        upstream observer (pubkey or neutral ``obs-`` id) never gains it, and a
        member heard twice keeps it.
        """
        from app.services.observer_reach import _dedup_entries

        member = "aa" * 32
        upstream = "bb" * 32
        parsed = parse_packet_observations(
            {
                "observers": [
                    {"observer_id": member, "public_key": member, "name": "Member", "isMLC": True},
                    {"observer_id": upstream, "public_key": upstream, "name": "Upstream"},
                    {"observer_id": "obs-0123456789abcdef", "name": "Neutral", "isMLC": False},
                    {
                        "observer_id": member,
                        "public_key": member,
                        "name": "Member",
                        "path_json": ["ab"],
                    },
                ]
            }
        )
        entries = {entry.name: entry.isMLC for entry in _dedup_entries(parsed, {})}
        assert entries == {"Member": True, "Upstream": False, "Neutral": False}

    def test_batch_results(self):
        parsed = parse_batch_observations(
            {
                "results": {
                    "aabbccddeeff0011": [
                        {"observer_id": "a", "path_json": []},
                        {"observer_id": "b", "path_json": ["11"]},
                    ]
                }
            }
        )
        assert parsed is not None
        assert len(parsed["AABBCCDDEEFF0011"]) == 2

    def test_batch_rejects_ingest_shaped_body(self):
        assert parse_batch_observations({"accepted": 2}) is None

    def test_batch_count_only_payload(self):
        parsed = parse_batch_observations(
            {"results": {"aabbccddeeff0011": {"observation_count": 4}}}
        )
        assert parsed is not None
        assert len(parsed["AABBCCDDEEFF0011"]) == 4

    def test_missing_sealed_is_not_final(self):
        assert payload_sealed({"observers": []}) is False
        assert parse_packet_reach({"observers": [{"observer_id": "a"}]}).sealed is False
        parsed = parse_batch_reach(
            {"results": {"aabbccddeeff0011": {"observers": [{"observer_id": "a"}]}}}
        )
        assert parsed is not None
        assert parsed["AABBCCDDEEFF0011"].sealed is False

    def test_per_hash_sealed_true(self):
        reach = parse_packet_reach(
            {
                "observers": [{"observer_id": "a"}],
                "sealed": True,
            }
        )
        assert len(reach.observations) == 1
        assert reach.sealed is True

    def test_batch_entry_sealed_true(self):
        parsed = parse_batch_reach(
            {
                "results": {
                    "aabbccddeeff0011": {
                        "observers": [{"observer_id": "a"}],
                        "sealed": True,
                    }
                }
            }
        )
        assert parsed is not None
        assert parsed["AABBCCDDEEFF0011"].sealed is True
        assert len(parsed["AABBCCDDEEFF0011"].observations) == 1

    def test_observers_join(self):
        geos = parse_directory_observers(
            {
                "observers": [
                    {
                        "id": "obs-1",
                        "name": "Lyon",
                        "lat": 45.75,
                        "lon": 4.85,
                        "public_key": "a" * 64,
                    },
                    {"id": "obs-2", "name": "Null Island", "lat": 0.0, "lon": 0.0},
                ]
            }
        )
        assert geos["obs-1"].lat == 45.75
        assert geos["obs-2"].lat is None


class TestObserverReachPersistence:
    @pytest.mark.asyncio
    async def test_channel_echo_writes_hash_on_outgoing_row(self, test_db):
        from app.services.messages import create_outgoing_channel_message, handle_duplicate_message

        channel_key = hashlib.sha256(b"#echo").digest()[:16].hex().upper()
        timestamp = 1_700_000_111
        text = "Bob: ping"

        broadcasts: list[object] = []
        message = await create_outgoing_channel_message(
            conversation_key=channel_key,
            text=text,
            sender_timestamp=timestamp,
            received_at=timestamp,
            sender_name="Bob",
            sender_key=None,
            channel_name="#echo",
            broadcast_fn=lambda *args, **kwargs: broadcasts.append((args, kwargs)),
        )
        assert message is not None
        assert message.packet_hash
        assert message.observer_reach_eligible is True

        await handle_duplicate_message(
            packet_id=None,
            msg_type="CHAN",
            conversation_key=channel_key,
            text=text,
            sender_timestamp=timestamp,
            outgoing=True,
            path="aa",
            received_at=timestamp + 1,
            path_len=1,
            broadcast_fn=lambda *args, **kwargs: None,
            packet_hash="AABBCCDDEEFF0011",
            observer_reach_eligible=True,
        )
        stored = await MessageRepository.get_by_id(message.id)
        assert stored is not None
        assert stored.packet_hash == "AABBCCDDEEFF0011"

    @pytest.mark.asyncio
    async def test_priv_flood_stays_eligible_after_raw_purge(self, test_db):
        msg_id = await MessageRepository.create(
            msg_type="PRIV",
            text="hello",
            conversation_key="ab" * 32,
            sender_timestamp=1_700_000_000,
            received_at=1_700_000_000,
            outgoing=False,
            packet_hash="AABBCCDDEEFF0011",
            observer_reach_eligible=True,
        )
        assert msg_id is not None
        packet_id, _is_new = await RawPacketRepository.create(
            b"\x15\x00payload", timestamp=1_700_000_000
        )
        await RawPacketRepository.mark_decrypted(packet_id, msg_id)
        await RawPacketRepository.purge_linked_to_messages()
        stored = await MessageRepository.get_by_id(msg_id)
        assert stored is not None
        assert stored.observer_reach_eligible is True
        assert stored.packet_hash == "AABBCCDDEEFF0011"
        assert stored.packet_id is None

    @pytest.mark.asyncio
    async def test_flood_hash_survives_later_direct_echo(self, test_db):
        msg_id = await MessageRepository.create(
            msg_type="PRIV",
            text="hello",
            conversation_key="ab" * 32,
            sender_timestamp=1_700_000_000,
            received_at=1_700_000_000,
            outgoing=True,
            packet_hash="AAAAAAAAAAAAAAA1",
            observer_reach_eligible=True,
        )
        assert msg_id is not None
        stored_hash, stored_eligible = await MessageRepository.apply_observer_reach(
            msg_id,
            packet_hash="BBBBBBBBBBBBBBB2",
            observer_reach_eligible=True,
            hash_is_flood=False,
        )
        assert stored_hash == "AAAAAAAAAAAAAAA1"
        assert stored_eligible is True

    @pytest.mark.asyncio
    async def test_direct_then_flood_prefers_flood_hash(self, test_db):
        msg_id = await MessageRepository.create(
            msg_type="PRIV",
            text="hello",
            conversation_key="ab" * 32,
            sender_timestamp=1_700_000_000,
            received_at=1_700_000_000,
            outgoing=True,
        )
        assert msg_id is not None
        stored_hash, stored_eligible = await MessageRepository.apply_observer_reach(
            msg_id,
            packet_hash="BBBBBBBBBBBBBBB2",
            observer_reach_eligible=True,
            hash_is_flood=False,
        )
        assert stored_hash == "BBBBBBBBBBBBBBB2"
        assert stored_eligible is True
        stored_hash, stored_eligible = await MessageRepository.apply_observer_reach(
            msg_id,
            packet_hash="AAAAAAAAAAAAAAA1",
            observer_reach_eligible=True,
            hash_is_flood=True,
        )
        assert stored_hash == "AAAAAAAAAAAAAAA1"
        assert stored_eligible is True

    @pytest.mark.asyncio
    async def test_eligible_stays_true_when_later_echo_passes_false(self, test_db):
        msg_id = await MessageRepository.create(
            msg_type="PRIV",
            text="hello",
            conversation_key="ab" * 32,
            sender_timestamp=1_700_000_000,
            received_at=1_700_000_000,
            outgoing=True,
            observer_reach_eligible=True,
        )
        assert msg_id is not None
        _, stored_eligible = await MessageRepository.apply_observer_reach(
            msg_id,
            observer_reach_eligible=False,
            hash_is_flood=False,
        )
        assert stored_eligible is True


class TestObserverReachGate:
    @pytest.mark.asyncio
    async def test_community_off_asks_nobody(self, test_db):
        reset_observer_reach_cache()
        with patch(
            "app.services.directory._community_directory_data", new=AsyncMock()
        ) as directory_data:
            counts = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
            detail = await get_packet_observer_reach("AABBCCDDEEFF0011")
        assert counts.directory_enabled is False
        assert counts.counts == {}
        assert detail.directory_enabled is False
        assert detail.observer_count == 0
        directory_data.assert_not_called()

    @pytest.mark.asyncio
    async def test_eight_hex_hash_is_400(self, test_db):
        with pytest.raises(HTTPException) as exc:
            await get_packet_observer_reach("deadbeef")
        assert exc.value.status_code == 400

    @pytest.mark.asyncio
    async def test_detail_includes_hop_path_and_origin(self, test_db):
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            if path.endswith("/observations"):
                return {
                    "results": {
                        "AABBCCDDEEFF0011": {
                            "observations": [
                                {
                                    "observer_id": "obs-1",
                                    "observer_name": "Lyon",
                                    "snr": -4.5,
                                    "path_json": ["ab", "cd"],
                                }
                            ]
                        }
                    }
                }
            if path.endswith("/observers"):
                return {"observers": [{"id": "obs-1", "name": "Lyon", "lat": 45.75, "lon": 4.85}]}
            return {}

        with (
            patch(
                "app.services.directory._community_directory_data",
                side_effect=fake_data,
            ),
            patch(
                "app.services.observer_reach.resolve_origin_coords",
                new=AsyncMock(return_value=(45.76, 4.83)),
            ),
        ):
            result = await get_packet_observer_reach("AABBCCDDEEFF0011")

        assert result.observers[0].path == ["ab", "cd"]
        assert result.observers[0].hops == 2
        assert result.origin_available is True
        assert result.origin_lat == 45.76
        assert result.origin_lon == 4.83

    @pytest.mark.asyncio
    async def test_ambiguous_origin_prefix_is_skipped(self, test_db):
        message = Message(
            id=1,
            type="CHAN",
            conversation_key="cc" * 16,
            text="hi",
            received_at=1,
            sender_key="aabbccddeeff",
            outgoing=False,
        )
        with (
            patch(
                "app.services.observer_reach.ContactRepository.get_by_key",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "app.services.observer_reach.ContactRepository.get_by_key_or_prefix",
                new=AsyncMock(
                    side_effect=AmbiguousPublicKeyPrefixError(
                        "aabbccddeeff", ["aa" * 32, "ab" * 32]
                    )
                ),
            ),
        ):
            assert await resolve_origin_coords(message) is None


class TestCommunityObserverReach:
    @pytest.mark.asyncio
    async def test_batch_route_missing_falls_back_to_packet_detail(self, test_db):
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            if path.endswith("/observations"):
                raise CommunityUpstreamError(
                    502, "Community request failed (HTTP 404)", upstream_status=404
                )
            if "/packets/" in path:
                return {
                    "observers": [
                        {
                            "name": "Lyon",
                            "public_key": "aa" * 32,
                            "path": ["ab", "cd"],
                            "hops": 2,
                        }
                    ]
                }
            if path.endswith("/observers"):
                return {"observers": []}
            return {}

        with patch(
            "app.services.directory._community_directory_data",
            side_effect=fake_data,
        ):
            result = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])

        assert result.directory_enabled is True
        assert result.counts["AABBCCDDEEFF0011"] == 1

    @pytest.mark.asyncio
    async def test_detail_uses_batch_path_when_packet_get_fails(self, test_db):
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            if path.endswith("/observations"):
                return {
                    "results": {
                        "AABBCCDDEEFF0011": [
                            {
                                "observer_id": "obs-1",
                                "observer_name": "Lyon",
                                "path_json": ["ab"],
                            }
                        ]
                    }
                }
            if "/packets/" in path:
                raise HTTPException(status_code=500, detail="packet get unavailable")
            if path.endswith("/observers"):
                return {"observers": []}
            return {}

        with patch(
            "app.services.directory._community_directory_data",
            side_effect=fake_data,
        ):
            result = await get_packet_observer_reach("AABBCCDDEEFF0011")

        assert result.directory_enabled is True
        assert result.observer_count == 1
        assert result.observers[0].name == "Lyon"

    @pytest.mark.asyncio
    async def test_ingest_shaped_batch_falls_back_to_packet_detail(self, test_db):
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            if path.endswith("/observations"):
                return {"accepted": 0}
            if "/packets/" in path:
                return {
                    "observations": [
                        {"observer_id": "obs-1", "observer_name": "Lyon", "path_json": []}
                    ]
                }
            if path.endswith("/observers"):
                return {"observers": []}
            return {}

        with patch(
            "app.services.directory._community_directory_data",
            side_effect=fake_data,
        ):
            result = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])

        assert result.counts["AABBCCDDEEFF0011"] == 1

    @pytest.mark.asyncio
    async def test_community_all_5xx_is_not_zero(self, test_db):
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")

        async def fake_data(*_args: object, **_kwargs: object) -> object:
            raise HTTPException(status_code=503, detail="Community directory unavailable")

        with patch(
            "app.services.directory._community_directory_data",
            side_effect=fake_data,
        ):
            with pytest.raises(HTTPException) as exc:
                await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
        assert exc.value.status_code == 503

    @pytest.mark.parametrize(
        "error",
        [
            HTTPException(status_code=503, detail="Community is unreachable"),
            HTTPException(status_code=503, detail="Community is unavailable (HTTP 502)"),
            CommunityUpstreamError(502, "Community rejected", upstream_status=403),
        ],
    )
    @pytest.mark.asyncio
    async def test_failing_batch_never_fans_out_per_hash(self, test_db, error):
        """5xx / timeout / breaker on the batch must not turn into one GET per hash."""
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")
        calls: list[str] = []

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            calls.append(path)
            if path.endswith("/observations"):
                raise error
            return {"observers": []}

        hashes = [f"{i:016X}" for i in range(1, 9)]
        with patch(
            "app.services.directory._community_directory_data",
            side_effect=fake_data,
        ):
            with pytest.raises(HTTPException) as exc:
                await get_packet_observer_reach_counts(hashes)
        assert exc.value.status_code == error.status_code
        assert [p for p in calls if "/packets/" in p and not p.endswith("/observations")] == []

    @pytest.mark.asyncio
    async def test_unsealed_result_uses_live_ttl(self, test_db):
        reset_observer_reach_cache()
        from app.services import observer_reach
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")
        calls: list[str] = []
        clock = {"now": 1_000.0}

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            calls.append(path)
            if path.endswith("/observations"):
                return {
                    "results": {
                        "AABBCCDDEEFF0011": {
                            "observers": [
                                {
                                    "observer_id": "obs-1",
                                    "observer_name": "Lyon",
                                    "path_json": ["ab"],
                                }
                            ]
                        }
                    }
                }
            if path.endswith("/observers"):
                return {"observers": []}
            return {}

        with (
            patch(
                "app.services.directory._community_directory_data",
                side_effect=fake_data,
            ),
            patch.object(observer_reach.time, "time", side_effect=lambda: clock["now"]),
        ):
            first = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
            second = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
            clock["now"] = 1_000.0 + observer_reach.LIVE_REACH_TTL_SECONDS + 0.1
            third = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
        assert first.counts["AABBCCDDEEFF0011"] == 1
        assert first.sealed["AABBCCDDEEFF0011"] is False
        assert second.counts["AABBCCDDEEFF0011"] == 1
        assert third.counts["AABBCCDDEEFF0011"] == 1
        assert sum(1 for path in calls if path.endswith("/observations")) == 2

    @pytest.mark.asyncio
    async def test_community_live_empty_batch_skips_per_hash_get(self, test_db):
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")
        calls: list[str] = []

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            calls.append(f"{method} {path}")
            if path.endswith("/observations"):
                return {"results": {"AABBCCDDEEFF0011": []}}
            return {}

        with patch(
            "app.services.directory._community_directory_data",
            side_effect=fake_data,
        ):
            result = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
        assert result.counts["AABBCCDDEEFF0011"] == 0
        assert any(item.endswith("/observations") for item in calls)
        assert not any("/packets/aabbccddeeff0011" in item.lower() for item in calls)

    @pytest.mark.asyncio
    async def test_unsealed_empty_is_not_cached(self, test_db):
        reset_observer_reach_cache()
        from app.services import observer_reach
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")
        calls: list[str] = []
        clock = {"now": 1_000.0}

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            calls.append(path)
            if path.endswith("/observations"):
                return {"results": {"AABBCCDDEEFF0011": []}}
            return {}

        with (
            patch(
                "app.services.directory._community_directory_data",
                side_effect=fake_data,
            ),
            patch.object(observer_reach.time, "time", side_effect=lambda: clock["now"]),
        ):
            first = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
            second = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
            clock["now"] = 1_000.0 + observer_reach.LIVE_REACH_TTL_SECONDS + 0.1
            third = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
        assert first.counts["AABBCCDDEEFF0011"] == 0
        assert first.sealed["AABBCCDDEEFF0011"] is False
        assert second.counts["AABBCCDDEEFF0011"] == 0
        assert third.counts["AABBCCDDEEFF0011"] == 0
        assert sum(1 for path in calls if path.endswith("/observations")) == 3

    @pytest.mark.asyncio
    async def test_concurrent_empty_counts_share_one_stats_call(self, test_db):
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")
        calls: list[str] = []

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            calls.append(path)
            if path.endswith("/observations"):
                await asyncio.sleep(0.05)
                return {"results": {"AABBCCDDEEFF0011": []}}
            return {}

        with patch(
            "app.services.directory._community_directory_data",
            side_effect=fake_data,
        ):
            results = await asyncio.gather(
                get_packet_observer_reach_counts(["AABBCCDDEEFF0011"]),
                get_packet_observer_reach_counts(["AABBCCDDEEFF0011"]),
            )
        assert all(item.counts["AABBCCDDEEFF0011"] == 0 for item in results)
        assert sum(1 for path in calls if path.endswith("/observations")) == 1

    @pytest.mark.asyncio
    async def test_cancelled_fetch_does_not_wedge_inflight(self, test_db):
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")
        started = asyncio.Event()
        release = asyncio.Event()

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            if path.endswith("/observations"):
                started.set()
                await release.wait()
                return {"results": {"AABBCCDDEEFF0011": []}}
            return {}

        with patch(
            "app.services.directory._community_directory_data",
            side_effect=fake_data,
        ):
            first = asyncio.create_task(get_packet_observer_reach_counts(["AABBCCDDEEFF0011"]))
            await started.wait()
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            release.set()
            second = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
        assert second.counts["AABBCCDDEEFF0011"] == 0

    @pytest.mark.asyncio
    async def test_per_hash_sealed_is_surfaced(self, test_db):
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            if path.endswith("/observations"):
                raise CommunityUpstreamError(
                    502, "Community request failed (HTTP 404)", upstream_status=404
                )
            if "/packets/" in path:
                return {
                    "observers": [
                        {
                            "name": "Lyon",
                            "public_key": "aa" * 32,
                            "path": ["ab"],
                            "hops": 1,
                        }
                    ],
                    "sealed": True,
                }
            if path.endswith("/observers"):
                return {"observers": []}
            return {}

        with patch(
            "app.services.directory._community_directory_data",
            side_effect=fake_data,
        ):
            result = await get_packet_observer_reach("AABBCCDDEEFF0011")
        assert result.observer_count == 1
        assert result.sealed is True

    @pytest.mark.asyncio
    async def test_batch_sealed_is_surfaced_per_hash(self, test_db):
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            if path.endswith("/observations"):
                return {
                    "results": {
                        "AABBCCDDEEFF0011": {
                            "observers": [
                                {
                                    "observer_id": "obs-1",
                                    "observer_name": "Lyon",
                                    "path_json": ["ab"],
                                }
                            ],
                            "sealed": True,
                        }
                    }
                }
            return {}

        with patch(
            "app.services.directory._community_directory_data",
            side_effect=fake_data,
        ):
            result = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
        assert result.counts["AABBCCDDEEFF0011"] == 1
        assert result.sealed["AABBCCDDEEFF0011"] is True

    @pytest.mark.asyncio
    async def test_missing_sealed_field_is_not_final(self, test_db):
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            if path.endswith("/observations"):
                return {
                    "results": {
                        "AABBCCDDEEFF0011": {
                            "observers": [
                                {
                                    "observer_id": "obs-1",
                                    "observer_name": "Lyon",
                                    "path_json": ["ab"],
                                }
                            ]
                        }
                    }
                }
            if "/packets/" in path:
                return {
                    "observers": [
                        {"observer_id": "obs-1", "observer_name": "Lyon", "path_json": []}
                    ]
                }
            if path.endswith("/observers"):
                return {"observers": []}
            return {}

        with patch(
            "app.services.directory._community_directory_data",
            side_effect=fake_data,
        ):
            counts = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
            detail = await get_packet_observer_reach("AABBCCDDEEFF0011")
        assert counts.sealed["AABBCCDDEEFF0011"] is False
        assert detail.sealed is False

    @pytest.mark.asyncio
    async def test_sealed_result_is_served_from_cache(self, test_db):
        reset_observer_reach_cache()
        from app.services import observer_reach
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")
        calls: list[str] = []
        clock = {"now": 1_000.0}

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            calls.append(path)
            if path.endswith("/observations"):
                return {
                    "results": {
                        "AABBCCDDEEFF0011": {
                            "observers": [
                                {
                                    "observer_id": "obs-1",
                                    "observer_name": "Lyon",
                                    "path_json": ["ab"],
                                }
                            ],
                            "sealed": True,
                        }
                    }
                }
            return {}

        with (
            patch(
                "app.services.directory._community_directory_data",
                side_effect=fake_data,
            ),
            patch.object(observer_reach.time, "time", side_effect=lambda: clock["now"]),
        ):
            first = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
            clock["now"] = 1_000.0 + observer_reach.LIVE_REACH_TTL_SECONDS + 60.0
            second = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
        assert first.sealed["AABBCCDDEEFF0011"] is True
        assert second.counts["AABBCCDDEEFF0011"] == 1
        assert second.sealed["AABBCCDDEEFF0011"] is True
        assert sum(1 for path in calls if path.endswith("/observations")) == 1

    @pytest.mark.asyncio
    async def test_upstream_failure_is_not_cached_as_empty(self, test_db):
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")
        fail = True

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            if fail:
                raise HTTPException(status_code=503, detail="Community directory unavailable")
            if path.endswith("/observations"):
                return {
                    "results": {
                        "AABBCCDDEEFF0011": {
                            "observers": [
                                {
                                    "observer_id": "obs-1",
                                    "observer_name": "Lyon",
                                    "path_json": ["ab"],
                                }
                            ],
                            "sealed": True,
                        }
                    }
                }
            return {}

        with patch(
            "app.services.directory._community_directory_data",
            side_effect=fake_data,
        ):
            with pytest.raises(HTTPException) as exc:
                await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
            assert exc.value.status_code == 503
            fail = False
            result = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])
        assert result.counts["AABBCCDDEEFF0011"] == 1
        assert result.sealed["AABBCCDDEEFF0011"] is True


class TestObserverReachTtlLru:
    def test_observers_cache_purges_expired_before_eviction(self):
        from app.services.ttl_lru import TtlLruCache

        cache: TtlLruCache[str, dict[str, str]] = TtlLruCache(2)
        cache.set("old-origin", {"obs": "gone"}, expires_at=5, now=0)
        cache.set("keep-origin", {"obs": "stay"}, expires_at=50, now=0)
        cache.set("new-origin", {"obs": "fresh"}, expires_at=50, now=10)

        assert cache.get("old-origin", now=10) is None
        assert cache.get("keep-origin", now=10) == {"obs": "stay"}
        assert cache.get("new-origin", now=10) == {"obs": "fresh"}

    def test_packet_reach_cache_evicts_lru(self):
        from app.services import observer_reach
        from app.services.ttl_lru import TtlLruCache

        original = observer_reach._reach_cache
        observer_reach._reach_cache = TtlLruCache(2)
        try:
            now = 1_000.0
            empty = ParsedReach(observations=[])
            observer_reach._reach_cache.set(("o", "aa"), empty, now + 90, now)
            observer_reach._reach_cache.set(("o", "bb"), empty, now + 90, now)
            observer_reach._reach_cache.set(("o", "cc"), empty, now + 90, now)
            assert observer_reach._reach_cache.get(("o", "aa"), now) is None
            assert observer_reach._reach_cache.get(("o", "bb"), now) == empty
            assert observer_reach._reach_cache.get(("o", "cc"), now) == empty
        finally:
            observer_reach._reach_cache = original
            reset_observer_reach_cache()


class TestLocalObserverFilter:
    LOCAL_KEY = "aa" * 32
    PEER_KEY = "bb" * 32

    @staticmethod
    def _fake_data(observers: list[dict[str, str]]):
        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            if path.endswith("/observations"):
                return {"results": {"AABBCCDDEEFF0011": {"observers": observers, "sealed": True}}}
            if "/packets/" in path:
                return {"observers": observers, "sealed": True}
            if path.endswith("/observers"):
                return {"observers": []}
            return {}

        return fake_data

    def _observers(self) -> list[dict[str, str]]:
        return [
            {
                "observer_id": self.LOCAL_KEY,
                "public_key": self.LOCAL_KEY,
                "observer_name": "Me",
            },
            {
                "observer_id": self.PEER_KEY,
                "public_key": self.PEER_KEY,
                "observer_name": "Peer",
            },
        ]

    @pytest.mark.asyncio
    async def test_own_radio_is_dropped_and_counts_agree(self, test_db):
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")

        with (
            patch("app.keystore.get_public_key", return_value=bytes.fromhex(self.LOCAL_KEY)),
            patch(
                "app.services.directory._community_directory_data",
                side_effect=self._fake_data(self._observers()),
            ),
        ):
            detail = await get_packet_observer_reach("AABBCCDDEEFF0011")
            counts = await get_packet_observer_reach_counts(["AABBCCDDEEFF0011"])

        assert [entry.public_key for entry in detail.observers] == [self.PEER_KEY]
        assert detail.observer_count == 1
        # The ear badge reads the counts endpoint, so it must not disagree.
        assert counts.counts["AABBCCDDEEFF0011"] == 1

    @pytest.mark.asyncio
    async def test_no_keystore_key_filters_nothing(self, test_db):
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")

        with (
            patch("app.keystore.get_public_key", return_value=None),
            patch(
                "app.services.directory._community_directory_data",
                side_effect=self._fake_data(self._observers()),
            ),
        ):
            detail = await get_packet_observer_reach("AABBCCDDEEFF0011")

        assert detail.observer_count == 2


class TestPositionPrecision:
    """Only exact ear positions count in distances; rounded ones only place the ear."""

    HASH = "AABBCCDDEEFF0011"

    async def _reach(self, observations: list[dict], observers: list[dict] | None = None):
        reset_observer_reach_cache()
        from app.services.meshloom_community import update_community

        await update_community(enabled=True, iata="LYS")

        async def fake_data(path: str, method: str = "GET", **_kwargs: object) -> object:
            if path.endswith("/observations"):
                return {"results": {self.HASH: observations}}
            if path.endswith("/observers"):
                return {"observers": observers or []}
            return {}

        with (
            patch("app.services.directory._community_directory_data", side_effect=fake_data),
            patch(
                "app.services.observer_reach.resolve_origin_coords",
                new=AsyncMock(return_value=(45.0, 4.0)),
            ),
        ):
            return await get_packet_observer_reach(self.HASH)

    @pytest.mark.asyncio
    async def test_rounded_ear_is_placed_but_not_a_distance(self, test_db):
        result = await self._reach(
            [
                {"observer_id": "near", "public_key": "aa" * 32, "lat": 45.1, "lon": 4.0},
                {
                    "observer_id": "far",
                    "public_key": "bb" * 32,
                    "lat": 46.0,
                    "lon": 4.0,
                    "position_precision": "rounded",
                },
            ]
        )

        by_key = {entry.public_key: entry for entry in result.observers}
        assert by_key["aa" * 32].position_precision == "exact"
        assert by_key["bb" * 32].position_precision == "rounded"
        assert (by_key["bb" * 32].lat, by_key["bb" * 32].lon) == (46.0, 4.0)
        # Only the near, exact ear: about 11 km, not the 111 km of the rounded one.
        assert result.max_distance_km == pytest.approx(11.1, abs=0.2)

    @pytest.mark.asyncio
    async def test_unknown_precision_is_not_a_distance(self, test_db):
        result = await self._reach(
            [{"observer_id": "x", "lat": 46.0, "lon": 4.0, "position_precision": "approx"}]
        )
        assert result.observers[0].position_precision == "rounded"
        assert result.max_distance_km is None

    @pytest.mark.asyncio
    async def test_missing_precision_on_packets_reads_exact(self, test_db):
        """Packet responses from an older Community (sealed copies too) carry advert positions only."""
        result = await self._reach([{"observer_id": "x", "lat": 46.0, "lon": 4.0}])
        assert result.observers[0].position_precision == "exact"
        assert result.max_distance_km == pytest.approx(111.2, abs=0.2)

    @pytest.mark.asyncio
    async def test_null_precision_on_packets_is_not_exact(self, test_db):
        result = await self._reach(
            [{"observer_id": "x", "lat": 46.0, "lon": 4.0, "position_precision": None}]
        )
        assert result.observers[0].position_precision == "rounded"
        assert result.max_distance_km is None

    @pytest.mark.asyncio
    async def test_missing_precision_on_observers_reads_rounded(self, test_db):
        result = await self._reach(
            [{"observer_id": "obs-1", "observer_name": "Lyon"}],
            observers=[{"id": "obs-1", "name": "Lyon", "lat": 46.0, "lon": 4.0}],
        )
        assert result.observers[0].lat == 46.0
        assert result.observers[0].position_precision == "rounded"
        assert result.max_distance_km is None

    @pytest.mark.asyncio
    async def test_exact_row_replaces_a_rounded_one_for_the_same_ear(self, test_db):
        result = await self._reach(
            [
                {
                    "observer_id": "a",
                    "public_key": "aa" * 32,
                    "lat": 46.0,
                    "lon": 4.0,
                    "position_precision": "rounded",
                },
                {
                    "observer_id": "b",
                    "public_key": "aa" * 32,
                    "lat": 45.5,
                    "lon": 4.0,
                    "position_precision": "exact",
                },
            ]
        )
        assert len(result.observers) == 1
        entry = result.observers[0]
        assert (entry.lat, entry.position_precision) == (45.5, "exact")
        assert result.max_distance_km == pytest.approx(55.6, abs=0.2)

    @pytest.mark.asyncio
    async def test_local_advert_fill_is_exact(self, test_db):
        from app.repository import ContactRepository

        await ContactRepository.upsert(
            ContactUpsert(public_key="cc" * 32, name="Hill", type=2, lat=45.2, lon=4.0)
        )
        result = await self._reach([{"observer_id": "x", "public_key": "cc" * 32}])
        assert result.observers[0].position_precision == "exact"
        assert result.max_distance_km == pytest.approx(22.2, abs=0.2)

    @staticmethod
    def _rounded_ear(**fields: object) -> dict:
        return {"lat": 46.0, "lon": 4.0, "position_precision": "rounded", **fields}

    @staticmethod
    async def _local_advert(public_key: str, name: str, lat: float | None = 45.2) -> None:
        from app.repository import ContactRepository

        await ContactRepository.upsert(
            ContactUpsert(
                public_key=public_key,
                name=name,
                type=2,
                lat=lat,
                lon=4.0 if lat is not None else None,
            )
        )

    @pytest.mark.asyncio
    async def test_rounded_ear_takes_the_local_advert_by_full_key(self, test_db):
        await self._local_advert("cc" * 32, "Hill")
        result = await self._reach(
            [self._rounded_ear(observer_id="x", observer_name="Hill", public_key="cc" * 32)]
        )
        entry = result.observers[0]
        assert (entry.lat, entry.lon, entry.position_precision) == (45.2, 4.0, "exact")
        assert entry.public_key == "cc" * 32
        # The advert position, not the rounded 46.0 (111 km).
        assert result.max_distance_km == pytest.approx(22.2, abs=0.2)

    @pytest.mark.asyncio
    async def test_rounded_catalogue_ear_takes_the_local_advert_by_full_key(self, test_db):
        await self._local_advert("cc" * 32, "Hill")
        result = await self._reach(
            [{"observer_id": "obs-1"}],
            observers=[
                {"id": "obs-1", "name": "Hill", "public_key": "cc" * 32, "lat": 46.0, "lon": 4.0}
            ],
        )
        assert result.observers[0].position_precision == "exact"
        assert result.max_distance_km == pytest.approx(22.2, abs=0.2)

    @pytest.mark.asyncio
    async def test_rounded_ear_known_by_a_key_prefix_stays_rounded(self, test_db):
        """No full key on the ear: a prefix never picks a local advert."""
        await self._local_advert("cc" * 32, "Hill")
        await self._local_advert("cc" * 6 + "dd" * 26, "Hill 2")
        result = await self._reach([self._rounded_ear(observer_id="cc" * 6)])
        entry = result.observers[0]
        assert (entry.lat, entry.position_precision) == (46.0, "rounded")
        assert result.max_distance_km is None

    @pytest.mark.asyncio
    async def test_rounded_ear_matching_only_by_name_stays_rounded(self, test_db):
        await self._local_advert("cc" * 32, "Hill")
        result = await self._reach(
            [self._rounded_ear(observer_id="x", observer_name="Hill", public_key="dd" * 32)]
        )
        entry = result.observers[0]
        assert (entry.lat, entry.position_precision) == (46.0, "rounded")
        assert result.max_distance_km is None

    @pytest.mark.asyncio
    async def test_ear_without_position_placed_by_name_never_makes_a_distance(self, test_db):
        """Owner decision: a name is no identity, it only places the ear on the map."""
        await self._local_advert("cc" * 32, "Hill")
        result = await self._reach([{"observer_id": "x", "observer_name": "Hill"}])
        entry = result.observers[0]
        assert (entry.lat, entry.lon, entry.position_precision) == (45.2, 4.0, "rounded")
        assert entry.public_key is None
        assert result.max_distance_km is None

    @pytest.mark.asyncio
    async def test_ear_with_its_own_key_is_not_placed_by_another_keys_name(self, test_db):
        """Same name, other full key: another node, the ear stays unplaced."""
        await self._local_advert("cc" * 32, "Hill")
        result = await self._reach(
            [{"observer_id": "x", "observer_name": "Hill", "public_key": "dd" * 32}]
        )
        entry = result.observers[0]
        assert (entry.lat, entry.position_precision, entry.public_key) == (
            None,
            None,
            "dd" * 32,
        )
        assert result.max_distance_km is None

    @pytest.mark.asyncio
    async def test_uppercase_community_key_matches_the_local_advert(self, test_db):
        """The parsers lowercase Community keys; the full-key match relies on it."""
        await self._local_advert("cc" * 32, "Hill")
        result = await self._reach([self._rounded_ear(observer_id="x", public_key="CC" * 32)])
        entry = result.observers[0]
        assert entry.public_key == "cc" * 32
        assert (entry.lat, entry.position_precision) == (45.2, "exact")
        assert result.max_distance_km == pytest.approx(22.2, abs=0.2)

    @pytest.mark.asyncio
    async def test_ear_without_position_and_two_named_adverts_stays_unplaced(self, test_db):
        await self._local_advert("cc" * 32, "Hill")
        await self._local_advert("dd" * 32, "Hill", lat=45.4)
        result = await self._reach([{"observer_id": "x", "observer_name": "Hill"}])
        assert (result.observers[0].lat, result.observers[0].position_precision) == (None, None)

    @pytest.mark.asyncio
    async def test_rounded_ear_without_a_local_advert_is_unchanged(self, test_db):
        # Known contact with that key, but its advert carried no position.
        await self._local_advert("cc" * 32, "Hill", lat=None)
        result = await self._reach(
            [
                self._rounded_ear(observer_id="x", public_key="cc" * 32),
                self._rounded_ear(observer_id="y", public_key="ee" * 32),
            ]
        )
        assert [(o.lat, o.position_precision) for o in result.observers] == [
            (46.0, "rounded"),
            (46.0, "rounded"),
        ]
        assert result.max_distance_km is None

    @pytest.mark.asyncio
    async def test_exact_ear_keeps_its_own_position_over_a_local_advert(self, test_db):
        await self._local_advert("cc" * 32, "Hill")
        result = await self._reach(
            [{"observer_id": "x", "public_key": "cc" * 32, "lat": 45.5, "lon": 4.0}]
        )
        assert (result.observers[0].lat, result.observers[0].position_precision) == (45.5, "exact")


class TestDirectoryReachPrecision:
    def test_direct_observer_precision_defaults_to_rounded(self):
        from app.services.directory import parse_directory_reach

        payload = {
            "direct_observers": [
                {"pubkey": "aa" * 32, "lat": 45.76, "lon": 4.84},
                {"pubkey": "bb" * 32, "lat": 45.7, "lon": 4.8, "position_precision": "exact"},
                {"pubkey": "cc" * 32, "lat": 45.7, "lon": 4.8, "position_precision": "?"},
                # Completed by CoreScope: always present, null.
                {"pubkey": "ee" * 32, "lat": 45.7, "lon": 4.8, "position_precision": None},
            ]
        }
        reach = parse_directory_reach(payload, "dd" * 32)
        assert [o.position_precision for o in reach.observers] == [
            "rounded",
            "exact",
            "rounded",
            "rounded",
        ]
