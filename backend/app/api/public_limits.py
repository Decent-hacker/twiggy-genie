"""Process-local abuse guard for the public Genie chat endpoint.

Active only when TWIGGY_PUBLIC_ORIGIN is set. State lives in this process, so
limits are per server instance and reset on restart. Client identity is
``request.client.host``; forwarded headers are deliberately ignored because
they are client-controlled.

Env (read on every call):
  TWIGGY_CHAT_PER_IP_PER_MINUTE  default 60
  TWIGGY_CHAT_GLOBAL_PER_MINUTE  default 120
  TWIGGY_CHAT_MAX_TURNS          optional positive total per server boot
"""

from __future__ import annotations

import math
import os
import threading
import time
from collections import deque

from fastapi import HTTPException, Request

WINDOW_SECONDS = 60.0
DEFAULT_PER_IP = 60
DEFAULT_GLOBAL = 120
MAX_TRACKED_IPS = 4096

_lock = threading.Lock()
_global_hits: deque[float] = deque()
_ip_hits: dict[str, deque[float]] = {}
_total_calls = 0


def reset() -> None:
    """Clear all counters (used by tests)."""
    global _total_calls
    with _lock:
        _global_hits.clear()
        _ip_hits.clear()
        _total_calls = 0


def _positive_int(name: str, default: int | None) -> int | None:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        value = 0
    if value <= 0:
        # A mistyped limit must not silently disable protection.
        raise HTTPException(status_code=503, detail=f"{name} is misconfigured")
    return value


def _deny(status: int, detail: str, retry_after: float) -> HTTPException:
    seconds = max(1, math.ceil(retry_after))
    return HTTPException(
        status_code=status,
        detail=detail,
        headers={"Retry-After": str(seconds)},
    )


def _prune(hits: deque[float], now: float) -> None:
    cutoff = now - WINDOW_SECONDS
    while hits and hits[0] <= cutoff:
        hits.popleft()


def guard_chat(request: Request) -> None:
    """FastAPI dependency: raise 429 (with Retry-After) when limits are hit."""
    global _total_calls
    if not os.getenv("TWIGGY_PUBLIC_ORIGIN", "").strip():
        return

    per_ip = _positive_int("TWIGGY_CHAT_PER_IP_PER_MINUTE", None) or DEFAULT_PER_IP
    per_global = _positive_int("TWIGGY_CHAT_GLOBAL_PER_MINUTE", None) or DEFAULT_GLOBAL
    max_turns = _positive_int("TWIGGY_CHAT_MAX_TURNS", None)
    client = request.client.host if request.client else "unknown"
    now = time.monotonic()

    with _lock:
        if max_turns is not None and _total_calls >= max_turns:
            # Budget is per boot; no point suggesting a short retry.
            raise _deny(429, "Chat turn budget exhausted", 3600)

        _prune(_global_hits, now)
        if len(_global_hits) >= per_global:
            raise _deny(
                429,
                "Too many chat requests; try again shortly",
                _global_hits[0] + WINDOW_SECONDS - now,
            )

        hits = _ip_hits.get(client)
        if hits is not None:
            _prune(hits, now)
        if hits is None or not hits:
            if len(_ip_hits) >= MAX_TRACKED_IPS:
                for key, values in list(_ip_hits.items()):
                    _prune(values, now)
                    if not values:
                        del _ip_hits[key]
                if len(_ip_hits) >= MAX_TRACKED_IPS:
                    raise _deny(
                        429, "Too many chat clients; try again shortly", WINDOW_SECONDS
                    )
            hits = _ip_hits.setdefault(client, deque())
        if len(hits) >= per_ip:
            raise _deny(
                429,
                "Too many chat requests; try again shortly",
                hits[0] + WINDOW_SECONDS - now,
            )

        hits.append(now)
        _global_hits.append(now)
        _total_calls += 1
