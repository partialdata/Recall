import threading
import time
from typing import Deque, Dict, Tuple
from collections import deque


class SlidingWindowRateLimiter:
    """Tiny in-memory rate limiter to prevent unbounded hammering."""

    def __init__(self, limit: int, window_seconds: int) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self.requests: Dict[str, Deque[float]] = {}
        self.lock = threading.Lock()

    def allow(self, key: str) -> Tuple[bool, int]:
        now = time.time()
        with self.lock:
            bucket = self.requests.setdefault(key, deque())
            while bucket and now - bucket[0] > self.window_seconds:
                bucket.popleft()
            if len(bucket) >= self.limit:
                return False, int(self.window_seconds - (now - bucket[0]))
            bucket.append(now)
            return True, self.limit - len(bucket)
