"""Scheduled daily radio reboot (app/services/radio_scheduled_reboot.py)."""

import time as _time
from contextlib import asynccontextmanager
from datetime import date, datetime

import pytest

from app.repository import AppSettingsRepository
from app.services import radio_scheduled_reboot as sched


class FakeCommands:
    def __init__(self):
        self.reboots = 0

    async def reboot(self):
        self.reboots += 1


class FakeMeshCore:
    def __init__(self):
        self.commands = FakeCommands()


class FakeManager:
    def __init__(self, *, connected=True, setup=True, desired=True):
        self.is_connected = connected
        self.is_setup_complete = setup
        self.connection_desired = desired
        self.expected_reboot = None
        self.mc = FakeMeshCore()
        self.noted: list[str] = []
        self.operations: list[str] = []

    @asynccontextmanager
    async def radio_operation(self, name, **_kwargs):
        self.operations.append(name)
        yield self.mc

    def note_expected_reboot(self, reason):
        self.noted.append(reason)
        self.expected_reboot = reason


@pytest.fixture
def manager(monkeypatch):
    fake = FakeManager()
    monkeypatch.setattr(sched, "_manager", lambda: fake)
    monkeypatch.setattr(sched, "_last_reboot_day", None)
    monkeypatch.setattr(sched, "_armed", None)
    return fake


class TestDueDay:
    def test_due_from_the_minute_for_the_window(self):
        assert sched.due_day(datetime(2026, 12, 6, 4, 0), "04:00", None) == date(2026, 12, 6)
        assert sched.due_day(datetime(2026, 12, 6, 4, 9, 59), "04:00", None) == date(2026, 12, 6)

    def test_not_due_before_or_after_the_window(self):
        assert sched.due_day(datetime(2026, 12, 6, 3, 59, 59), "04:00", None) is None
        assert sched.due_day(datetime(2026, 12, 6, 4, 10), "04:00", None) is None
        assert sched.due_day(datetime(2026, 12, 6, 15, 0), "04:00", None) is None

    def test_once_per_day(self):
        now = datetime(2026, 12, 6, 4, 1)
        assert sched.due_day(now, "04:00", date(2026, 12, 6)) is None
        assert sched.due_day(now, "04:00", date(2026, 12, 5)) == date(2026, 12, 6)

    def test_a_slot_that_started_before_arming_is_not_due(self):
        now = datetime(2026, 12, 6, 4, 5)
        assert sched.due_day(now, "04:00", None, datetime(2026, 12, 6, 4, 3)) is None
        assert sched.due_day(now, "04:00", None, datetime(2026, 12, 6, 4, 0)) == date(2026, 12, 6)

    def test_midnight(self):
        assert sched.due_day(datetime(2026, 12, 6, 0, 5), "00:00", None) == date(2026, 12, 6)


@pytest.fixture
def paris(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Paris")
    _time.tzset()
    yield
    monkeypatch.undo()
    _time.tzset()


@pytest.mark.skipif(not hasattr(_time, "tzset"), reason="needs time.tzset")
def test_follows_host_local_time_across_dst(paris):
    # Spring forward 2026-03-29: 02:30 does not exist; the slot moves one hour later
    # (update_window._local_wall_clock), so the day still gets its reboot.
    day = date(2026, 3, 29)
    assert sched.due_day(datetime(2026, 3, 29, 3, 35), "02:30", None) == day
    assert sched.due_day(datetime(2026, 3, 29, 3, 5), "02:30", None) is None
    # Autumn 2026-10-25: 02:30 happens twice; only the first occurrence is due.
    first = datetime(2026, 10, 25, 2, 35).replace(fold=0)
    assert sched.due_day(first, "02:30", None) == date(2026, 10, 25)
    # An aware UTC instant is judged in host local time: 03:00 UTC is 04:00 in Paris.
    from datetime import UTC

    assert sched.due_day(datetime(2026, 12, 6, 3, 0, tzinfo=UTC), "04:00", None) == date(
        2026, 12, 6
    )


@pytest.mark.asyncio
async def test_reboot_now_sends_a_planned_reboot(manager):
    assert await sched.reboot_now("04:00") is True
    assert manager.mc.commands.reboots == 1
    assert manager.noted == ["scheduled"]
    assert manager.operations == ["scheduled_reboot"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("attrs", "reason"),
    [
        ({"is_connected": False}, "not connected"),
        ({"is_setup_complete": False}, "setup"),
        ({"connection_desired": False}, "paused"),
        ({"expected_reboot": "clock_sync"}, "another planned reboot"),
    ],
)
async def test_reboot_now_skips_a_radio_that_cannot_take_it(manager, caplog, attrs, reason):
    for key, value in attrs.items():
        setattr(manager, key, value)
    caplog.set_level("INFO")
    assert await sched.reboot_now("04:00") is False
    assert manager.mc.commands.reboots == 0
    assert manager.noted == []
    assert reason in caplog.text


@pytest.mark.asyncio
async def test_reboot_failure_is_logged_not_raised(manager, caplog):
    async def boom():
        raise RuntimeError("link down")

    manager.mc.commands.reboot = boom
    assert await sched.reboot_now("04:00") is False
    assert manager.noted == []
    assert "failed" in caplog.text


@pytest.mark.asyncio
async def test_check_once_does_nothing_while_off(test_db, manager):
    assert await sched.check_once(datetime(2026, 12, 6, 4, 0)) is False
    assert manager.mc.commands.reboots == 0


@pytest.mark.asyncio
async def test_check_once_reboots_once_a_day(test_db, manager):
    await AppSettingsRepository.update(
        radio_scheduled_reboot_enabled=True, radio_scheduled_reboot_time="04:00"
    )
    assert await sched.check_once(datetime(2026, 12, 6, 4, 0)) is True
    # The next passes in the same window, even with the radio back, do nothing.
    manager.expected_reboot = None
    assert await sched.check_once(datetime(2026, 12, 6, 4, 0, 30)) is False
    assert await sched.check_once(datetime(2026, 12, 7, 4, 2)) is True
    assert manager.mc.commands.reboots == 2


@pytest.mark.asyncio
async def test_a_skipped_pass_retries_within_the_window(test_db, manager):
    await AppSettingsRepository.update(radio_scheduled_reboot_enabled=True)
    manager.is_connected = False
    assert await sched.check_once(datetime(2026, 12, 6, 4, 0)) is False
    manager.is_connected = True
    assert await sched.check_once(datetime(2026, 12, 6, 4, 1)) is True


@pytest.mark.asyncio
async def test_settings_round_trip_and_validation(test_db, client):
    settings = await AppSettingsRepository.get()
    assert settings.radio_scheduled_reboot_enabled is False
    assert settings.radio_scheduled_reboot_time == "04:00"

    response = await client.patch(
        "/api/settings",
        json={"radio_scheduled_reboot_enabled": True, "radio_scheduled_reboot_time": "3:30"},
    )
    assert response.status_code == 422  # strict HH:MM

    response = await client.patch(
        "/api/settings",
        json={"radio_scheduled_reboot_enabled": True, "radio_scheduled_reboot_time": "03:30"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["radio_scheduled_reboot_enabled"] is True
    assert body["radio_scheduled_reboot_time"] == "03:30"


@pytest.mark.asyncio
async def test_turning_it_on_inside_the_window_waits_for_the_next_day(test_db, manager):
    await AppSettingsRepository.update(radio_scheduled_reboot_enabled=True)
    assert await sched.check_once(datetime(2026, 12, 6, 4, 7)) is False
    assert await sched.check_once(datetime(2026, 12, 6, 4, 8)) is False
    assert await sched.check_once(datetime(2026, 12, 7, 4, 0, 10)) is True


@pytest.mark.asyncio
async def test_changing_the_time_to_one_just_passed_does_not_reboot(test_db, manager):
    await AppSettingsRepository.update(
        radio_scheduled_reboot_enabled=True, radio_scheduled_reboot_time="04:00"
    )
    assert await sched.check_once(datetime(2026, 12, 6, 14, 5)) is False
    await AppSettingsRepository.update(radio_scheduled_reboot_time="14:00")
    assert await sched.check_once(datetime(2026, 12, 6, 14, 6)) is False
    assert manager.mc.commands.reboots == 0


@pytest.mark.asyncio
async def test_a_restart_inside_the_window_sends_no_second_reboot(test_db, manager, monkeypatch):
    await AppSettingsRepository.update(radio_scheduled_reboot_enabled=True)
    assert await sched.check_once(datetime(2026, 12, 6, 4, 0)) is True
    # Meshloom restarts: the in-memory state is gone.
    monkeypatch.setattr(sched, "_last_reboot_day", None)
    monkeypatch.setattr(sched, "_armed", None)
    manager.expected_reboot = None
    assert await sched.check_once(datetime(2026, 12, 6, 4, 3)) is False
    assert manager.mc.commands.reboots == 1
