import hashlib
import math
import time
from collections import deque
from collections.abc import Callable

from fastapi import Request

from app.core.config import get_settings
from app.core.exceptions import AuthError
from app.schemas.auth import ErrorCode

DEMO_RATE_LIMIT_WINDOW_SECONDS = 3600
UNKNOWN_CLIENT = "unknown"


class SlidingWindowRateLimiter:
    """In-memory, per-instance sliding window (no Redis: see research.md section 5).

    State is not shared between Cloud Run instances, so the effective budget can reach
    `limit * max-instances`. `hit` never awaits, so it is atomic on the event loop.
    """

    def __init__(
        self,
        *,
        limit: int,
        window_seconds: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._last_sweep = clock()

    @property
    def tracked_keys(self) -> int:
        return len(self._hits)

    def hit(self, key: str) -> int | None:
        """Record a request. Returns None if allowed, else whole seconds until a slot frees."""
        now = self._clock()
        self._sweep(now)
        hits = self._hits.setdefault(key, deque())
        self._expire(hits, now)
        if len(hits) >= self._limit:
            # Rejected attempts are not recorded, so hammering cannot extend the lockout.
            return math.ceil(hits[0] + self._window - now)
        hits.append(now)
        return None

    def _expire(self, hits: deque[float], now: float) -> None:
        while hits and hits[0] <= now - self._window:
            hits.popleft()

    def _sweep(self, now: float) -> None:
        """Drop idle keys, at most once per window, so memory follows recent traffic."""
        if now - self._last_sweep < self._window:
            return
        self._last_sweep = now
        for key in list(self._hits):
            self._expire(self._hits[key], now)
            if not self._hits[key]:
                del self._hits[key]


def hash_client_ip(ip: str, *, secret: str) -> str:
    """Salted SHA-256 digest, so raw client IPs are never held in memory or logs."""
    return hashlib.sha256(f"{ip}:{secret}".encode()).hexdigest()


def resolve_client_ip(request: Request) -> str:
    # Behind Cloud Run the socket peer is the Google front end, so the client is the first
    # X-Forwarded-For hop. Locally that header is client-controlled and must be ignored.
    if get_settings().ENV != "local":
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else UNKNOWN_CLIENT


def enforce_demo_rate_limit(request: Request) -> None:
    """Dependency for `POST /auth/demo`: 429 + `Retry-After` once the client's budget is spent."""
    limiter: SlidingWindowRateLimiter = request.app.state.demo_rate_limiter
    key = hash_client_ip(resolve_client_ip(request), secret=get_settings().JWT_SECRET_KEY)
    retry_after = limiter.hit(key)
    if retry_after is not None:
        raise AuthError(
            ErrorCode.AUTH_DEMO_RATE_LIMITED,
            "Too many demo sessions requested. Try again later.",
            status_code=429,
            headers={"Retry-After": str(retry_after)},
        )
