"""When a pending wake may leave (``app/push/wake.py``, ``PhoneSchedule``): pure, no clock."""

from __future__ import annotations

import pytest

from app.push.wake import (
    BACKOFF_MAX_S,
    BURST,
    GAP_S,
    REFILL_S,
    RETRY_AFTER_MAX_S,
    SOCKET_GRACE_S,
    PhoneSchedule,
)


def _sent(schedule: PhoneSchedule, now: float) -> None:
    schedule.message(now)
    assert schedule.ready_at(now, socket_open=False) <= now
    schedule.begin(now)
    schedule.accepted()


def test_the_first_message_leaves_at_once_and_the_next_ones_share_a_wake():
    schedule = PhoneSchedule()
    _sent(schedule, 100)
    for now in (101, 102, 105):
        schedule.message(now)
        assert schedule.ready_at(now, socket_open=False) == 100 + GAP_S
    schedule.begin(110)
    assert schedule.oldest is None  # three messages, one wake


def test_a_burst_then_one_every_three_minutes():
    schedule = PhoneSchedule()
    # Twenty leave without waiting for more than the gap; what is refilled meanwhile adds one.
    now, sent = 0.0, []
    schedule.message(now)
    while now < 3600:
        at = max(now, schedule.ready_at(now, socket_open=False))
        if at > now:
            now = at
            continue
        schedule.begin(now)
        schedule.accepted()
        sent.append(now)
        schedule.message(now)
    burst = [at for at in sent if at <= BURST * GAP_S]
    assert len(burst) in (BURST, BURST + 1)
    late = sent[-5:]
    assert all(b - a == pytest.approx(REFILL_S) for a, b in zip(late, late[1:], strict=False))


def test_an_open_socket_defers_and_a_frame_drops():
    schedule = PhoneSchedule()
    schedule.message(10)
    schedule.message(40)  # the oldest message sets the limit
    assert schedule.ready_at(40, socket_open=True) == 10 + SOCKET_GRACE_S
    assert schedule.ready_at(40, socket_open=False) <= 40
    schedule.frame(41)
    assert schedule.oldest is None


def test_a_failed_wake_is_pending_again_unless_the_phone_showed_up():
    schedule = PhoneSchedule()
    schedule.message(10)
    oldest = schedule.begin(10)
    schedule.restore(oldest)
    assert schedule.oldest == 10

    oldest = schedule.begin(30)
    schedule.frame(31)
    schedule.restore(oldest)
    assert schedule.oldest is None


def test_back_off_doubles_to_an_hour_and_retry_after_wins():
    schedule = PhoneSchedule()
    assert [schedule.back_off(0, None) for _ in range(8)] == [
        60,
        120,
        240,
        480,
        960,
        1920,
        3600,
        3600,
    ]
    assert BACKOFF_MAX_S == 3600
    assert schedule.back_off(0, 7) == 7
    assert schedule.back_off(0, 0) == 1
    assert schedule.back_off(0, 10**8) == RETRY_AFTER_MAX_S
    schedule.message(5)
    assert schedule.ready_at(5, socket_open=False) == RETRY_AFTER_MAX_S
    schedule.new_address()
    assert schedule.ready_at(5, socket_open=False) <= 5
    assert schedule.back_off(0, None) == 60


def test_idle_only_when_nothing_is_worth_keeping():
    schedule = PhoneSchedule()
    assert schedule.idle(0)
    _sent(schedule, 0)
    assert not schedule.idle(1)
    assert schedule.idle(REFILL_S + 1)
