"""Client-side rate limiting, per model.

Free-tier Gemini quotas are small (5 requests/minute for gemini-3.6-flash, 15 for
gemini-3.5-flash-lite) and a single analysis needs ~30 calls. Firing them
concurrently and retrying on 429 burns attempts and loses work. Instead every
call waits for a slot in a sliding one-minute window, so the pipeline paces
itself to whatever quota it has been given.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Callable


def parse_rpm(spec: str) -> dict[str, int]:
    """Parse ``"model-a:15,model-b:5"`` into ``{"model-a": 15, "model-b": 5}``."""
    limits: dict[str, int] = {}
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        model, _, value = part.rpartition(":")
        if not model or not value.strip().isdigit():
            raise ValueError(f"bad MODEL_RPM entry {part!r}; expected model:requests_per_minute")
        limits[model.strip()] = int(value)
    return limits


#: Free-tier limits for models a .env written before they were used may not
#: list: the embedding fallback counts 100 texts a minute, like the primary.
BUILT_IN_RPM: dict[str, int] = {"gemini-embedding-001": 100, "gemini-embedding-2": 100}


class RateLimiter:
    """Blocks callers until a request slot is free for the given model."""

    def __init__(
        self,
        limits: dict[str, int],
        *,
        default: int | None = None,
        window: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.limits = dict(limits)
        self.default = default
        self.window = window
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._calls: dict[str, deque[float]] = {}

    def limit_for(self, model: str) -> int | None:
        return self.limits.get(model, BUILT_IN_RPM.get(model, self.default))

    def acquire(self, model: str, cost: int = 1) -> float:
        """Wait for ``cost`` slots; return how many seconds were spent waiting.

        ``cost`` is for embedding calls: the free tier counts every text in a
        batch as one request, so a batch of 64 uses 64 of the minute's 100.
        """
        limit = self.limit_for(model)
        if not limit:
            return 0.0
        cost = max(1, min(cost, limit))

        waited = 0.0
        while True:
            with self._lock:
                calls = self._calls.setdefault(model, deque())
                now = self._clock()
                while calls and now - calls[0] >= self.window:
                    calls.popleft()
                if len(calls) + cost <= limit:
                    calls.extend([now] * cost)
                    return waited
                delay = calls[len(calls) + cost - limit - 1] + self.window - now
            # Sleep outside the lock so other models are not blocked.
            pause = max(delay, 0.0) + 0.25
            self._sleep(pause)
            waited += pause


_shared: RateLimiter | None = None
_shared_lock = threading.Lock()


def shared_limiter(spec: str, default: int | None) -> RateLimiter:
    """One limiter per process: quotas are per API key, not per request."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = RateLimiter(parse_rpm(spec), default=default)
        return _shared
