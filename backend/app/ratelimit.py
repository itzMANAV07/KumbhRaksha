"""In-memory sliding-window rate limiter dependencies for FastAPI routes."""
from __future__ import annotations

import collections
import json
import time
from typing import Callable

from fastapi import HTTPException, Request


class SlidingWindowLimiter:
    """Thread/async-loop-safe single-process sliding-window rate limiter."""

    def __init__(self, max_calls: int, window_seconds: int = 60) -> None:
        self.max_calls = max_calls
        self.window_seconds = window_seconds
        self._events: dict[str, collections.deque[float]] = collections.defaultdict(
            collections.deque
        )

    def check(self, key: str) -> None:
        """Record a call for key or raise HTTP 429 if the window limit is reached."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        bucket = self._events[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_calls:
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Please slow down.",
            )
        bucket.append(now)

    def reset(self) -> None:
        """Clear all tracked timestamps (intended for test isolation)."""
        self._events.clear()


chat_ip_limiter = SlidingWindowLimiter(max_calls=30, window_seconds=60)
report_ip_limiter = SlidingWindowLimiter(max_calls=30, window_seconds=60)
sos_chat_limiter = SlidingWindowLimiter(max_calls=5, window_seconds=60)


def limit_by_ip(limiter: SlidingWindowLimiter) -> Callable[[Request], None]:
    """Build a FastAPI dependency that rate-limits callers by client IP."""

    def _dependency(request: Request) -> None:
        client_host = request.client.host if request.client and request.client.host else "unknown"
        limiter.check(client_host)

    return _dependency


limit_chat_ip = limit_by_ip(chat_ip_limiter)
limit_report_ip = limit_by_ip(report_ip_limiter)


async def limit_sos_by_chat_id(request: Request) -> None:
    """Rate-limit POST /sos to 5 requests/minute per chat_id."""
    try:
        raw = await request.body()
        if not raw:
            return
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return
        chat_id = payload.get("chat_id")
    except Exception:
        return

    if isinstance(chat_id, str) and chat_id:
        sos_chat_limiter.check(chat_id)


def reset_all() -> None:
    """Reset all route rate limiters."""
    chat_ip_limiter.reset()
    report_ip_limiter.reset()
    sos_chat_limiter.reset()
