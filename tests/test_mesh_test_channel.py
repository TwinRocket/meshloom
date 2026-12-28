"""Built-in #meshloom-testing channel: send path and the filters that hide it."""

from __future__ import annotations

import time
from hashlib import sha256
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from meshcore import EventType

from app.data.meshcore_channels import channel_key_hash_byte, hashtag_key_from_name
from app.decoder import encrypt_group_text, outgoing_group_text_packet_hash
from app.radio import radio_manager
from app.radio_proxy.protocol import PROXY_MODEL_PREFIX
from app.repository import (
    AppSettingsRepository,
    ChannelRepository,
    MessageRepository,
    RawPacketRepository,
)
from app.routers.channels import CreateChannelRequest, create_channel
from app.routers.packets import get_undecrypted_group_text_samples
from app.routers.tools import MESH_TEST_RADIO_SLOT, MeshTestRequest, send_mesh_test
from app.services.channel_slots import channel_slot_frame
from app.services.hashtag_catalogue import _apply_matched_name, _unknown_samples
from app.services.meshloom_community import update_community
from app.services.observer_reach import (
    _dedup_entries,
    parse_directory_observers,
    parse_packet_observations,
)
from app.services.test_channel import (
    TEST_CHANNEL_HASH_BYTE,
    TEST_CHANNEL_KEY,
    TEST_CHANNEL_KEY_HEX,
    TEST_CHANNEL_NAME,
    is_test_channel_key,
    is_test_channel_name,
)

REGION = "nl-gr"


def _group_text_packet(channel_key: bytes, text: str, timestamp: int = 1_700_000_000) -> bytes:
    return bytes([0x15, 0x00]) + encrypt_group_text(channel_key, timestamp, text, 0)


def _hash_byte_twin_key() -> bytes:
    """A foreign channel key whose one-byte channel hash equals the test channel's."""
    for index in range(100_000):
        key = hashtag_key_from_name(f"twin-{index}")
        if channel_key_hash_byte(key) == TEST_CHANNEL_HASH_BYTE:
            return key
    raise AssertionError("no colliding hash byte found")


def _make_radio_result(payload=None):
    result = MagicMock()
    result.type = EventType.MSG_SENT
    result.payload = payload or {}
    return result


def _make_mc(name="TestNode"):
    mc = MagicMock()
    mc.self_info = {"name": name}
    mc.commands = MagicMock()
    mc.commands.set_flood_scope = AsyncMock(return_value=_make_radio_result())
    mc.commands.send = AsyncMock(return_value=_make_radio_result())
    mc.commands.set_channel = AsyncMock(return_value=_make_radio_result())
    mc.commands.send_chan_msg = AsyncMock(return_value=_make_radio_result())
    mc.commands.get_default_flood_scope = AsyncMock(
        return_value=MagicMock(type=EventType.DEFAULT_FLOOD_SCOPE, payload={})
    )
    return mc


async def _enable_mesh_test(regions: list[str] | None = None) -> None:
    await update_community(enabled=True, iata="LYS")
    await AppSettingsRepository.update(known_regions=regions if regions is not None else [REGION])


class TestTestChannelIdentity:
    def test_key_matches_the_hashtag_derivation(self):
        assert hashtag_key_from_name(TEST_CHANNEL_NAME) == TEST_CHANNEL_KEY
        assert sha256(TEST_CHANNEL_NAME.encode()).digest()[:16] == TEST_CHANNEL_KEY
        assert TEST_CHANNEL_KEY.hex().upper() == TEST_CHANNEL_KEY_HEX
        assert sha256(TEST_CHANNEL_KEY).digest()[:1].hex() == TEST_CHANNEL_HASH_BYTE

    def test_key_and_name_predicates(self):
        assert is_test_channel_key(TEST_CHANNEL_KEY.hex()) is True
        assert is_test_channel_key(TEST_CHANNEL_KEY_HEX.lower()) is True
        assert is_test_channel_key(hashtag_key_from_name("fr").hex()) is False
        assert is_test_channel_name(TEST_CHANNEL_NAME) is True
        assert is_test_channel_name(" meshloom-testing ") is True
        assert is_test_channel_name("#meshloom-testing-2") is False
        assert is_test_channel_name("") is False


class TestSampleFiltering:
    @pytest.mark.asyncio
    async def test_catalogue_samples_drop_only_the_mac_verified_packets(self, test_db):
        twin_key = _hash_byte_twin_key()
        now = int(time.time())
        await RawPacketRepository.create(
            _group_text_packet(TEST_CHANNEL_KEY, "TestNode: meshloom-test 1"), now
        )
        twin_packet = _group_text_packet(twin_key, "Alice: hello")
        await RawPacketRepository.create(twin_packet, now)

        samples = await _unknown_samples()

        assert samples == {TEST_CHANNEL_HASH_BYTE: [twin_packet]}

    @pytest.mark.asyncio
    async def test_hash_byte_disappears_when_only_test_packets_remain(self, test_db):
        now = int(time.time())
        await RawPacketRepository.create(
            _group_text_packet(TEST_CHANNEL_KEY, "TestNode: meshloom-test 1"), now
        )
        await RawPacketRepository.create(
            _group_text_packet(TEST_CHANNEL_KEY, "TestNode: meshloom-test 2"), now + 1
        )

        assert await _unknown_samples() == {}

    @pytest.mark.asyncio
    async def test_cracker_endpoint_hides_test_packets(self, test_db):
        twin_key = _hash_byte_twin_key()
        now = int(time.time())
        await RawPacketRepository.create(
            _group_text_packet(TEST_CHANNEL_KEY, "TestNode: meshloom-test 1"), now
        )
        twin_packet = _group_text_packet(twin_key, "Alice: hello")
        await RawPacketRepository.create(twin_packet, now + 1)

        response = await get_undecrypted_group_text_samples()

        assert [sample.data for sample in response.samples] == [twin_packet.hex()]
        assert response.hash_count == 1


class TestCatalogueNeverOpensTestChannel:
    @pytest.mark.asyncio
    async def test_apply_matched_name_refuses_the_test_channel(self, test_db):
        packet = _group_text_packet(TEST_CHANNEL_KEY, "TestNode: meshloom-test 1")

        with (
            patch("app.websocket.broadcast_event"),
            patch(
                "app.services.hashtag_catalogue.schedule_hashtag_names_publish",
                new_callable=AsyncMock,
            ) as publish,
        ):
            opened = await _apply_matched_name("meshloom-testing", [packet])

        assert opened is False
        publish.assert_not_awaited()
        assert await ChannelRepository.get_by_key(TEST_CHANNEL_KEY_HEX) is None

    @pytest.mark.asyncio
    async def test_a_regular_name_still_opens(self, test_db):
        key = hashtag_key_from_name("fr")
        packet = _group_text_packet(key, "Alice: hello")

        with (
            patch("app.websocket.broadcast_event"),
            patch("app.push.manager.push_manager.dispatch_event", new_callable=AsyncMock),
            patch(
                "app.services.hashtag_catalogue.schedule_hashtag_names_publish",
                new_callable=AsyncMock,
            ) as publish,
        ):
            opened = await _apply_matched_name("fr", [packet])

        assert opened is True
        publish.assert_awaited_once()


class TestManualAddDoesNotPublish:
    @pytest.mark.asyncio
    async def test_creating_the_test_channel_skips_the_publish(self, test_db):
        with (
            patch("app.routers.channels.broadcast_event"),
            patch(
                "app.routers.channels.schedule_hashtag_names_publish", new_callable=AsyncMock
            ) as publish,
        ):
            stored = await create_channel(CreateChannelRequest(name=TEST_CHANNEL_NAME))

        # The channel is adopted so it shows in chat; only the publish is skipped.
        assert stored.key == TEST_CHANNEL_KEY_HEX
        assert stored.membership == "adopted"
        publish.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_creating_a_regular_hashtag_still_publishes(self, test_db):
        with (
            patch("app.routers.channels.broadcast_event"),
            patch(
                "app.routers.channels.schedule_hashtag_names_publish", new_callable=AsyncMock
            ) as publish,
        ):
            await create_channel(CreateChannelRequest(name="#fr"))

        publish.assert_awaited_once()


class TestMeshTestEndpoint:
    @pytest.mark.asyncio
    async def test_community_off_is_404(self, test_db):
        with pytest.raises(HTTPException) as exc_info:
            await send_mesh_test(MeshTestRequest(flood_scope=REGION))

        assert exc_info.value.status_code == 404

    @pytest.mark.asyncio
    async def test_unknown_region_is_400(self, test_db):
        await _enable_mesh_test()

        with pytest.raises(HTTPException) as exc_info:
            await send_mesh_test(MeshTestRequest(flood_scope="de-by"))

        assert exc_info.value.status_code == 400

    @pytest.mark.asyncio
    async def test_unscoped_marker_is_rejected_unless_listed(self, test_db):
        await _enable_mesh_test()

        with pytest.raises(HTTPException) as exc_info:
            await send_mesh_test(MeshTestRequest(flood_scope="*"))

        assert exc_info.value.status_code == 400

    @pytest.mark.asyncio
    async def test_send_hashes_the_name_prefixed_text(self, test_db):
        await _enable_mesh_test()
        mc = _make_mc()

        with (
            patch("app.routers.tools.radio_manager.require_connected", return_value=mc),
            patch.object(radio_manager, "_meshcore", mc),
        ):
            response = await send_mesh_test(MeshTestRequest(flood_scope=REGION))

        sent = mc.commands.send_chan_msg.call_args.kwargs
        body = sent["msg"]
        sender_timestamp = int.from_bytes(sent["timestamp"], "little")
        assert body.startswith("meshloom-test")
        assert len(body.encode("utf-8")) < 160
        assert response.flood_scope == REGION
        assert response.packet_hash == outgoing_group_text_packet_hash(
            TEST_CHANNEL_KEY_HEX, sender_timestamp, f"TestNode: {body}"
        )
        assert response.packet_hash != outgoing_group_text_packet_hash(
            TEST_CHANNEL_KEY_HEX, sender_timestamp, body
        )

    @pytest.mark.asyncio
    async def test_send_clears_the_slot_and_stores_nothing(self, test_db):
        await _enable_mesh_test()
        mc = _make_mc()

        with (
            patch("app.routers.tools.radio_manager.require_connected", return_value=mc),
            patch.object(radio_manager, "_meshcore", mc),
        ):
            await send_mesh_test(MeshTestRequest(flood_scope=REGION))

        loaded = next(
            c.args[0] for c in mc.commands.send.await_args_list if c.args[0][:1] == b"\x20"
        )
        assert loaded == channel_slot_frame(
            MESH_TEST_RADIO_SLOT, TEST_CHANNEL_NAME, TEST_CHANNEL_KEY
        )
        cleared = mc.commands.set_channel.call_args
        assert cleared.kwargs == {
            "channel_idx": MESH_TEST_RADIO_SLOT,
            "channel_name": "",
            "channel_secret": bytes(16),
        }
        assert radio_manager.get_channel_send_cache_snapshot() == []
        assert await ChannelRepository.get_by_key(TEST_CHANNEL_KEY_HEX) is None
        assert (
            await MessageRepository.get_all(
                msg_type="CHAN", conversation_key=TEST_CHANNEL_KEY_HEX, limit=10
            )
            == []
        )

    @pytest.mark.asyncio
    async def test_scope_is_applied_then_restored(self, test_db):
        await _enable_mesh_test()
        mc = _make_mc()

        with (
            patch("app.routers.tools.radio_manager.require_connected", return_value=mc),
            patch.object(radio_manager, "_meshcore", mc),
        ):
            await send_mesh_test(MeshTestRequest(flood_scope=REGION))

        scopes = [call.args[0] for call in mc.commands.set_flood_scope.call_args_list]
        assert scopes == [f"#{REGION}", ""]

    @pytest.mark.asyncio
    async def test_slot_is_cleared_when_the_send_fails(self, test_db):
        await _enable_mesh_test()
        mc = _make_mc()
        mc.commands.send_chan_msg = AsyncMock(
            return_value=MagicMock(type=EventType.ERROR, payload="boom")
        )

        with (
            patch("app.routers.tools.radio_manager.require_connected", return_value=mc),
            patch.object(radio_manager, "_meshcore", mc),
            pytest.raises(HTTPException) as exc_info,
        ):
            await send_mesh_test(MeshTestRequest(flood_scope=REGION))

        assert exc_info.value.status_code == 422
        assert mc.commands.set_channel.call_args.kwargs["channel_secret"] == bytes(16)
        assert radio_manager.get_channel_send_cache_snapshot() == []

    @pytest.mark.asyncio
    async def test_borrowed_slot_is_evicted_from_the_send_cache(self, test_db):
        await _enable_mesh_test()
        mc = _make_mc()
        other_key = hashtag_key_from_name("fr").hex().upper()
        radio_manager.note_channel_slot_loaded(other_key, MESH_TEST_RADIO_SLOT)

        with (
            patch("app.routers.tools.radio_manager.require_connected", return_value=mc),
            patch.object(radio_manager, "_meshcore", mc),
        ):
            await send_mesh_test(MeshTestRequest(flood_scope=REGION))

        assert radio_manager.get_channel_send_cache_snapshot() == []


class TestMeshTestScopeModes:
    async def _send(self, mc, **request):
        with (
            patch("app.routers.tools.radio_manager.require_connected", return_value=mc),
            patch.object(radio_manager, "_meshcore", mc),
        ):
            return await send_mesh_test(MeshTestRequest(**request))

    @staticmethod
    def _scopes(mc) -> list[str]:
        """Every scope change sent to the radio, "unscoped" for the mode-1 frame."""
        scopes = [
            (call.args[0] if name == "set_flood_scope" else "unscoped")
            for name, call in (
                (c[0], c)
                for c in mc.commands.mock_calls
                if c[0] == "set_flood_scope" or (c[0] == "send" and c.args[0][:1] == b"\x36")
            )
        ]
        return scopes

    @pytest.mark.asyncio
    @pytest.mark.parametrize("name", ["Secret-Zone", "#Secret-Zone", "  Secret-Zone "])
    async def test_custom_scope_needs_no_known_region(self, test_db, name):
        await _enable_mesh_test([])
        await AppSettingsRepository.update(flood_scope="#fr")
        mc = _make_mc()

        response = await self._send(mc, scope_mode="custom", flood_scope=name)

        assert (response.scope_mode, response.flood_scope) == ("custom", "Secret-Zone")
        assert self._scopes(mc) == ["#Secret-Zone", "#fr"]
        settings = await AppSettingsRepository.get()
        assert settings.flood_scope == "#fr"
        assert settings.known_regions == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "name",
        [
            "",
            "  ",
            "*",
            "0",
            "#",
            "#0",
            "#*",
            "##fr",
            "$private",
            "a b",
            "a\nb",
            "a.b",
            "fr,nl",
            "a" * 31,
            "é" * 16,
        ],
    )
    async def test_invalid_custom_scope_is_refused_before_the_radio(self, test_db, name):
        await _enable_mesh_test()
        mc = _make_mc()

        with pytest.raises(HTTPException) as exc_info:
            await self._send(mc, scope_mode="custom", flood_scope=name)

        assert exc_info.value.status_code == 400
        assert exc_info.value.detail["code"] == "mesh_test_scope_invalid"  # type: ignore[index]
        assert mc.commands.mock_calls == []

    @pytest.mark.asyncio
    async def test_unscoped_overrides_the_standing_scope_then_restores_it(self, test_db):
        await _enable_mesh_test([])
        await AppSettingsRepository.update(flood_scope="#fr")
        mc = _make_mc()

        with patch.object(radio_manager, "firmware_ver_code", 12):
            response = await self._send(mc, scope_mode="unscoped")

        assert (response.scope_mode, response.flood_scope) == ("unscoped", "")
        assert self._scopes(mc) == ["unscoped", "#fr"]
        mc.commands.get_default_flood_scope.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("mode", "applied"), [("custom", "#zone"), ("unscoped", "unscoped"), ("known", "#nl-gr")]
    )
    @pytest.mark.parametrize("failure", ["error", "exception", "no_response"])
    async def test_standing_scope_is_restored_when_the_send_fails(
        self, test_db, mode, applied, failure
    ):
        await _enable_mesh_test()
        await AppSettingsRepository.update(flood_scope="#fr")
        mc = _make_mc()
        mc.commands.send_chan_msg = {
            "error": AsyncMock(return_value=MagicMock(type=EventType.ERROR, payload="boom")),
            "exception": AsyncMock(side_effect=RuntimeError("boom")),
            "no_response": AsyncMock(return_value=None),
        }[failure]
        scope = {"custom": "zone", "unscoped": "", "known": REGION}[mode]

        with (
            patch.object(radio_manager, "firmware_ver_code", 12),
            pytest.raises(RuntimeError if failure == "exception" else HTTPException),
        ):
            await self._send(mc, scope_mode=mode, flood_scope=scope)

        assert self._scopes(mc) == [applied, "#fr"]

    @pytest.mark.asyncio
    async def test_longest_custom_name_is_accepted(self, test_db):
        await _enable_mesh_test()
        mc = _make_mc()

        response = await self._send(mc, scope_mode="custom", flood_scope="#" + "a" * 30)

        assert response.flood_scope == "a" * 30

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("mode", "saved", "expected"),
        [("unscoped", "", ["unscoped", "unscoped"]), ("custom", "#fr", ["#fr", "#fr"])],
    )
    async def test_scope_is_applied_even_when_it_equals_the_saved_one(
        self, test_db, mode, saved, expected
    ):
        """The saved scope may never have reached the radio."""
        await _enable_mesh_test()
        await AppSettingsRepository.update(flood_scope=saved)
        mc = _make_mc()

        with patch.object(radio_manager, "firmware_ver_code", 12):
            await self._send(mc, scope_mode=mode, flood_scope="fr")

        assert self._scopes(mc) == expected

    @pytest.mark.asyncio
    @pytest.mark.parametrize("fw_ver", [11, None])
    @pytest.mark.parametrize(
        ("event", "payload", "refusal"),
        [
            (EventType.DEFAULT_FLOOD_SCOPE, {}, None),
            (EventType.DEFAULT_FLOOD_SCOPE, {"scope_key": "00" * 16}, None),
            (EventType.ERROR, {}, None),
            (EventType.ERROR, {"error_code": 1}, None),
            (
                EventType.DEFAULT_FLOOD_SCOPE,
                {"scope_key": "ab" * 16},
                "mesh_test_unscoped_unsupported",
            ),
            # What meshcore returns when the radio did not answer.
            (EventType.ERROR, {"reason": "no_event_received"}, "mesh_test_unscoped_unconfirmed"),
            (EventType.ERROR, {"error": "write failed"}, "mesh_test_unscoped_unconfirmed"),
        ],
    )
    async def test_old_firmware_sends_unscoped_only_without_a_default_scope(
        self, test_db, fw_ver, event, payload, refusal
    ):
        await _enable_mesh_test()
        mc = _make_mc()
        mc.commands.get_default_flood_scope = AsyncMock(
            return_value=MagicMock(type=event, payload=payload)
        )

        with patch.object(radio_manager, "firmware_ver_code", fw_ver):
            if refusal is None:
                await self._send(mc, scope_mode="unscoped")
            else:
                await self._assert_refused(mc, refusal)

        assert mc.commands.send_chan_msg.await_count == (0 if refusal else 1)

    @pytest.mark.asyncio
    async def test_unscoped_is_refused_through_a_radio_proxy(self, test_db):
        await _enable_mesh_test()
        mc = _make_mc()

        with (
            patch.object(radio_manager, "firmware_ver_code", 10),
            patch.object(radio_manager, "device_model", f"{PROXY_MODEL_PREFIX} x"),
        ):
            await self._assert_refused(mc, "mesh_test_unscoped_proxy")

        mc.commands.send_chan_msg.assert_not_awaited()

    async def _assert_refused(self, mc, code: str) -> None:
        with pytest.raises(HTTPException) as exc_info:
            await self._send(mc, scope_mode="unscoped")
        assert exc_info.value.status_code == 422
        assert exc_info.value.detail["code"] == code  # type: ignore[index]


class TestObserverRoleAndRssi:
    def test_parsed_through_dedup(self):
        observations = parse_packet_observations(
            {
                "observations": [
                    {"observer_id": "obs-1", "role": "repeater", "rssi": -91.5, "snr": 4.5},
                    {"observer_id": "obs-1", "hops": 2, "path_json": ["aa", "bb"]},
                ]
            }
        )

        entries = _dedup_entries(observations, {})

        assert len(entries) == 1
        assert entries[0].role == "repeater"
        assert entries[0].rssi == -91.5
        assert entries[0].snr == 4.5
        assert entries[0].hops == 2

    def test_later_values_fill_a_missing_first_one(self):
        observations = parse_packet_observations(
            {
                "observations": [
                    {"observer_id": "obs-1"},
                    {"observer_id": "obs-1", "role": "chat", "rssi": -80},
                ]
            }
        )

        entries = _dedup_entries(observations, {})

        assert entries[0].role == "chat"
        assert entries[0].rssi == -80.0

    def test_blank_role_and_unparsable_rssi_are_null(self):
        observations = parse_packet_observations(
            {"observations": [{"observer_id": "obs-1", "role": "   ", "rssi": "n/a"}]}
        )

        entries = _dedup_entries(observations, {})

        assert entries[0].role is None
        assert entries[0].rssi is None

    def test_observation_coordinates_are_kept_when_the_catalogue_misses_the_id(self):
        observations = parse_packet_observations(
            {
                "observations": [
                    {
                        "observer_id": "cs:nice",
                        "name": "Nice",
                        "public_key": "ab" * 32,
                        "lat": 43.7,
                        "lon": 7.26,
                        "role": "repeater",
                    }
                ]
            }
        )

        entries = _dedup_entries(observations, {})

        assert entries[0].lat == 43.7
        assert entries[0].lon == 7.26

    def test_catalogue_gps_matches_by_public_key_when_ids_differ(self):
        observations = parse_packet_observations(
            {"observations": [{"observer_id": "cs:nice", "public_key": "ab" * 32, "name": "Nice"}]}
        )
        geos = parse_directory_observers(
            {
                "observers": [
                    {
                        "id": "other-id",
                        "public_key": "AB" * 32,
                        "lat": 43.7,
                        "lon": 7.26,
                    }
                ]
            }
        )

        entries = _dedup_entries(observations, geos)

        assert entries[0].lat == 43.7
        assert entries[0].lon == 7.26

    def test_null_island_on_the_observation_does_not_block_catalogue_gps(self):
        observations = parse_packet_observations(
            {
                "observations": [
                    {
                        "observer_id": "obs-1",
                        "lat": 0,
                        "lon": 0,
                        "public_key": "ab" * 32,
                    }
                ]
            }
        )
        geos = parse_directory_observers(
            {"observers": [{"id": "obs-1", "lat": 43.7, "lon": 7.26, "public_key": "ab" * 32}]}
        )

        entries = _dedup_entries(observations, geos)

        assert entries[0].lat == 43.7
        assert entries[0].lon == 7.26

    @pytest.mark.asyncio
    async def test_a_local_advert_places_an_ear_community_only_named(self, test_db):
        from app.models import ContactUpsert, ObserverReachEntry
        from app.repository import ContactRepository
        from app.services.observer_reach import _fill_local_contact_coordinates

        await ContactRepository.upsert(
            ContactUpsert(
                public_key="cd" * 32,
                name="FR06-EF06-Meshloom Heltec v3",
                type=1,
                lat=43.66,
                lon=7.15,
            )
        )
        filled = await _fill_local_contact_coordinates(
            [ObserverReachEntry(name="FR06-EF06-Meshloom Heltec v3")]
        )

        assert filled[0].lat == 43.66
        assert filled[0].lon == 7.15
        # A name is no identity: map only, no distance, no borrowed key.
        assert filled[0].position_precision == "rounded"
        assert filled[0].public_key is None

    @pytest.mark.asyncio
    async def test_two_adverts_with_the_same_name_are_not_guessed(self, test_db):
        from app.models import ContactUpsert, ObserverReachEntry
        from app.repository import ContactRepository
        from app.services.observer_reach import _fill_local_contact_coordinates

        for key, lat in (("aa", 43.1), ("bb", 43.2)):
            await ContactRepository.upsert(
                ContactUpsert(
                    public_key=key * 32,
                    name="Shared",
                    type=1,
                    lat=lat,
                    lon=7.0,
                )
            )
        filled = await _fill_local_contact_coordinates([ObserverReachEntry(name="Shared")])

        assert filled[0].lat is None
        assert filled[0].lon is None


class TestRadioSyncIgnoresTestChannel:
    @pytest.mark.asyncio
    async def test_a_resident_test_slot_is_not_adopted_or_published(self, test_db):
        from app.radio_sync import upsert_channel_from_radio_slot

        with patch(
            "app.services.meshloom_community.schedule_hashtag_names_publish",
            new=AsyncMock(),
        ) as publish:
            key = await upsert_channel_from_radio_slot(
                {
                    "channel_name": "#meshloom-testing",
                    "channel_secret": TEST_CHANNEL_KEY,
                },
                on_radio=True,
            )

        assert key is None
        assert await ChannelRepository.get_by_key(TEST_CHANNEL_KEY_HEX) is None
        publish.assert_not_awaited()
