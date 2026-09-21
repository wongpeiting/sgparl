import threading
import time


class RateLimiter:
    """Fixed-window per-key counter. In-memory, per-process."""

    def __init__(self, limit: int = 300, window_seconds: int = 60,
                 now=time.monotonic):
        self.limit = limit
        self.window = window_seconds
        self._now = now
        self._buckets: dict[str, tuple[int, int]] = {}  # key -> (window_start, count)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        with self._lock:
            now = self._now()
            window_id = int(now // self.window)
            start, count = self._buckets.get(key, (window_id, 0))
            if start != window_id:
                start, count = window_id, 0
            if count >= self.limit:
                self._buckets[key] = (start, count)
                return False
            self._buckets[key] = (start, count + 1)
            return True
