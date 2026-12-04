"""In-memory sliding-window rate limiter (one process, so no shared store is needed)."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable


class SlidingWindow:
    def __init__(self, limit: int, window_s: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit = limit
        self.window_s = window_s
        self.clock = clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str) -> bool:
        """Record an attempt for ``key``; False if the key is over its limit (the attempt is not counted)."""
        t = self.clock()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= t - self.window_s:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(t)
            if len(self._hits) > 10_000:  # drop idle keys so memory stays bounded
                for k in [k for k, v in self._hits.items() if not v or v[-1] <= t - self.window_s]:
                    del self._hits[k]
            return True


class LoginLimiter:
    """Per-IP and global limits on login attempts."""

    def __init__(
        self, per_ip: int, global_limit: int, window_s: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.per_ip = SlidingWindow(per_ip, window_s, clock)
        self.total = SlidingWindow(global_limit, window_s, clock)

    def allow(self, ip: str) -> bool:
        return self.per_ip.hit(ip) and self.total.hit("*")
