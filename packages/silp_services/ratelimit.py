"""A small in-memory sliding-window rate limiter, one bucket per user or API key."""

from collections import defaultdict, deque

from silp_core.clock import Clock
from silp_core.errors import SilpError


class RateLimited(SilpError):
    """Too many requests; `retry_after` is how many seconds to wait."""

    def __init__(self, retry_after: int) -> None:
        super().__init__(f"rate limit reached; retry in {retry_after}s")
        self.retry_after = retry_after


class RateLimiter:
    """Allows `limit` calls per `window_seconds` for each key. Single process only."""

    def __init__(self, clock: Clock, limit: int = 120, window_seconds: float = 60.0) -> None:
        self._clock = clock
        self._limit = limit
        self._window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        """Count one call for `key`, or raise RateLimited."""
        now = self._clock.now().timestamp()
        hits = self._hits[key]
        while hits and hits[0] <= now - self._window:
            hits.popleft()
        if len(hits) >= self._limit:
            raise RateLimited(max(1, int(hits[0] + self._window - now) + 1))
        hits.append(now)
