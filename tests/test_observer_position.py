"""Position this radio publishes to Community (observer_position)."""

import asyncio
import math
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import HTTPException

from app.auth.ws_events import WsEvent
from app.repository.settings import AppSettingsRepository
from app.services import observer_position
from app.services.community_live import broadcast_community_live_status
from app.services.meshloom_community import (
    bind_community_iata,
    community_status,
    update_community,
)
from app.services.observer_position import (
    advert_location_broadcast,
    note_radio_connected,
    note_radio_self_info,
    publishable_position,
    put_iata_bind,
)
from app.services.radio_ingest_gate import allow_ingest, begin_connection_session, deny_ingest


class TestAdvertLocationBroadcast:
    @pytest.mark.parametrize("policy", [1, 2, 7])
    def test_non_zero_integer_broadcasts(self, policy):
        assert advert_location_broadcast({"adv_loc_policy": policy}) is True

    @pytest.mark.parametrize("policy", [0, None, "x", "1", True, False, 1.0])
    def test_anything_else_is_off(self, policy):
        assert advert_location_broadcast({"adv_loc_policy": policy}) is False

    def test_absent_is_off(self):
        assert advert_location_broadcast({}) is False

    @pytest.mark.parametrize("info", [None, [], "x"])
    def test_no_self_info_is_off(self, info):
        assert advert_location_broadcast(info) is False


def _info(lat=45.764043, lon=4.835659, policy=0, **extra):
    return {"adv_lat": lat, "adv_lon": lon, "adv_loc_policy": policy, **extra}


class TestPublishablePosition:
    def test_broadcast_position_is_exact_to_six_decimals(self):
        assert publishable_position(_info(45.76404321, 4.83565987, policy=1)) == (
            45.764043,
            4.83566,
            "exact",
        )

    def test_position_not_broadcast_is_rounded_to_two_decimals(self):
        position = publishable_position(_info(policy=0))
        assert position == (45.76, 4.84, "rounded")
        assert position is not None and position.precision == "rounded"

    @pytest.mark.parametrize("policy", [None, "x", True])
    def test_untrusted_policy_rounds(self, policy):
        assert publishable_position(_info(policy=policy)) == (45.76, 4.84, "rounded")

    def test_missing_policy_rounds(self):
        info = _info()
        del info["adv_loc_policy"]
        assert publishable_position(info) == (45.76, 4.84, "rounded")

    @pytest.mark.parametrize(
        ("lat", "lon"),
        [
            (None, 4.8),
            (45.7, None),
            (0.0, 0.0),
            (0.001, 0.002),  # rounds onto (0, 0)
            (91.0, 4.8),
            (45.7, -181.0),
            (math.nan, 4.8),
            (45.7, math.inf),
            ("45.7", "4.8"),
            (True, 4.8),
        ],
    )
    def test_no_usable_position(self, lat, lon):
        assert publishable_position(_info(lat, lon)) is None

    def test_tiny_broadcast_position_near_null_island_is_kept_exact(self):
        assert publishable_position(_info(0.001, 0.002, policy=1)) == (0.001, 0.002, "exact")

    def test_missing_fields_or_no_info(self):
        assert publishable_position({}) is None
        assert publishable_position(None) is None


INFO_EXACT = {
    "public_key": "AB" * 32,
    "adv_lat": 45.76404321,
    "adv_lon": 4.83565912,
    "adv_loc_policy": 1,
}
BIND_OK = {"iata": "LYS", "concordance": "ok", "honored_for_buckets": True}


@pytest.fixture
def radio(monkeypatch):
    """The radio's self_info, as the re-bind reads it; mutate ``radio['info']``."""
    state: dict[str, Any] = {"info": dict(INFO_EXACT)}
    monkeypatch.setattr(observer_position, "radio_self_info", lambda: state["info"])
    monkeypatch.setattr(observer_position, "REBIND_DEBOUNCE_S", 0.01)
    monkeypatch.setattr(observer_position, "REBIND_RETRY_DELAYS_S", (0.01, 0.01))
    return state


async def _settle() -> None:
    task = observer_position._rebind_task
    if task is not None:
        await asyncio.wait_for(task, 3)


async def _until(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(3):
        while not condition():
            await asyncio.sleep(0.01)


def _bodies(stats: AsyncMock) -> list[dict[str, Any]]:
    return [call.kwargs["json_body"] for call in stats.await_args_list]


@pytest.fixture
def not_opted_out(monkeypatch) -> AsyncMock:
    check = AsyncMock(return_value=False)
    monkeypatch.setattr("app.services.meshloom_community.key_opted_out", check)
    return check


@pytest.mark.usefixtures("not_opted_out")
class TestAutomaticRebind:
    @pytest.mark.asyncio
    async def test_policy_off_rebinds_with_the_rounded_position(self, test_db, radio):
        await update_community(enabled=True, iata="LYS")
        with patch(
            "app.services.meshloom_community.stats_json", new=AsyncMock(return_value=BIND_OK)
        ) as stats:
            await put_iata_bind("LYS")  # the operator's bind: exact
            radio["info"] = {**INFO_EXACT, "adv_loc_policy": 0}
            note_radio_self_info(radio["info"])
            await _settle()

        assert _bodies(stats) == [
            {"iata": "LYS", "lat": 45.764043, "lon": 4.835659, "position_precision": "exact"},
            {"iata": "LYS", "lat": 45.76, "lon": 4.84, "position_precision": "rounded"},
        ]
        # Same IATA as stored, token minted for it.
        assert stats.await_args_list[1].kwargs["iata"] == "LYS"
        assert stats.await_args_list[1].args == ("PUT", "/v1/me/iata")

    @pytest.mark.asyncio
    async def test_position_change_rebinds(self, test_db, radio):
        await update_community(enabled=True, iata="LYS")
        with patch(
            "app.services.meshloom_community.stats_json", new=AsyncMock(return_value=BIND_OK)
        ) as stats:
            await put_iata_bind("LYS")
            radio["info"] = {**INFO_EXACT, "adv_lat": 45.8}
            note_radio_self_info(radio["info"])
            await _settle()

        assert [body["lat"] for body in _bodies(stats)] == [45.764043, 45.8]

    @pytest.mark.asyncio
    async def test_nothing_changed_no_rebind(self, test_db, radio):
        await update_community(enabled=True, iata="LYS")
        with patch(
            "app.services.meshloom_community.stats_json", new=AsyncMock(return_value=BIND_OK)
        ) as stats:
            await put_iata_bind("LYS")
            note_radio_self_info(dict(INFO_EXACT))
            await _settle()

        assert stats.await_count == 1
        assert observer_position._rebind_task is None

    @pytest.mark.asyncio
    async def test_small_move_of_a_rounded_position_does_not_rebind(self, test_db, radio):
        await update_community(enabled=True, iata="LYS")
        radio["info"] = {**INFO_EXACT, "adv_loc_policy": 0}
        with patch(
            "app.services.meshloom_community.stats_json", new=AsyncMock(return_value=BIND_OK)
        ) as stats:
            await put_iata_bind("LYS")
            note_radio_self_info({**radio["info"], "adv_lat": 45.7612})
            await _settle()

        assert stats.await_count == 1

    @pytest.mark.asyncio
    async def test_community_off_sends_nothing(self, test_db, radio):
        await update_community(enabled=False, iata="LYS")
        with patch(
            "app.services.meshloom_community.stats_json", new=AsyncMock(return_value=BIND_OK)
        ) as stats:
            note_radio_self_info(radio["info"])
            await _settle()

        stats.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_no_iata_sends_nothing(self, test_db, radio):
        await update_community(enabled=True)
        with patch(
            "app.services.meshloom_community.stats_json", new=AsyncMock(return_value=BIND_OK)
        ) as stats:
            note_radio_self_info(radio["info"])
            await _settle()

        stats.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_first_self_info_after_start_rebinds_once(self, test_db, radio):
        await update_community(enabled=True, iata="LYS")
        with patch(
            "app.services.meshloom_community.stats_json", new=AsyncMock(return_value=BIND_OK)
        ) as stats:
            # Debounce: three SELF_INFO in a row make one bind.
            for _ in range(3):
                note_radio_self_info(radio["info"])
            await _settle()
            note_radio_self_info(radio["info"])
            await _settle()

        assert stats.await_count == 1

    @pytest.mark.asyncio
    async def test_identity_not_accepted_waits(self, test_db, radio):
        await update_community(enabled=True, iata="LYS")
        with (
            patch(
                "app.services.meshloom_community.stats_json",
                new=AsyncMock(return_value=BIND_OK),
            ) as stats,
            patch("app.services.radio_ingest_gate.ingest_allowed", return_value=False),
        ):
            note_radio_self_info(radio["info"])
            await _settle()

        stats.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_failure_retries_then_gives_up(self, test_db, radio):
        await update_community(enabled=True, iata="LYS")
        failing = AsyncMock(side_effect=HTTPException(status_code=503, detail="down"))
        with patch("app.services.meshloom_community.stats_json", new=failing):
            note_radio_self_info(radio["info"])
            await _settle()

        # The first try plus the two retries, then nothing.
        assert failing.await_count == 3

    @pytest.mark.asyncio
    async def test_waiting_for_position_keeps_retrying_past_the_last_delay(
        self, test_db, radio, monkeypatch
    ):
        from app.services import meshloom_community

        monkeypatch.setattr(observer_position, "REBIND_WAITING_RETRY_S", 0.01)
        await update_community(enabled=True, iata="LYS")
        # Community waits for this position: every feature is held back until
        # a bind carrying it succeeds, so the worker does not give up.
        monkeypatch.setattr(meshloom_community, "_position_missing", True)
        down = HTTPException(status_code=503, detail="down")
        flaky = AsyncMock(side_effect=[down, down, down, down, down, BIND_OK])
        with patch("app.services.meshloom_community.stats_json", new=flaky):
            note_radio_self_info(radio["info"])
            await _settle()

        # The first try, the two retries, two more at the waiting pace, then the bind.
        assert flaky.await_count == 6
        assert meshloom_community.waiting_for_position() is False

    @pytest.mark.asyncio
    async def test_failure_then_success(self, test_db, radio):
        await update_community(enabled=True, iata="LYS")
        flaky = AsyncMock(side_effect=[HTTPException(status_code=503, detail="down"), BIND_OK])
        with patch("app.services.meshloom_community.stats_json", new=flaky):
            note_radio_self_info(radio["info"])
            await _settle()

        assert flaky.await_count == 2
        assert observer_position._last_bound == ("ab" * 32, publishable_position(INFO_EXACT))

    @pytest.mark.asyncio
    async def test_unexpected_error_counts_as_a_failure_and_the_worker_lives(self, test_db, radio):
        await update_community(enabled=True, iata="LYS")
        # A body missing a required field fails validation (not an
        # HTTPException): retried like any failure, never fatal.
        odd = {"iata": "LYS"}
        flaky = AsyncMock(side_effect=[odd, BIND_OK])
        with patch("app.services.meshloom_community.stats_json", new=flaky):
            note_radio_self_info(radio["info"])
            await _settle()

        assert flaky.await_count == 2
        assert observer_position._last_bound == ("ab" * 32, publishable_position(INFO_EXACT))

    @pytest.mark.asyncio
    async def test_bind_sent_while_the_worker_waited_for_the_lock_is_not_sent_twice(
        self, test_db, radio
    ):
        from app.services import meshloom_community

        await update_community(enabled=True, iata="LYS")
        with patch(
            "app.services.meshloom_community.stats_json", new=AsyncMock(return_value=BIND_OK)
        ) as stats:
            async with meshloom_community._update_lock:
                # A join or an IATA change holds the lock; the worker, past its
                # debounce, waits for it.
                note_radio_self_info(radio["info"])
                await asyncio.sleep(0.1)
                assert stats.await_count == 0
                await put_iata_bind("LYS")  # sends this very position
            await _settle()

        assert stats.await_count == 1

    @pytest.mark.asyncio
    async def test_self_info_event_handler_notes_the_payload(self, radio):
        from app.event_handlers import on_self_info

        with patch.object(observer_position, "note_radio_self_info") as note:
            await on_self_info(SimpleNamespace(payload=INFO_EXACT))
        note.assert_called_once_with(INFO_EXACT)


@pytest.fixture
def community(monkeypatch):
    """Community's answers: ``opted_out`` sets what it holds for the key."""
    state = SimpleNamespace(opted_out=False, refusal=None, lost=False, binds=0, checks=0)

    async def request(method: str, path: str, **_kwargs: Any) -> httpx.Response:
        assert (method, path) == ("GET", "/v1/me/stats")
        state.checks += 1
        if state.refusal is not None:
            return state.refusal
        if state.opted_out:
            return httpx.Response(403, json={"detail": "left", "code": "opted_out"})
        return httpx.Response(200, json={"iata": "LYS"})

    async def bind(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        if state.lost:
            raise HTTPException(status_code=503, detail="lost")
        state.binds += 1
        state.opted_out = False  # what Community does
        return BIND_OK

    monkeypatch.setattr("app.services.meshloom_community.stats_request", request)
    monkeypatch.setattr("app.services.meshloom_community.stats_json", bind)
    return state


def _come_back(info: dict[str, Any]) -> None:
    deny_ingest()
    allow_ingest(begin_connection_session())
    note_radio_connected(info)


class TestOptOutCheck:
    """Only the user lifts an opt-out: every automatic bind asks Community first."""

    @pytest.mark.asyncio
    async def test_first_bind_after_a_start_respects_the_opt_out(
        self, test_db, radio, community, monkeypatch
    ):
        monkeypatch.setattr(observer_position, "RETURN_REBIND_INTERVAL_S", 0.0)
        await update_community(enabled=True, iata="LYS")
        community.opted_out = True
        note_radio_connected(radio["info"])
        await _settle()
        assert (community.binds, community.checks) == (0, 1)
        # Neither a move nor another self_info asks again on this connection.
        radio["info"] = {**INFO_EXACT, "adv_lat": 45.8}
        note_radio_self_info(radio["info"])
        await _settle()
        assert (community.binds, community.checks) == (0, 1)

        # Each return asks again, and binds once the key joined elsewhere.
        _come_back(radio["info"])
        await _settle()
        assert (community.binds, community.checks) == (0, 2)
        community.opted_out = False
        _come_back(radio["info"])
        await _settle()
        assert (community.binds, community.checks) == (1, 3)

    @pytest.mark.asyncio
    async def test_a_flapping_opted_out_radio_asks_once_an_hour(self, test_db, radio, community):
        await update_community(enabled=True, iata="LYS")
        community.opted_out = True
        note_radio_connected(radio["info"])
        await _settle()
        for _ in range(3):
            _come_back(radio["info"])
            await asyncio.sleep(0.05)
        assert (community.binds, community.checks) == (0, 1)

    @pytest.mark.asyncio
    async def test_a_move_on_the_same_connection_asks_too(self, test_db, radio, community):
        await update_community(enabled=True, iata="LYS")
        await put_iata_bind("LYS")
        community.opted_out = True
        radio["info"] = {**INFO_EXACT, "adv_lat": 45.8}
        note_radio_self_info(radio["info"])
        await _settle()
        assert (community.binds, community.checks) == (1, 1)

    @pytest.mark.asyncio
    async def test_a_lost_answer_does_not_hide_a_later_opt_out(
        self, test_db, radio, community, monkeypatch
    ):
        monkeypatch.setattr(observer_position, "REBIND_RETRY_DELAYS_S", (0.05,) * 50)
        await update_community(enabled=True, iata="LYS")
        await put_iata_bind("LYS")
        community.lost = True
        observer_position.confirm_stored_bind()  # the user's change had no answer
        await _until(lambda: community.checks > 0)
        community.opted_out = True
        community.lost = False
        await _settle()
        assert community.binds == 1

    @pytest.mark.asyncio
    async def test_the_user_may_lift_it(self, test_db, radio, community):
        await update_community(enabled=True, iata="LYS")
        community.opted_out = True
        note_radio_connected(radio["info"])
        await _settle()
        assert community.binds == 0
        await put_iata_bind("LYS")
        assert (community.binds, community.checks) == (1, 1)
        # Automatic binds are back.
        radio["info"] = {**INFO_EXACT, "adv_lat": 45.8}
        note_radio_self_info(radio["info"])
        await _settle()
        assert community.binds == 2

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "refusal",
        [
            httpx.Response(503),
            httpx.Response(429, json={"detail": "me rate limit"}),
            httpx.Response(401, json={"code": "token_signature"}),
            httpx.Response(403, text="<html>firewall</html>"),
            httpx.Response(200, text="<html>portal</html>"),
        ],
        ids=["503", "429", "401", "403-other", "200-not-json"],
    )
    async def test_a_failed_check_after_a_start_is_retried_and_never_binds(
        self, test_db, radio, community, monkeypatch, refusal
    ):
        monkeypatch.setattr(observer_position, "REBIND_RETRY_DELAYS_S", (0.05,) * 50)
        await update_community(enabled=True, iata="LYS")
        community.refusal = refusal
        note_radio_connected(radio["info"])
        await _until(lambda: community.checks > 2)
        assert community.binds == 0
        community.refusal = None
        await _settle()
        assert community.binds == 1


class TestLeftElsewhere:
    """``GET /community`` says the connected radio left from another client."""

    @pytest.fixture
    def announced(self, monkeypatch) -> AsyncMock:
        """Each status the tabs get, which makes them read ``GET /community`` again."""
        broadcast = AsyncMock()
        monkeypatch.setattr(
            "app.services.community_live.broadcast_community_live_status", broadcast
        )
        return broadcast

    @staticmethod
    async def _left(radio: dict[str, Any], community: SimpleNamespace) -> None:
        await update_community(enabled=True, iata="LYS")
        assert not (await community_status()).left_elsewhere
        community.opted_out = True
        note_radio_connected(radio["info"])
        await _settle()

    @pytest.mark.asyncio
    async def test_shown_without_another_request(self, test_db, radio, community, announced):
        await self._left(radio, community)
        await _until(lambda: announced.await_count == 1)
        status = await community_status()
        assert (status.enabled, status.left_elsewhere) == (True, True)
        assert (community.binds, community.checks) == (0, 1)

    @pytest.mark.asyncio
    async def test_cleared_by_the_users_bind(self, test_db, radio, community, announced):
        await self._left(radio, community)
        await bind_community_iata("LYS", lambda: put_iata_bind("LYS"))
        assert community.binds == 1
        assert not (await community_status()).left_elsewhere

    @pytest.mark.asyncio
    async def test_kept_when_the_users_bind_is_refused(self, test_db, radio, community, announced):
        await self._left(radio, community)
        community.lost = True
        with pytest.raises(HTTPException):
            await bind_community_iata("LYS", lambda: put_iata_bind("LYS"))
        assert (await community_status()).left_elsewhere

    @pytest.mark.asyncio
    async def test_kept_when_the_answer_is_lost_with_an_automatic_region(
        self, test_db, radio, community, announced, monkeypatch
    ):
        """The bind is asked about again, but the message stays until Community answers."""
        monkeypatch.setattr(observer_position, "REBIND_RETRY_DELAYS_S", (0.05,) * 50)
        await self._left(radio, community)
        await AppSettingsRepository.update_community(automatic_region=True)
        community.refusal = httpx.Response(503)
        lost = AsyncMock(side_effect=HTTPException(status_code=503, detail="down"))
        with pytest.raises(HTTPException):
            await bind_community_iata(None, lost)
        assert (await community_status()).left_elsewhere
        await _until(lambda: community.checks > 2)
        assert (await community_status()).left_elsewhere

        # The bind never arrived: still out, and nothing more is asked.
        community.refusal = None
        await _settle()
        checks = community.checks
        await _settle()
        assert (community.binds, community.checks) == (0, checks)
        assert (await community_status()).left_elsewhere
        assert announced.await_count == 1

    @pytest.mark.asyncio
    async def test_cleared_when_the_lost_bind_had_arrived(
        self, test_db, radio, community, announced
    ):
        await self._left(radio, community)
        community.opted_out = False
        observer_position.confirm_stored_bind()
        assert (await community_status()).left_elsewhere
        await _settle()
        assert community.binds == 1
        assert not (await community_status()).left_elsewhere
        await _until(lambda: announced.await_count == 2)

    @pytest.mark.asyncio
    async def test_a_flapping_radio_announces_once(self, test_db, radio, community, announced):
        await self._left(radio, community)
        for _ in range(3):
            _come_back(radio["info"])
            await asyncio.sleep(0.05)
        assert announced.await_count == 1

    @pytest.mark.asyncio
    async def test_cleared_by_another_radio(self, test_db, radio, community, announced):
        await self._left(radio, community)
        await _until(lambda: announced.await_count == 1)
        community.opted_out = False
        radio["info"] = {**INFO_EXACT, "public_key": "CD" * 32}
        _come_back(radio["info"])
        # At once, before Community is asked about the new radio.
        assert not (await community_status()).left_elsewhere
        await _until(lambda: announced.await_count > 1)
        await _settle()
        assert community.binds == 1
        assert not (await community_status()).left_elsewhere

    @pytest.mark.asyncio
    async def test_cleared_when_it_joined_again_elsewhere(
        self, test_db, radio, community, announced, monkeypatch
    ):
        monkeypatch.setattr(observer_position, "RETURN_REBIND_INTERVAL_S", 0.0)
        await self._left(radio, community)
        community.opted_out = False
        _come_back(radio["info"])
        await _settle()
        assert not (await community_status()).left_elsewhere
        # Found, then lifted.
        await _until(lambda: announced.await_count == 2)

    @pytest.mark.asyncio
    async def test_kept_while_the_radio_is_away_but_not_with_community_off(
        self, test_db, radio, community, announced
    ):
        await self._left(radio, community)
        info, radio["info"] = radio["info"], None
        assert (await community_status()).left_elsewhere
        radio["info"] = info
        await AppSettingsRepository.update_community(enabled=False)
        assert not (await community_status()).left_elsewhere

    @pytest.mark.asyncio
    async def test_the_announcement_is_a_community_live_status(self, test_db, monkeypatch):
        sent = AsyncMock()
        monkeypatch.setattr("app.websocket.ws_manager.broadcast", sent)
        await update_community(enabled=True, iata="LYS")
        sent.reset_mock()
        await broadcast_community_live_status()
        sent.assert_awaited_once()
        assert sent.await_args is not None
        event, payload = sent.await_args.args
        assert (event, payload["opted_out"]) == (WsEvent.COMMUNITY_LIVE, False)


class TestReturnAfterALostConnection:
    """The radio may have been registered as mobile meanwhile: bind again, unchanged."""

    @pytest.mark.asyncio
    async def test_unchanged_radio_binds_again(self, test_db, radio, community):
        await update_community(enabled=True, iata="LYS")
        note_radio_connected(radio["info"])
        await _settle()
        assert (community.binds, community.checks) == (1, 1)
        note_radio_connected(radio["info"])
        await _settle()
        assert community.binds == 1  # same connection

        _come_back(radio["info"])
        await _settle()
        assert (community.binds, community.checks) == (2, 2)

    @pytest.mark.asyncio
    async def test_flapping_connection_binds_once_an_hour(
        self, test_db, radio, community, monkeypatch
    ):
        await update_community(enabled=True, iata="LYS")
        await put_iata_bind("LYS")
        for _ in range(3):
            _come_back(radio["info"])
        await _settle()
        assert community.binds == 2

        # Back again within the hour: held, not lost.
        for _ in range(3):
            _come_back(radio["info"])
            await asyncio.sleep(0.05)
        assert community.binds == 2
        task = observer_position._rebind_task
        assert task is not None and not task.done()

        # The hour is over.
        assert observer_position._last_return_at is not None
        monkeypatch.setattr(
            observer_position,
            "_last_return_at",
            observer_position._last_return_at - observer_position.RETURN_REBIND_INTERVAL_S,
        )
        _come_back(radio["info"])
        await _settle()
        assert community.binds == 3

    @pytest.mark.asyncio
    async def test_held_return_binds_by_itself(self, test_db, radio, community, monkeypatch):
        monkeypatch.setattr(observer_position, "RETURN_REBIND_INTERVAL_S", 0.3)
        await update_community(enabled=True, iata="LYS")
        await put_iata_bind("LYS")
        _come_back(radio["info"])
        await _settle()
        _come_back(radio["info"])
        await _settle()
        assert community.binds == 3

    @pytest.mark.asyncio
    async def test_community_off_sends_nothing(self, test_db, radio, community):
        await update_community(enabled=True, iata="LYS")
        await put_iata_bind("LYS")
        await AppSettingsRepository.update_community(enabled=False)
        _come_back(radio["info"])
        await _settle()
        assert (community.binds, community.checks) == (1, 0)

    @pytest.mark.asyncio
    async def test_opted_out_key_is_never_bound(self, test_db, radio, community, monkeypatch):
        monkeypatch.setattr(observer_position, "RETURN_REBIND_INTERVAL_S", 0.0)
        await update_community(enabled=True, iata="LYS")
        await put_iata_bind("LYS")
        community.opted_out = True
        # It moved while away: this alone would bind.
        radio["info"] = {**INFO_EXACT, "adv_lat": 45.8}
        _come_back(radio["info"])
        await _settle()
        assert (community.binds, community.checks) == (1, 1)
        # Later changes on the same connection neither.
        radio["info"] = {**INFO_EXACT, "adv_lat": 45.9}
        note_radio_self_info(radio["info"])
        await _settle()
        assert community.binds == 1

        # The user joined again elsewhere: the next return registers.
        community.opted_out = False
        _come_back(radio["info"])
        await _settle()
        assert community.binds == 2

    @pytest.mark.asyncio
    async def test_a_failed_check_never_binds(self, test_db, radio, community, monkeypatch):
        monkeypatch.setattr(observer_position, "REBIND_WAITING_RETRY_S", 0.01)
        await update_community(enabled=True, iata="LYS")
        await put_iata_bind("LYS")
        community.refusal = httpx.Response(503)
        _come_back(radio["info"])
        await _until(lambda: community.checks > 4)  # past the short retries
        assert community.binds == 1
        community.refusal = None
        await _settle()
        assert community.binds == 2


class TestUnknownPositionPrecision:
    """A precision Community adds later must not turn a successful bind into a 500."""

    @pytest.mark.asyncio
    async def test_bind_with_an_unknown_precision_succeeds(self, test_db, radio):
        await update_community(enabled=True, iata="LYS")
        odd = {**BIND_OK, "position_precision": "approximate"}
        with patch("app.services.meshloom_community.stats_json", new=AsyncMock(return_value=odd)):
            result = await put_iata_bind("LYS")
        assert result.iata == "LYS"
        assert result.position_precision is None

    @pytest.mark.asyncio
    async def test_join_with_an_unknown_precision_turns_community_on(self, test_db, radio):
        from app.models import CommunityIataBindRequest
        from app.routers.community import put_me_iata
        from app.services.meshloom_community import get_community_effective

        odd = {**BIND_OK, "position_precision": "approximate"}
        with (
            patch("app.services.meshloom_community.stats_json", new=AsyncMock(return_value=odd)),
            patch("app.services.meshloom_community._reload_system_publisher", new=AsyncMock()),
            patch("app.services.community_live.sync_community_live", new=AsyncMock()),
        ):
            result = await put_me_iata(CommunityIataBindRequest(iata="LYS", enable=True))
        assert result.position_precision is None
        state = await get_community_effective()
        assert state.enabled is True and state.iata == "LYS"

    def test_me_stats_tolerates_an_unknown_precision(self):
        from app.models import CommunityMeStats

        stats = CommunityMeStats.model_validate(
            {
                "unique_hashes_24h": 1,
                "unique_hashes_7d": 2,
                "iata": "LYS",
                "concordance": "ok",
                "position_precision": "approximate",
            }
        )
        assert stats.position_precision is None

    def test_known_precisions_are_kept(self):
        from app.models import CommunityIataBindResult

        for value in ("exact", "rounded", None):
            parsed = CommunityIataBindResult.model_validate(
                {**BIND_OK, "position_precision": value}
            )
            assert parsed.position_precision == value
