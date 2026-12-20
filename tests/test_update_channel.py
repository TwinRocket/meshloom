"""Update channel: what the machine follows, the candidate it gets, the switch."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.services import install_kind, oss_updates, update_apply, update_channel
from app.version_info import AppBuildInfo
from tests.platform_support import POSIX_MODES, not_on_windows

REASON = {"fr": "À la main.", "en": "By hand."}


def _release(version: str, **extra: object) -> dict:
    return {
        "version": version,
        "tag": version,
        "html_url": f"https://github.com/TwinRocket/meshloom/releases/tag/{version}",
        **extra,
    }


def _settings(auto_update: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        auto_update=auto_update,
        auto_update_window_start="00:00",
        auto_update_window_end="00:00",
        auto_update_weekdays=[0, 1, 2, 3, 4, 5, 6],
    )


class Host:
    """A faked machine: install kind, package source and root status directory."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.data = root / "data"
        self.data.mkdir()
        self.status = root / "update-status"
        self.status.mkdir()
        self.kind = "compose"
        self.helper = True
        self.suite: str | None = None
        self.version = "5.1.0"
        monkeypatch.setenv("MESHLOOM_UPDATE_JOB_PATH", str(self.data / "update-job.json"))
        monkeypatch.setenv("MESHLOOM_UPDATE_STATUS_PATH", str(self.status / "status.json"))
        monkeypatch.delenv("MESHLOOM_UPDATE_HELPER", raising=False)
        for target in (
            "app.services.install_kind.detect_install_kind",
            "app.routers.updates.detect_install_kind",
        ):
            monkeypatch.setattr(target, lambda: (self.kind, self.helper))
        monkeypatch.setattr(install_kind, "package_channel", lambda: self.suite)
        monkeypatch.setattr(
            oss_updates,
            "get_app_build_info",
            lambda: AppBuildInfo(
                version=self.version,
                version_source="test",
                commit_hash=None,
                commit_source=None,
            ),
        )

    def publish(self, channel: str | None = "stable", **fields: object) -> None:
        body = {
            "schema": 1,
            "channel": channel,
            "supported": True,
            "reason": None,
            "error": None,
            "updated_at": int(time.time()),
            **fields,
        }
        (self.status / "channel.json").write_text(json.dumps(body), encoding="utf-8")

    def triggers(self) -> list[str]:
        return sorted(path.name for path in self.data.glob("request-channel-*"))

    def record(self) -> dict:
        return json.loads((self.data / "update-channel.json").read_text(encoding="utf-8"))

    def age_request(self, seconds: int) -> None:
        record = self.record()
        record["requested_at"] -= seconds
        (self.data / "update-channel.json").write_text(json.dumps(record), encoding="utf-8")


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Host:
    return Host(tmp_path, monkeypatch)


# ── channel.json and the effective channel ───────────────────────────────────


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "{",
        "[]",
        '{"schema":2,"channel":"beta","supported":true}',
        '{"schema":true,"channel":"beta","supported":true}',
        "x" * (update_apply.STATUS_MAX_BYTES + 1),
    ],
)
def test_no_readable_channel_json_means_an_old_helper(host: Host, raw: str | None) -> None:
    if raw is not None:
        (host.status / "channel.json").write_text(raw, encoding="utf-8")
    assert update_channel.channel_view() == update_channel.ChannelView(
        None, False, "helper_outdated"
    )


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({}, ("stable", True, None)),
        ({"channel": "beta"}, ("beta", True, None)),
        ({"channel": "nightly"}, (None, False, "unknown")),
        ({"channel": ["beta"]}, (None, False, "unknown")),
        ({"supported": "yes"}, ("stable", False, "unknown")),
        (
            {"channel": None, "supported": False, "reason": "custom_source"},
            (None, False, "custom_source"),
        ),
        ({"supported": False, "reason": "armhf"}, ("stable", False, "armhf")),
        ({"supported": False, "reason": {"a": 1}}, ("stable", False, "unknown")),
        ({"supported": False, "reason": "<b>x</b>"}, ("stable", False, "unknown")),
    ],
)
def test_channel_json_is_checked(host: Host, fields: dict, expected: tuple) -> None:
    host.publish(**fields)
    assert update_channel.channel_view() == update_channel.ChannelView(*expected)


def test_the_package_source_wins_over_channel_json(host: Host) -> None:
    host.kind = "package"
    host.suite = "testing"
    host.publish("stable")
    assert update_channel.channel_view() == update_channel.ChannelView("beta", True, None)
    host.suite = None
    assert update_channel.channel_view() == update_channel.ChannelView(None, False, "no_source")


def test_a_package_without_channel_json_still_reports_its_source(host: Host) -> None:
    host.kind = "package"
    host.suite = "testing"
    assert update_channel.channel_view() == update_channel.ChannelView(
        "beta", False, "helper_outdated"
    )


@pytest.mark.parametrize("kind", ["addon", "container", "source"])
def test_other_installs_have_no_channel(host: Host, kind: str) -> None:
    host.kind, host.helper = kind, False
    host.publish("beta")
    assert update_channel.channel_view() == update_channel.ChannelView(None, False, "install_kind")


def test_helper_none_offers_no_choice(host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MESHLOOM_UPDATE_HELPER", "none")
    host.kind, host.helper, host.suite = "package", False, "stable"
    host.publish("stable")
    assert update_channel.channel_view() == update_channel.ChannelView(
        "stable", False, "helper_disabled"
    )


# ── the candidate ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("channel", "stable", "prerelease", "latest"),
    [
        ("stable", "5.1.0", "5.2.0-rc.2", "5.1.0"),
        ("beta", "5.1.0", "5.2.0-rc.2", "5.2.0-rc.2"),
        ("beta", "5.2.0", "5.2.0-rc.2", "5.2.0"),
        ("beta", "5.1.0", None, "5.1.0"),
        ("beta", "5.1.0", "5.2.0", "5.1.0"),  # not a candidate: malformed
        ("beta", "5.1.0", "5.2.0rc2", "5.1.0"),
        ("beta", "5.1.0", 7, "5.1.0"),
    ],
)
def test_beta_offers_the_higher_of_the_two(
    host: Host, channel: str, stable: str, prerelease: object, latest: str
) -> None:
    host.publish(channel)
    oss_updates._latest_payload = _release(stable, prerelease={"version": prerelease})
    status = oss_updates.get_update_status()
    assert status["latest"] == latest
    assert status["update_available"] is (latest != "5.1.0")
    # Always the stable release, whatever the channel.
    assert status["stable_reaches_current"] is True


@pytest.mark.parametrize("prerelease", [None, "5.2.0-rc.1", ["5.2.0-rc.1"], {}])
def test_a_malformed_prerelease_is_ignored(host: Host, prerelease: object) -> None:
    host.publish("beta")
    oss_updates._latest_payload = _release("5.1.0", prerelease=prerelease)
    assert oss_updates.get_update_status()["latest"] == "5.1.0"


def test_the_candidate_brings_its_own_release_page(host: Host) -> None:
    host.publish("beta")
    oss_updates._latest_payload = _release("5.1.0", prerelease=_release("5.2.0-rc.1"))
    assert oss_updates.get_update_status()["html_url"].endswith("/5.2.0-rc.1")


def test_back_on_stable_an_rc_is_offered_nothing_until_stable_is_higher(host: Host) -> None:
    host.publish("stable")
    host.version = "5.2.0-rc.1"
    oss_updates._latest_payload = _release("5.1.0", prerelease=_release("5.2.0-rc.2"))
    assert oss_updates.get_update_status()["update_available"] is False
    oss_updates._latest_payload = _release("5.2.0", prerelease=None)
    assert oss_updates.get_update_status()["update_available"] is True


@pytest.mark.parametrize(
    ("current", "below", "held"),
    [
        ("5.2.0-rc.1", "5.2.0-rc.3", True),  # rc numbers count
        ("5.2.0-rc.2", "5.2.0-rc.2", False),
        ("5.1.0", "5.2.0-rc.1", True),
        ("5.1.0", "5.2.0", False),  # the candidate does not reach the final
        ("5.2.0-rc.1", "nonsense", True),  # unreadable: held
    ],
)
def test_prerelease_hold_uses_full_semver(host: Host, current: str, below: str, held: bool) -> None:
    host.publish("beta")
    host.version = current
    candidate = _release("5.2.0-rc.3", auto_update_hold={"below": below, "reason": REASON})
    oss_updates._latest_payload = _release("5.1.0", prerelease=candidate)
    status = oss_updates.get_update_status()
    assert status["update_available"] is True
    assert status["auto_update_held"] is held
    assert status["auto_update_hold_reason"] == (REASON if held else None)


def test_the_stable_hold_also_applies_to_a_candidate(host: Host) -> None:
    host.publish("beta")
    oss_updates._latest_payload = _release(
        "5.1.0",
        auto_update_hold={"below": "6.0.0", "reason": REASON},
        prerelease=_release("6.0.0-rc.1"),
    )
    assert oss_updates.get_update_status()["auto_update_held"] is True


def test_the_prerelease_hold_does_not_reach_the_stable_channel(host: Host) -> None:
    host.publish("stable")
    candidate = _release("5.3.0-rc.1", auto_update_hold={"below": "5.2.0", "reason": REASON})
    oss_updates._latest_payload = _release("5.2.0", prerelease=candidate)
    assert oss_updates.get_update_status()["auto_update_held"] is False


# ── the switch ───────────────────────────────────────────────────────────────


async def test_compose_switch_touches_an_empty_file_and_waits(host: Host) -> None:
    host.publish("stable")
    assert await update_channel.request_channel("beta") is True
    assert host.triggers() == ["request-channel-beta"]
    assert (host.data / "request-channel-beta").read_bytes() == b""
    change, _ = update_channel.settle()
    assert (change.state, change.channel) == ("pending", "beta")

    with pytest.raises(update_channel.ChannelChangeBusy):
        await update_channel.request_channel("stable")

    host.publish("beta")
    change, confirmed = update_channel.settle()
    assert change == update_channel.ChannelChange()
    assert confirmed is True
    assert host.record()["requested"] is None


async def test_package_switch_uses_its_own_unit(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host.kind, host.suite = "package", "stable"
    host.publish("stable")
    request_dir = tmp_path / "var"
    monkeypatch.setattr(update_apply, "PACKAGE_REQUEST_PATH", request_dir / "request-update")
    with patch.object(
        update_apply, "package_path_watcher_active", new=AsyncMock(return_value=True)
    ) as watcher:
        await update_channel.request_channel("beta")
    assert watcher.await_args.args[0].name == "meshloom-channel-beta.path"
    assert [path.name for path in request_dir.iterdir()] == ["request-channel-beta"]
    # channel.json alone does not prove it: the source does.
    host.publish("beta")
    assert update_channel.settle()[0].state == "pending"
    host.suite = "testing"
    assert update_channel.settle()[0].state == "idle"


async def test_package_switch_falls_back_to_the_service(host: Host) -> None:
    host.kind, host.suite = "package", "testing"
    host.publish("beta")
    proc = AsyncMock(returncode=0)
    proc.communicate = AsyncMock(return_value=(b"", b""))
    with (
        patch.object(
            update_apply, "package_path_watcher_active", new=AsyncMock(return_value=False)
        ),
        patch.object(update_apply, "_unit_properties", new=AsyncMock(return_value={})),
        patch.object(update_apply, "_check_helper_started", new=AsyncMock()),
        patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=proc)) as run,
    ):
        await update_channel.request_channel("stable")
    assert run.await_args.args == (
        "systemctl",
        "start",
        "--no-block",
        "meshloom-channel-stable.service",
    )


async def test_a_masked_unit_fails_with_what_systemd_said(
    host: Host, caplog: pytest.LogCaptureFixture
) -> None:
    host.kind, host.suite = "package", "stable"
    host.publish("stable")
    with patch.object(
        update_apply,
        "start_package_channel_helper",
        new=AsyncMock(side_effect=RuntimeError("Unit meshloom-channel-beta.service is masked.")),
    ):
        await update_channel.request_channel("beta")
    change, confirmed = update_channel.settle()
    assert (change.state, change.failure) == ("failed", "start_failed")
    assert "masked" in (change.message or "")
    assert confirmed is False
    (record,) = [r for r in caplog.records if "update channel" in r.getMessage()]
    assert (record.levelname, bool(record.exc_info)) == ("WARNING", False)


async def test_a_refusal_is_shown_but_not_for_ever(host: Host) -> None:
    host.publish("stable")
    await update_channel.request_channel("beta")
    host.publish("stable", error="an update is running; try again when it is done")
    change, _ = update_channel.settle()
    assert (change.state, change.failure) == ("failed", "refused")
    assert change.message == "an update is running; try again when it is done"
    host.age_request(update_channel.CHANGE_TIMEOUT_SECONDS + update_channel.FAILURE_SHOWN_SECONDS)
    assert update_channel.settle()[0].state == "idle"


@pytest.mark.parametrize("age", [0, 3600])
async def test_an_error_from_before_the_request_is_not_about_it(host: Host, age: int) -> None:
    host.publish("stable", error="too recently", updated_at=int(time.time()) - age)
    assert update_channel.settle()[0].state == "idle"
    await update_channel.request_channel("beta")
    assert update_channel.settle()[0].state == "pending"


async def test_no_answer_fails_with_a_hint(host: Host) -> None:
    host.publish("stable")
    await update_channel.request_channel("beta")
    host.age_request(update_channel.CHANGE_TIMEOUT_SECONDS)
    change, _ = update_channel.settle()
    assert (change.state, change.failure) == ("failed", "timeout")
    assert change.message == update_channel.TIMEOUT_MESSAGE
    # The next request is allowed.
    assert await update_channel.request_channel("beta") is True


async def test_no_switch_while_an_update_applies(host: Host) -> None:
    host.publish("stable")
    update_apply.write_job(state="applying", phase="downloading", target="5.1.1")
    with pytest.raises(update_apply.UpdateApplyBusy):
        await update_channel.request_channel("beta")
    assert host.triggers() == []


# ── the confirmation ─────────────────────────────────────────────────────────


async def test_choosing_the_channel_already_followed_only_confirms(host: Host) -> None:
    host.publish("beta")
    assert update_channel.settle()[1] is False
    assert await update_channel.request_channel("beta") is False
    assert host.triggers() == []
    assert update_channel.settle()[1] is True


@pytest.mark.parametrize("raw", ["", "{", "[]", '{"beta_confirmed": "true"}'])
def test_an_unreadable_record_is_not_a_confirmation(host: Host, raw: str) -> None:
    host.publish("beta")
    (host.data / "update-channel.json").write_text(raw, encoding="utf-8")
    assert update_channel.settle()[1] is False


async def test_leaving_the_beta_outside_the_app_forgets_the_confirmation(host: Host) -> None:
    host.publish("beta")
    await update_channel.request_channel("beta")
    host.publish("stable")
    assert update_channel.settle()[1] is False
    host.publish("beta")
    assert update_channel.settle()[1] is False


@pytest.fixture
def auto_apply(host: Host, monkeypatch: pytest.MonkeyPatch):
    start = AsyncMock()
    monkeypatch.setattr(update_apply, "start_apply", start)
    monkeypatch.setattr(
        "app.repository.AppSettingsRepository.get", AsyncMock(return_value=_settings())
    )
    monkeypatch.setattr("app.auth.audit.record", AsyncMock())
    oss_updates._latest_payload = _release("5.1.1", prerelease=_release("5.2.0-rc.1"))
    return start


async def test_nothing_installs_itself_on_an_unconfirmed_beta(host: Host, auto_apply) -> None:
    host.publish("beta")
    await oss_updates._maybe_auto_apply()
    auto_apply.assert_not_called()
    # The final release neither: the helper installs what the beta serves.
    oss_updates._latest_payload = _release("5.1.1", prerelease=None)
    await oss_updates._maybe_auto_apply()
    auto_apply.assert_not_called()


async def test_a_confirmed_beta_installs_the_candidate(host: Host, auto_apply) -> None:
    host.publish("beta")
    await update_channel.request_channel("beta")
    await oss_updates._maybe_auto_apply()
    auto_apply.assert_awaited_once_with("compose", target="5.2.0-rc.1")


async def test_a_held_candidate_does_not_install_itself(host: Host, auto_apply) -> None:
    host.publish("beta")
    await update_channel.request_channel("beta")
    candidate = _release("5.2.0-rc.1", auto_update_hold={"below": "5.2.0-rc.1", "reason": REASON})
    oss_updates._latest_payload = _release("5.1.0", prerelease=candidate)
    await oss_updates._maybe_auto_apply()
    auto_apply.assert_not_called()


async def test_nothing_installs_itself_during_a_switch(host: Host, auto_apply) -> None:
    host.publish("stable")
    await update_channel.request_channel("beta")
    await oss_updates._maybe_auto_apply()
    auto_apply.assert_not_called()


async def test_the_stable_channel_installs_itself_as_before(host: Host, auto_apply) -> None:
    host.publish("stable")
    await oss_updates._maybe_auto_apply()
    auto_apply.assert_awaited_once_with("compose", target="5.1.1")


async def test_community_is_read_again_once_the_switch_is_over(
    host: Host, auto_apply, monkeypatch: pytest.MonkeyPatch
) -> None:
    host.publish("stable")
    await update_channel.request_channel("beta")
    oss_updates._checked_at = int(time.time())
    refresh = AsyncMock()
    monkeypatch.setattr(oss_updates, "refresh_oss_update_cache", refresh)

    async def answer(_delay: float) -> None:
        refresh.assert_not_called()
        host.publish("beta")

    monkeypatch.setattr(oss_updates.asyncio, "sleep", answer)
    await oss_updates.follow_channel_change()
    refresh.assert_awaited_once()
    # Automatic updates are on and their window is open: the status says "now", so now it is.
    auto_apply.assert_awaited_once_with("compose", target="5.2.0-rc.1")


async def test_confirming_the_beta_installs_without_waiting_for_the_next_check(
    host: Host, auto_apply, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.routers import updates

    host.publish("beta")
    oss_updates._checked_at = int(time.time())
    jobs: list = []
    monkeypatch.setattr(updates, "spawn", lambda job, name: jobs.append(job))

    body = await updates.change_update_channel(updates.UpdateChannelRequest(channel="beta"))
    assert body.next_auto_apply_at is not None
    for job in jobs:
        await job
    auto_apply.assert_awaited_once_with("compose", target="5.2.0-rc.1")


async def test_confirming_the_beta_out_of_the_window_only_arms_the_timer(
    host: Host, auto_apply, monkeypatch: pytest.MonkeyPatch
) -> None:
    host.publish("beta")
    oss_updates._checked_at = int(time.time())
    await update_channel.request_channel("beta")
    armed: list = []
    monkeypatch.setattr(oss_updates, "in_window", lambda *_args: False)
    monkeypatch.setattr(oss_updates, "_schedule_window_apply", armed.append)
    await oss_updates.recheck_auto_apply()
    assert len(armed) == 1
    auto_apply.assert_not_called()


# ── the API ──────────────────────────────────────────────────────────────────


@pytest.fixture
def client(host: Host, monkeypatch: pytest.MonkeyPatch):
    from app.main import app

    monkeypatch.setattr(
        "app.routers.updates.AppSettingsRepository.get", AsyncMock(return_value=_settings())
    )
    record = AsyncMock()
    monkeypatch.setattr("app.auth.audit.record", record)
    with TestClient(app) as test_client:
        test_client.audit = record  # type: ignore[attr-defined]
        oss_updates._latest_payload = _release("5.1.0", prerelease=_release("5.2.0-rc.1"))
        oss_updates._last_check_failed = False
        yield test_client


def test_api_switch_round_trip(host: Host, client) -> None:
    host.publish("stable")
    body = client.get("/api/updates").json()
    assert body["update_channel"] == "stable"
    assert body["channel_choice_supported"] is True
    assert body["channel_unavailable_reason"] is None
    assert body["channel_change"] == {
        "state": "idle",
        "channel": None,
        "failure": None,
        "message": None,
        "code": None,
    }
    assert body["update_available"] is False

    response = client.post("/api/updates/channel", json={"channel": "beta"})
    assert response.status_code == 202
    assert response.json()["channel_change"]["state"] == "pending"
    assert client.post("/api/updates/channel", json={"channel": "stable"}).status_code == 409

    host.publish("beta")
    body = client.get("/api/updates").json()
    assert body["channel_change"]["state"] == "idle"
    assert (body["update_channel"], body["beta_confirmed"]) == ("beta", True)
    assert (body["latest"], body["update_available"]) == ("5.2.0-rc.1", True)
    assert body["next_auto_apply_at"] is not None


def test_api_an_unconfirmed_beta_announces_no_install_time(host: Host, client) -> None:
    host.publish("beta")
    body = client.get("/api/updates").json()
    assert body["update_available"] is True
    assert (body["beta_confirmed"], body["next_auto_apply_at"]) == (False, None)
    # By hand stays allowed.
    with patch("app.routers.updates.start_apply", new=AsyncMock()) as start:
        assert client.post("/api/updates/apply").status_code == 202
    start.assert_awaited_once_with("compose", target="5.2.0-rc.1")


def test_api_no_manual_update_during_a_switch(host: Host, client) -> None:
    host.version = "5.0.0"
    host.publish("stable")
    client.post("/api/updates/channel", json={"channel": "beta"})
    response = client.post("/api/updates/apply")
    assert (response.status_code, response.json()["detail"]) == (409, "channel_change_in_progress")


def test_api_refusals(host: Host, client) -> None:
    response = client.post("/api/updates/channel", json={"channel": "beta"})
    assert (response.status_code, response.json()["detail"]) == (409, "channel_not_supported")
    host.publish("stable")
    update_apply.write_job(state="applying", phase="downloading")
    response = client.post("/api/updates/channel", json={"channel": "beta"})
    assert (response.status_code, response.json()["detail"]) == (409, "apply_in_progress")
    assert client.post("/api/updates/channel", json={"channel": "rc"}).status_code == 422
    assert host.triggers() == []


async def test_the_switch_is_audited(host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.routers.updates import UpdateChannelRequest, change_update_channel

    host.publish("beta")
    record = AsyncMock()
    monkeypatch.setattr("app.auth.audit.record", record)
    monkeypatch.setattr(
        "app.routers.updates.AppSettingsRepository.get", AsyncMock(return_value=_settings())
    )
    await change_update_channel(UpdateChannelRequest(channel="beta"))
    assert record.await_args.args[:2] == ("update.channel_changed", "success")
    assert record.await_args.kwargs["details"] == {"channel": "beta", "previous": "beta"}


@not_on_windows(POSIX_MODES)
def test_a_leftover_trigger_of_another_mode_is_replaced(host: Host) -> None:
    path = host.data / "request-channel-beta"
    path.write_text("old", encoding="utf-8")
    os.chmod(path, 0o400)
    update_apply.write_request_file(path, "")
    assert path.read_bytes() == b""
