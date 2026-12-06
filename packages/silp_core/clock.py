"""Clock abstraction: all Silp code reads time through this, never datetime.now() (FR-10)."""

import asyncio
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

# Polling (not asyncio.Event) is deliberate: SimClock speed changes and jumps must be noticed,
# so sleepers re-read the time at least this often.
_MAX_NAP_SECONDS = 0.25


class Clock(Protocol):
    """Source of time for the whole system."""

    def now(self) -> datetime:
        """Current time as a timezone-aware UTC datetime."""
        ...

    async def sleep_until(self, when: datetime) -> None:
        """Return once `now()` is at or past `when`."""
        ...


class SystemClock:
    """Real wall-clock time."""

    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep_until(self, when: datetime) -> None:
        while (remaining := (when - self.now()).total_seconds()) > 0:  # noqa: ASYNC110
            await asyncio.sleep(min(remaining, _MAX_NAP_SECONDS))


class SimClock:
    """Simulated time that runs `speed` times faster than the wall (1440 = one day per minute).

    `wall` is injectable so tests can drive time without sleeping.
    """

    def __init__(
        self,
        start: datetime,
        speed: float = 1.0,
        wall: Callable[[], float] = time.monotonic,
    ) -> None:
        if start.tzinfo is None:
            raise ValueError("start must be timezone-aware")
        if speed <= 0:
            raise ValueError("speed must be positive")
        self._wall = wall
        self._speed = speed
        self._anchor_sim = start
        self._anchor_wall = wall()

    @property
    def speed(self) -> float:
        """Current speed multiplier."""
        return self._speed

    def now(self) -> datetime:
        elapsed = (self._wall() - self._anchor_wall) * self._speed
        return self._anchor_sim + timedelta(seconds=elapsed)

    def set_speed(self, speed: float) -> None:
        """Change speed without a jump in simulated time."""
        if speed <= 0:
            raise ValueError("speed must be positive")
        self._anchor_sim = self.now()
        self._anchor_wall = self._wall()
        self._speed = speed

    def jump_to(self, when: datetime) -> None:
        """Move simulated time forward to `when` (the 'jump to next event' control)."""
        if when < self.now():
            raise ValueError("cannot jump backwards")
        self._anchor_sim = when
        self._anchor_wall = self._wall()

    async def sleep_until(self, when: datetime) -> None:
        while (remaining := (when - self.now()).total_seconds()) > 0:  # noqa: ASYNC110
            await asyncio.sleep(min(remaining / self._speed, _MAX_NAP_SECONDS))
