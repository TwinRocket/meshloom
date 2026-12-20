"""Updates on Windows: the service manager is faked, so this runs on every platform.

``TestNative`` makes the real calls, on Windows only, and changes nothing there.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.services import install_kind, oss_updates, update_apply, update_channel, windows_services
from app.services.windows_services import CHANNEL_SERVICES, UPDATE_SERVICE, ServiceError
from app.version_info import AppBuildInfo
from tests.platform_support import WINDOWS

RUNNING, STOPPED = 4, 1
ALL_SERVICES = ("MeshloomUpdate", "MeshloomChannelStable", "MeshloomChannelBeta")


class Computer:
    """The services, the folder only the updater writes, and the one the app writes."""

    def __init__(self, root: Path) -> None:
        self.update = root / "update"
        self.update.mkdir()
        self.services = dict.fromkeys(ALL_SERVICES, STOPPED)
        self.start_error = 0
        self.started: list[str] = []
        # What the updater writes as soon as it starts; None when it says nothing.
        self.answer: dict | None = {"state": "applying", "phase": "preparing"}

    def query(self, name: str) -> tuple[int, int]:
        return (0, self.services[name]) if name in self.services else (1060, 0)

    def start(self, name: str) -> int:
        if self.start_error:
            return self.start_error
        self.started.append(name)
        if name == UPDATE_SERVICE and self.answer is not None:
            self.services[name] = RUNNING
            self.status(**self.answer)
        return 0

    def status(self, **fields: object) -> None:
        body = {"schema": 1, "percent": None, "error": None, "started_at": int(time.time())}
        (self.update / "status.json").write_text(json.dumps({**body, **fields}), encoding="utf-8")

    def channel(self, channel: str, **fields: object) -> None:
        body = {
            "schema": 1,
            "channel": channel,
            "supported": True,
            "reason": None,
            "error": None,
            "updated_at": int(time.time()),
        }
        (self.update / "channel.json").write_text(json.dumps({**body, **fields}), encoding="utf-8")


@pytest.fixture
def computer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Computer:
    fake = Computer(tmp_path)
    monkeypatch.setenv("MESHLOOM_INSTALL_KIND", "windows")
    monkeypatch.setenv("MESHCORE_DATABASE_PATH", str(tmp_path / "data" / "meshcore.db"))
    monkeypatch.setenv("MESHLOOM_UPDATE_STATUS_PATH", str(fake.update / "status.json"))
    monkeypatch.delenv("MESHLOOM_UPDATE_JOB_PATH", raising=False)
    monkeypatch.delenv("MESHLOOM_UPDATE_HELPER", raising=False)
    monkeypatch.delenv("MESHLOOM_UPDATE_LATEST", raising=False)
    monkeypatch.setattr(windows_services, "_query", fake.query)
    monkeypatch.setattr(windows_services, "_start", fake.start)
    monkeypatch.setattr(update_apply, "WINDOWS_START_CHECK_SECONDS", 0.2)
    monkeypatch.setattr(update_apply, "WINDOWS_START_POLL_SECONDS", 0.01)
    monkeypatch.setattr(
        oss_updates,
        "get_app_build_info",
        lambda: AppBuildInfo(
            version="5.1.0", version_source="test", commit_hash=None, commit_source=None
        ),
    )
    oss_updates.reset_oss_update_cache()
    oss_updates._latest_payload = {"version": "5.2.0", "prerelease": None}
    oss_updates._checked_at = int(time.time())
    yield fake
    oss_updates.reset_oss_update_cache()


def test_names_are_the_ones_the_installer_creates() -> None:
    assert (UPDATE_SERVICE, *CHANNEL_SERVICES.values()) == ALL_SERVICES
    assert set(CHANNEL_SERVICES) == set(update_channel.CHANNELS)


@pytest.mark.parametrize("missing", [None, *ALL_SERVICES])
def test_supported_only_with_the_three_services(computer: Computer, missing: str | None) -> None:
    if missing:
        del computer.services[missing]
    assert install_kind.detect_install_kind() == ("windows", missing is None)


def test_a_service_the_app_may_not_query_still_exists(computer: Computer, monkeypatch) -> None:
    monkeypatch.setattr(windows_services, "_query", lambda _name: (5, 0))
    assert install_kind.detect_install_kind() == ("windows", True)


# ── an update ────────────────────────────────────────────────────────────────


async def test_an_update_starts_the_service_and_follows_it(computer: Computer) -> None:
    job = await update_apply.start_apply("windows", target="5.2.0")
    assert computer.started == [UPDATE_SERVICE]
    assert (job["state"], job["phase"], job["code"]) == ("applying", "preparing", None)
    # Nothing but the app's own record: the updater reads no request file.
    assert [p.name for p in update_apply.data_dir().iterdir()] == ["update-attempt.json"]
    computer.status(state="applying", phase="downloading", percent=40)
    assert update_apply.read_job()["percent"] == 40


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (1060, "updater_missing"),
        (2, "updater_missing"),
        (1058, "updater_disabled"),
        (5, "updater_refused"),
        (4551, "blocked_by_windows"),
        (1260, "blocked_by_windows"),
        (1053, "updater_failed"),
        (1056, "already_running"),
    ],
)
async def test_a_service_that_does_not_start_says_why(
    computer: Computer, error: int, code: str
) -> None:
    computer.start_error = error
    job = await update_apply.start_apply("windows", target="5.2.0")
    assert (job["state"], job["code"]) == ("failed", code)
    assert str(error) in job["error"]
    assert update_apply.read_job()["code"] == code
    # Not stuck: the next request goes through.
    computer.start_error = 0
    assert (await update_apply.start_apply("windows"))["state"] == "applying"


async def test_an_update_already_running_is_followed(computer: Computer) -> None:
    started = int(time.time()) - 60
    # An older attempt of the app hides it until the service manager tells.
    update_apply.write_job(state="failed", started_at=started - 600, target="5.2.0")
    computer.status(state="applying", phase="installing", percent=70, started_at=started)
    computer.start_error = 1056
    job = await update_apply.start_apply("windows", target="5.2.0")
    assert (job["state"], job["percent"], job["started_at"]) == ("applying", 70, started)


async def test_an_updater_that_ends_without_a_word_is_a_failure(computer: Computer) -> None:
    computer.answer = None
    job = await update_apply.start_apply("windows", target="5.2.0")
    assert (job["state"], job["code"]) == ("failed", "updater_failed")


async def test_an_old_status_is_not_an_answer(computer: Computer) -> None:
    computer.status(state="succeeded", started_at=int(time.time()) - 3600)
    computer.answer = None
    assert (await update_apply.start_apply("windows"))["state"] == "failed"


async def test_a_second_request_too_soon_has_its_code(computer: Computer) -> None:
    computer.answer = {"state": "cooldown", "error": "try again in 90 s"}
    job = await update_apply.start_apply("windows", target="5.2.0")
    assert (job["state"], job["code"]) == ("failed", "too_soon")


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"state": "failed", "code": "blocked_by_windows"}, "blocked_by_windows"),
        ({"state": "failed", "code": "new_version_does_not_start"}, "new_version_does_not_start"),
        ({"state": "failed", "code": "disk_full"}, "disk_full"),
        ({"state": "failed", "code": "network"}, "network"),
        ({"state": "failed", "code": "signature"}, "signature"),
        ({"state": "failed", "code": "not_available"}, "not_available"),
        ({"state": "failed", "code": "from_the_future"}, None),
        ({"state": "failed", "code": ["network"]}, None),
        ({"state": "failed"}, None),
        ({"state": "succeeded", "code": "network"}, None),
    ],
)
def test_the_code_of_status_json(computer: Computer, fields: dict, code: str | None) -> None:
    computer.status(**fields)
    assert update_apply.public_job()["code"] == code


def test_a_job_that_never_ends_has_its_code(computer: Computer) -> None:
    update_apply.write_job(state="applying", started_at=1)
    assert update_apply.expire_stale_applying_job()["code"] == "timed_out"
    assert update_apply.read_job()["code"] == "timed_out"


# ── the channel ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("already_running", [False, True])
async def test_a_channel_change_starts_its_service(
    computer: Computer, already_running: bool
) -> None:
    computer.channel("stable")
    if already_running:
        computer.start_error = 1056
    assert await update_channel.request_channel("beta") is True
    if not already_running:
        assert computer.started == ["MeshloomChannelBeta"]
    assert update_channel.settle()[0].state == "pending"
    computer.channel("beta")
    change, confirmed = update_channel.settle()
    assert (change.state, confirmed) == ("idle", True)
    assert update_channel.effective_channel() == "beta"


async def test_a_channel_service_that_does_not_start_says_why(computer: Computer) -> None:
    computer.channel("stable")
    computer.start_error = 1058
    await update_channel.request_channel("beta")
    change, _ = update_channel.settle()
    assert (change.state, change.failure, change.code) == (
        "failed",
        "start_failed",
        "updater_disabled",
    )


def test_without_its_services_the_installer_is_the_way(computer: Computer) -> None:
    computer.channel("beta")
    computer.services.clear()
    assert update_channel.channel_view() == update_channel.ChannelView(
        "beta", False, "helper_outdated"
    )


# ── the API and automatic updates ────────────────────────────────────────────


@pytest.fixture
def client(test_db):
    from app.main import app

    return TestClient(app)


def test_api_installs_and_reports(computer: Computer, client) -> None:
    computer.channel("stable")
    body = client.get("/api/updates").json()
    assert (body["install_kind"], body["apply_supported"]) == ("windows", True)
    assert (body["update_channel"], body["channel_choice_supported"]) == ("stable", True)
    assert body["package_channel"] is None
    response = client.post("/api/updates/apply")
    assert response.status_code == 202
    assert response.json()["job"]["state"] == "applying"
    assert computer.started == [UPDATE_SERVICE]
    computer.status(state="failed", phase="downloading", error="no route", code="network")
    assert client.get("/api/updates").json()["job"]["code"] == "network"


def test_api_without_the_services_is_409(computer: Computer, client) -> None:
    computer.services.clear()
    response = client.post("/api/updates/apply")
    assert (response.status_code, response.json()["detail"]) == (409, "apply_not_supported")


async def test_automatic_updates_start_the_service(computer: Computer, test_db) -> None:
    from app.repository import AppSettingsRepository

    computer.channel("stable")
    await AppSettingsRepository.update(
        auto_update=True, auto_update_window_start="00:00", auto_update_window_end="00:00"
    )
    with patch("app.auth.audit.record", new=AsyncMock()):
        await oss_updates._maybe_auto_apply()
    assert computer.started == [UPDATE_SERVICE]


def test_the_relay_is_told_a_kind_it_knows(computer: Computer) -> None:
    from app.services import remote

    assert remote.instance_info()["install_kind"] == "source"


# ── the real service manager ─────────────────────────────────────────────────


@pytest.mark.skipif(WINDOWS, reason="what other systems answer")
def test_no_service_manager_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MESHLOOM_INSTALL_KIND", "windows")
    assert install_kind.detect_install_kind() == ("windows", False)


@pytest.mark.skipif(not WINDOWS, reason="calls the Windows service manager")
class TestNative:
    MISSING = "MeshloomNoSuchService"
    # The event log always runs: starting it changes nothing.
    PRESENT = "EventLog"

    def test_a_running_service(self) -> None:
        assert windows_services._query(self.PRESENT) == (0, RUNNING)
        assert windows_services.stopped(self.PRESENT) is False
        with pytest.raises(ServiceError) as caught:
            windows_services.start(self.PRESENT)
        # Without administrator rights Windows refuses before it looks.
        assert caught.value.code in ("already_running", "updater_refused")

    def test_a_missing_service(self) -> None:
        assert windows_services._query(self.MISSING)[0] == 1060
        assert windows_services.stopped(self.MISSING) is False
        with pytest.raises(ServiceError) as caught:
            windows_services.start(self.MISSING)
        assert caught.value.code == "updater_missing"

    def test_presence_asks_for_each_service(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(windows_services, "UPDATE_SERVICE", self.PRESENT)
        monkeypatch.setattr(windows_services, "CHANNEL_SERVICES", {"stable": self.PRESENT})
        assert windows_services.updater_present() is True
        monkeypatch.setattr(windows_services, "CHANNEL_SERVICES", {"stable": self.MISSING})
        assert windows_services.updater_present() is False
