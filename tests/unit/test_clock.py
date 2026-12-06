"""Clock behaviour: T-CLOCK-01 and the surrounding rules."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from silp_core.clock import SimClock, SystemClock

START = datetime(2026, 12, 6, tzinfo=UTC)


class FakeWall:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def test_one_wall_minute_is_one_sim_day_at_1440x() -> None:  # T-CLOCK-01
    wall = FakeWall()
    clock = SimClock(START, speed=1440, wall=wall)
    wall.t += 60
    assert clock.now() == START + timedelta(days=1)


def test_set_speed_does_not_jump_time() -> None:
    wall = FakeWall()
    clock = SimClock(START, speed=60, wall=wall)
    wall.t += 60  # one sim hour
    before = clock.now()
    clock.set_speed(1440)
    assert clock.now() == before
    wall.t += 60
    assert clock.now() == before + timedelta(days=1)


def test_jump_to_moves_forward_only() -> None:
    clock = SimClock(START, wall=FakeWall())
    target = START + timedelta(days=3)
    clock.jump_to(target)
    assert clock.now() == target
    with pytest.raises(ValueError, match="backwards"):
        clock.jump_to(START)


def test_invalid_construction_is_rejected() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        SimClock(datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="positive"):
        SimClock(START, speed=0)
    with pytest.raises(ValueError, match="positive"):
        SimClock(START, wall=FakeWall()).set_speed(-1)


async def test_sim_sleep_until_returns_quickly_at_high_speed() -> None:
    clock = SimClock(START, speed=86400)  # one sim day per wall second
    loop = asyncio.get_running_loop()
    began = loop.time()
    await clock.sleep_until(START + timedelta(hours=2))
    assert loop.time() - began < 1.0
    assert clock.now() >= START + timedelta(hours=2)


async def test_system_clock_sleep_until_past_returns_immediately() -> None:
    clock = SystemClock()
    await clock.sleep_until(clock.now() - timedelta(seconds=1))
    assert clock.now().tzinfo is not None
