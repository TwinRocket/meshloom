"""Store egress: on by default, and nothing leaves while ``store_online`` is off.

A DNS table and an ``httpx.AsyncClient`` recorder (``tests/share_fakes.py``) see every
lookup and request. With ``store_online`` false, Community on or off,
``store_fetch`` to every Store host, every ``/api/store`` route, the settings writes
and the background refresh make no lookup and no request. With it on, requests go only
to the hosts of ``STORE_ALLOWLIST`` (the hosts ``GET /api/store/status`` names), over
HTTPS, with the Meshloom ``User-Agent``. Turning it on starts the refresh loop; turning
it off stops the loop before its next tick and cancels the requests in flight.
"""

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.models import AppSettings, BackupExport, BackupRestoreRequest
from app.net.egress_guard import EgressBlocked
from app.plugins import custom_repos, store_egress
from app.plugins.store_egress import (
    STORE_ALLOWLIST,
    STORE_HOSTS,
    StoreOffline,
    note_store_online_changed,
    register_store_refresher,
    start_store_refresh,
    store_fetch,
)
from app.repository import AppSettingsRepository
from app.repository.plugins import PluginRepository
from tests.platform_support import NO_PLUGINS, not_on_windows
from tests.share_fakes import PUBLIC_IP, Dns, Recorder

_RealAsyncClient = httpx.AsyncClient
MAX = 64 * 1024


@pytest.fixture(autouse=True)
async def _reset_store():
    await store_egress.reset_store_egress_for_tests()
    yield
    await store_egress.reset_store_egress_for_tests()


@pytest.fixture
def dns(monkeypatch):
    return Dns(monkeypatch, {host: [PUBLIC_IP] for host in (*STORE_HOSTS, "evil.example")})


@pytest.fixture
def recorder(monkeypatch):
    return Recorder(monkeypatch, lambda request: httpx.Response(200, content=b"{}"))


@pytest.fixture(params=["community_off", "community_on"])
def community(request, monkeypatch):
    """The Store gate ignores Community: run each check with Community both ways."""
    if request.param == "community_on":
        state = SimpleNamespace(enabled=True, iata="CDG")
        monkeypatch.setattr(
            "app.services.meshloom_community.community_egress_state",
            AsyncMock(return_value=state),
        )
        monkeypatch.setattr(
            "app.services.meshloom_community.community_active", AsyncMock(return_value=True)
        )
    return request.param


async def _online_instance() -> None:
    await PluginRepository.create(
        plugin_id="com.example.weather",
        label="Weather",
        kind="custom",
        version="1.0.0",
        manifest={},
        repository="example/weather",
    )


def _hosts(recorder: Recorder) -> list[str]:
    return [r.headers["host"] for r in recorder.requests]


def _store_routes() -> list[tuple[str, str]]:
    from app.main import app
    from tests.test_community_off_no_egress import _walk_routes

    out = []
    for path, route in _walk_routes(app.routes):
        if path.startswith("/api/store"):
            for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
                out.append((method, re.sub(r"\{[^}]+\}", "x", path)))
    return out


async def _client():
    from app.main import app

    return _RealAsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


class TestDefaultOn:
    def test_model_default_is_on(self):
        assert AppSettings().store_online is True

    async def test_fresh_database_is_on(self, test_db):
        assert (await AppSettingsRepository.get()).store_online is True
        assert await store_egress.store_egress_allowed() is True

    async def test_nothing_leaves_by_default_with_nothing_installed(self, test_db, dns, recorder):
        """The promise of the user docs: on by default, and a new install sends nothing."""
        register_store_refresher(custom_repos.refresh_repositories)
        await store_egress.start_store_refresh()
        assert store_egress.store_refresh_running()
        for _ in range(5):
            await asyncio.sleep(0)
        assert await store_egress.run_store_refresh() is False
        async with await _client() as client:
            for path in ("/api/store/status", "/api/store/repositories", "/api/store/updates"):
                assert (await client.get(path)).status_code == 200
            await client.post("/api/store/refresh")
        assert recorder.requests == [] and dns.lookups == []

    async def test_settings_api_reads_and_writes_it(self, test_db, dns, recorder):
        async with await _client() as client:
            assert (await client.get("/api/settings")).json()["store_online"] is True
            response = await client.patch("/api/settings", json={"store_online": False})
            assert response.status_code == 200, response.text
            assert response.json()["store_online"] is False
            assert not store_egress.store_refresh_running()
            response = await client.patch("/api/settings", json={"store_online": True})
            assert response.json()["store_online"] is True
            assert store_egress.store_refresh_running()
            await client.patch("/api/settings", json={"store_online": False})
        assert not store_egress.store_refresh_running()
        assert recorder.requests == []

    def test_written_to_a_backup_so_an_off_is_not_lost(self):
        export = BackupExport(
            format="meshloom-backup-v1",
            exported_at=0,
            settings=AppSettings(store_online=False),
        )
        assert export.model_dump()["settings"]["store_online"] is False


class TestBackups:
    async def test_a_restore_can_turn_it_off_never_on(self, test_db):
        from app.services.backup import _restore_settings

        await _restore_settings(AppSettings.model_validate({"store_online": False}), [])
        assert (await AppSettingsRepository.get()).store_online is False
        assert not store_egress.store_refresh_running()

        await _restore_settings(AppSettings.model_validate({}), [])
        assert (await AppSettingsRepository.get()).store_online is False

        # Every default export says on: an old file must not undo the choice.
        await _restore_settings(AppSettings.model_validate({"store_online": True}), [])
        assert (await AppSettingsRepository.get()).store_online is False
        assert not store_egress.store_refresh_running()

    async def test_an_export_restored_round_trip_keeps_an_off(self, test_db):
        from app.services.backup import export_json, restore_json

        await AppSettingsRepository.update(store_online=False)
        exported = (await export_json()).model_dump(mode="json")
        assert exported["settings"]["store_online"] is False
        await AppSettingsRepository.update(store_online=True)
        await restore_json(BackupRestoreRequest.model_validate({**exported, "confirm": True}))
        assert (await AppSettingsRepository.get()).store_online is False


class TestOffNothingLeaves:
    @pytest.fixture(autouse=True)
    async def _store_off(self, test_db):
        await AppSettingsRepository.update(store_online=False)

    @pytest.mark.parametrize("host", STORE_HOSTS)
    async def test_store_fetch_refuses_before_any_lookup(
        self, test_db, dns, recorder, community, host
    ):
        with pytest.raises(StoreOffline) as info:
            await store_fetch("GET", f"https://{host}/index.json", max_response_bytes=MAX)
        assert info.value.code == "store_offline"
        assert recorder.requests == []
        assert dns.lookups == []

    async def test_store_routes_and_settings_writes_make_no_request(
        self, test_db, dns, recorder, community
    ):
        await _online_instance()
        routes = _store_routes()
        assert ("GET", "/api/store/status") in routes
        assert ("POST", "/api/store/repositories") in routes
        assert ("DELETE", "/api/store/repositories/x/x") in routes
        bodies = {("POST", "/api/store/repositories"): {"repository": "example/weather"}}
        async with await _client() as client:
            for method, path in routes:
                response = await client.request(method, path, json=bodies.get((method, path)))
                assert response.status_code < 500
                # 422 would mean the handler never ran: add a body above.
                assert response.status_code != 422, (method, path, response.text)
            assert (await client.patch("/api/settings", json={})).status_code == 200
            assert (
                await client.patch("/api/settings", json={"store_online": False})
            ).status_code == 200
        await asyncio.sleep(0.05)
        assert recorder.requests == []
        assert dns.lookups == []

    @not_on_windows(NO_PLUGINS)
    async def test_plugin_install_and_reinstall_make_no_request(
        self, test_db, dns, recorder, community
    ):
        """Installing (custom, store) or reinstalling a remote plugin
        while the Store is off resolves nothing and downloads nothing."""
        from app.net.egress_guard import HostAllowlist
        from app.plugins import installer

        resolved: list[str] = []

        async def resolver(plugin_id, version, repository):
            resolved.append(plugin_id)
            return installer.RemoteArchiveSource(
                tier="custom",
                entry={"id": plugin_id, "version": "1.0.0", "permissions": {}},
                archive_url="https://github.com/example/weather/releases/download/x.zip",
                expected_sha256="0" * 64,
                allowed_hosts=HostAllowlist.of("github.com"),
            )

        for kind in ("custom", "store"):
            installer.register_resolver(kind, resolver)
        try:
            await PluginRepository.create(
                plugin_id="com.example.restored",
                label="Restored",
                kind="custom",
                version="1.0.0",
                manifest={},
                repository="example/restored",
                attention={"type": "reinstall"},
            )
            restored = (await PluginRepository.get_by_plugin_id("com.example.restored"))[0]
            async with await _client() as client:
                for kind in ("custom", "store"):
                    response = await client.post(
                        "/api/plugins/install",
                        json={
                            "kind": kind,
                            "plugin_id": "example.weather",
                            "repository": "example/weather",
                            "granted_permissions": {},
                        },
                    )
                    assert response.status_code == 409, response.text
                    assert "store_offline" in response.text
                response = await client.post(f"/api/plugins/{restored['instance_id']}/reinstall")
                assert response.status_code == 409, response.text
                assert "store_offline" in response.text
        finally:
            for kind in ("custom", "store"):
                installer.register_resolver(kind, None)
        await asyncio.sleep(0.05)
        assert resolved == []
        assert recorder.requests == []
        assert dns.lookups == []

    async def test_background_loop_never_starts_and_never_runs(
        self, test_db, dns, recorder, community
    ):
        await _online_instance()
        calls: list[int] = []

        async def refresher() -> None:
            calls.append(1)
            await store_fetch("GET", "https://github.com/example/weather", max_response_bytes=MAX)

        register_store_refresher(refresher)
        await start_store_refresh()
        assert not store_egress.store_refresh_running()
        assert await store_egress.run_store_refresh() is False
        await asyncio.sleep(0.05)
        assert calls == []
        assert recorder.requests == []
        assert dns.lookups == []


class TestOn:
    async def test_only_allowlisted_hosts_over_https_with_the_user_agent(
        self, test_db, dns, recorder, community
    ):
        await AppSettingsRepository.update(store_online=True)
        for host in STORE_HOSTS:
            response = await store_fetch(
                "GET",
                f"https://{host}/x",
                max_response_bytes=MAX,
                headers={"User-Agent": "spoofed", "Accept": "application/json"},
            )
            assert response.status_code == 200
        assert _hosts(recorder) == list(STORE_HOSTS)
        assert {r.headers["user-agent"] for r in recorder.requests} == {
            store_egress.store_user_agent()
        }
        assert store_egress.store_user_agent().startswith("Meshloom/")
        assert all(r.url.scheme == "https" for r in recorder.requests)

    async def test_other_hosts_and_plain_http_are_refused_before_dns(self, test_db, dns, recorder):
        await AppSettingsRepository.update(store_online=True)
        for url, code in (
            ("https://evil.example/x", "egress_host_not_allowed"),
            ("https://api.meshloom.app/x", "egress_host_not_allowed"),
            ("http://github.com/x", "egress_scheme"),
        ):
            with pytest.raises(EgressBlocked) as info:
                await store_fetch("GET", url, max_response_bytes=MAX)
            assert info.value.code == code
        assert recorder.requests == []
        assert dns.lookups == []

    async def test_a_redirect_off_the_allowlist_is_refused(self, test_db, dns, monkeypatch):
        def answer(request: httpx.Request) -> httpx.Response:
            if request.headers["host"] == "github.com":
                return httpx.Response(302, headers={"Location": "https://evil.example/a.zip"})
            return httpx.Response(200, content=b"zip")

        recorder = Recorder(monkeypatch, answer)
        await AppSettingsRepository.update(store_online=True)
        with pytest.raises(EgressBlocked) as info:
            await store_fetch("GET", "https://github.com/o/r/a.zip", max_response_bytes=MAX)
        assert info.value.code == "egress_host_not_allowed"
        assert _hosts(recorder) == ["github.com"]

    async def test_status_names_exactly_the_guard_allowlist(self, test_db):
        async with await _client() as client:
            on = (await client.get("/api/store/status")).json()
            await AppSettingsRepository.update(store_online=False)
            off = (await client.get("/api/store/status")).json()
        assert off["enabled"] is False and on["enabled"] is True
        allowlisted = sorted(host for host, _port in STORE_ALLOWLIST.entries)
        assert on["hosts"] == allowlisted == sorted(STORE_HOSTS)
        assert all(port is None for _host, port in STORE_ALLOWLIST.entries)
        assert on["user_agent"] == store_egress.store_user_agent()
        assert on["refresh_interval_s"] == 6 * 3600
        assert on["sends"] == ["ip_address", "user_agent"]
        assert on["missed_when_disabled"] == ["updates"]
        assert on["last_refresh_at"] is None


class TestRefreshLoop:
    @not_on_windows(NO_PLUGINS)
    async def test_enabling_starts_it_and_disabling_stops_it(self, test_db, dns, recorder):
        await _online_instance()
        ran = asyncio.Event()
        calls: list[int] = []

        async def refresher() -> None:
            calls.append(1)
            await store_fetch("GET", "https://github.com/example/weather", max_response_bytes=MAX)
            ran.set()

        register_store_refresher(refresher)
        await AppSettingsRepository.update(store_online=True)
        assert store_egress.store_refresh_running()
        await asyncio.wait_for(ran.wait(), 3)
        assert _hosts(recorder) == ["github.com"]
        assert (await store_egress.store_status()).last_refresh_at is not None

        await AppSettingsRepository.update(store_online=False)
        assert not store_egress.store_refresh_running()
        # Nothing wakes it while off: not a new write, not a direct nudge.
        await note_store_online_changed(False)
        assert await store_egress.run_store_refresh() is False
        await asyncio.sleep(0.05)
        assert calls == [1]
        assert len(recorder.requests) == 1

    async def test_no_online_instance_means_no_refresh(self, test_db, dns, recorder):
        await PluginRepository.create(
            plugin_id="com.example.local", label="Local", kind="local", version="1", manifest={}
        )
        calls: list[int] = []

        async def refresher() -> None:
            calls.append(1)

        register_store_refresher(refresher)
        await AppSettingsRepository.update(store_online=True)
        assert store_egress.store_refresh_running()
        await asyncio.sleep(0.05)
        assert calls == []
        assert recorder.requests == []

    async def test_starts_at_boot_only_when_on(self, test_db):
        await AppSettingsRepository.update(store_online=False)
        await start_store_refresh()
        assert not store_egress.store_refresh_running()
        await AppSettingsRepository.update(store_online=True)
        await store_egress.stop_store_refresh()
        assert not store_egress.store_refresh_running()
        await start_store_refresh()
        assert store_egress.store_refresh_running()

    async def test_disabling_cancels_a_request_in_flight(self, test_db, monkeypatch):
        started = asyncio.Event()

        async def hanging(*_args, **_kwargs):
            started.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(store_egress, "follow_checked_redirects", hanging)
        await AppSettingsRepository.update(store_online=True)
        pending = asyncio.create_task(
            store_fetch("GET", "https://github.com/o/r", max_response_bytes=MAX)
        )
        await asyncio.wait_for(started.wait(), 3)
        await AppSettingsRepository.update(store_online=False)
        with pytest.raises(StoreOffline):
            await asyncio.wait_for(pending, 3)


class TestReviewFollowUps:
    """User info refused, refresh spacing, restore hook, narrowing only."""

    async def test_a_url_with_user_info_is_refused_before_any_lookup(self, test_db, dns, recorder):
        await AppSettingsRepository.update(store_online=True)
        for url in (
            "https://user:pw@github.com/o/r",
            "https://user@github.com/o/r",
            "https://:pw@raw.githubusercontent.com/o/r",
        ):
            with pytest.raises(EgressBlocked) as info:
                await store_fetch("GET", url, max_response_bytes=MAX)
            assert info.value.code == "egress_userinfo"
            assert info.value.permanent is True
        assert recorder.requests == []
        assert dns.lookups == []

    async def test_user_info_is_refused_even_before_the_consent_check_passes(
        self, test_db, dns, recorder
    ):
        await AppSettingsRepository.update(store_online=False)
        with pytest.raises(StoreOffline):
            await store_fetch("GET", "https://user:pw@github.com/o/r", max_response_bytes=MAX)
        assert recorder.requests == []

    async def test_allowed_hosts_only_narrow_the_store_allowlist(self, test_db, dns, recorder):
        from app.net.egress_guard import HostAllowlist

        await AppSettingsRepository.update(store_online=True)
        wider = HostAllowlist.of("evil.example", "github.com")
        with pytest.raises(EgressBlocked) as info:
            await store_fetch(
                "GET", "https://evil.example/x", max_response_bytes=MAX, allowed_hosts=wider
            )
        assert info.value.code == "egress_host_not_allowed"
        narrow = HostAllowlist.of("github.com")
        with pytest.raises(EgressBlocked):
            await store_fetch(
                "GET",
                "https://raw.githubusercontent.com/x",
                max_response_bytes=MAX,
                allowed_hosts=narrow,
            )
        ok = await store_fetch(
            "GET", "https://github.com/x", max_response_bytes=MAX, allowed_hosts=wider
        )
        assert ok.status_code == 200
        assert _hosts(recorder) == ["github.com"]

    @not_on_windows(NO_PLUGINS)
    async def test_ticks_are_never_closer_than_the_minimum_gap(self, test_db, monkeypatch):
        await _online_instance()
        await AppSettingsRepository.update(store_online=True)
        await store_egress.stop_store_refresh()
        now = [1_000_000.0]
        monkeypatch.setattr(store_egress._state, "clock", lambda: now[0])
        calls: list[int] = []

        async def refresher() -> None:
            calls.append(1)

        register_store_refresher(refresher)
        assert await store_egress.run_store_refresh() is True
        now[0] += store_egress.MIN_REFRESH_GAP_S - 1
        assert await store_egress.run_store_refresh() is False
        now[0] += 1
        assert await store_egress.run_store_refresh() is True
        assert calls == [1, 1]

    @not_on_windows(NO_PLUGINS)
    async def test_off_then_on_within_the_gap_waits_only_the_rest_of_it(self, test_db, monkeypatch):
        """A tick skipped by the minimum gap must not push the next
        refresh 6 h away."""
        await _online_instance()
        now = [1_000_000.0]
        monkeypatch.setattr(store_egress._state, "clock", lambda: now[0])
        calls: list[int] = []

        async def refresher() -> None:
            calls.append(1)

        register_store_refresher(refresher)
        delays: list[float] = []
        real_sleep = asyncio.sleep

        async def fake_sleep(delay: float) -> None:
            delays.append(delay)
            await real_sleep(3600)

        monkeypatch.setattr(
            store_egress,
            "asyncio",
            SimpleNamespace(
                sleep=fake_sleep,
                CancelledError=asyncio.CancelledError,
                create_task=asyncio.create_task,
                Lock=asyncio.Lock,
            ),
        )
        await AppSettingsRepository.update(store_online=True)
        for _ in range(50):
            if delays:
                break
            await real_sleep(0.01)
        assert calls == [1]
        # The loop then waits for the first hourly evaluation.
        assert delays == [store_egress.EVALUATE_INTERVAL_S]

        await AppSettingsRepository.update(store_online=False)
        now[0] += 120
        await AppSettingsRepository.update(store_online=True)
        for _ in range(50):
            if len(delays) == 2:
                break
            await real_sleep(0.01)
        assert calls == [1]
        assert delays[1] == store_egress.MIN_REFRESH_GAP_S - 120
        await store_egress.stop_store_refresh()

    @not_on_windows(NO_PLUGINS)
    async def test_writing_true_again_does_not_trigger_a_refresh(self, test_db, dns, recorder):
        await _online_instance()
        calls: list[int] = []

        async def refresher() -> None:
            calls.append(1)

        register_store_refresher(refresher)
        await AppSettingsRepository.update(store_online=True)
        task = store_egress._state.task
        for _ in range(20):
            if calls:
                break
            await asyncio.sleep(0.01)
        assert calls == [1]
        for _ in range(3):
            await AppSettingsRepository.update(store_online=True)
            await note_store_online_changed(True)
        await asyncio.sleep(0.05)
        assert calls == [1]
        assert store_egress._state.task is task

    async def test_a_restore_reapplies_the_consent_and_cancels_in_flight(
        self, test_db, monkeypatch
    ):
        from app.services.backup_sections import run_on_restore_hooks

        started = asyncio.Event()

        async def hanging(*_args, **_kwargs):
            started.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(store_egress, "follow_checked_redirects", hanging)
        await AppSettingsRepository.update(store_online=True)
        pending = asyncio.create_task(
            store_fetch("GET", "https://github.com/o/r", max_response_bytes=MAX)
        )
        await asyncio.wait_for(started.wait(), 3)
        # What a SQLite snapshot does: the column comes back off without the settings route.
        async with test_db.tx() as conn:
            await conn.execute("UPDATE app_settings SET store_online = 0 WHERE id = 1")
        await run_on_restore_hooks("sqlite")
        with pytest.raises(StoreOffline):
            await asyncio.wait_for(pending, 3)
        assert not store_egress.store_refresh_running()
