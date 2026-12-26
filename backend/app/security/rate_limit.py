"""Sliding-window limits kept in memory (single server process)."""

import time
from collections import deque

from fastapi import HTTPException

_hits: dict[str, deque[float]] = {}


def check_rate(key: str, limit: int, window_seconds: int) -> None:
    now = time.monotonic()
    if len(_hits) > 10_000:
        for stale in [k for k, v in _hits.items() if not v or now - v[-1] > 3600]:
            del _hits[stale]
    hits = _hits.setdefault(key, deque())
    while hits and now - hits[0] > window_seconds:
        hits.popleft()
    if len(hits) >= limit:
        retry_after = int(window_seconds - (now - hits[0])) + 1
        raise HTTPException(429, "Too many attempts. Try again later.", headers={"Retry-After": str(retry_after)})
    hits.append(now)


def reset() -> None:
    _hits.clear()
