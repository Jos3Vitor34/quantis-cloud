import hashlib
import ipaddress
import math
import time
from collections import deque
from collections.abc import Callable

from fastapi import Request

from app.core.config import get_settings
from app.core.exceptions import AppError, ErrorCode

DEMO_RATE_LIMIT_WINDOW_SECONDS = 3600
REGISTER_RATE_LIMIT_WINDOW_SECONDS = 3600
LOGIN_RATE_LIMIT_WINDOW_SECONDS = 60
REFRESH_RATE_LIMIT_WINDOW_SECONDS = 3600
AUDIT_UPLOAD_RATE_LIMIT_WINDOW_SECONDS = 3600
EXECUTIVE_REPORT_RATE_LIMIT_WINDOW_SECONDS = 3600
AUDIT_EXPORT_RATE_LIMIT_WINDOW_SECONDS = 3600
BATCH_EVALUATION_RATE_LIMIT_WINDOW_SECONDS = 3600
# Bounds memory against rotating (spoofed) client IPs: each key is a 64-char digest plus a deque.
DEFAULT_MAX_KEYS = 10_000
UNKNOWN_CLIENT = "unknown"
# One home or cloud customer gets at least a /64, and may use any address in it.
IPV6_CLIENT_PREFIX = 64


class SlidingWindowRateLimiter:
    """In-memory, per-instance sliding window (no Redis: see research.md section 5).

    State is not shared between Cloud Run instances, so the effective budget can reach
    `limit * max-instances`. `hit` never awaits, so it is atomic on the event loop.

    At most `max_keys` clients are tracked: a new client arriving at the cap evicts the
    oldest-tracked one, which then starts over with a fresh budget. That trades a bypass for
    an attacker who already holds thousands of distinct keys for a hard memory ceiling.
    """

    def __init__(
        self,
        *,
        limit: int,
        window_seconds: int,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = DEFAULT_MAX_KEYS,
    ) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._max_keys = max_keys
        self._hits: dict[str, deque[float]] = {}
        self._last_sweep = clock()

    @property
    def tracked_keys(self) -> int:
        return len(self._hits)

    def hit(self, key: str) -> int | None:
        """Record a request. Returns None if allowed, else whole seconds until a slot frees."""
        now = self._clock()
        self._sweep(now)
        hits = self._hits.get(key)
        if hits is None:
            if len(self._hits) >= self._max_keys:
                del self._hits[next(iter(self._hits))]  # dicts iterate in insertion order
            hits = self._hits[key] = deque()
        self._expire(hits, now)
        if len(hits) >= self._limit:
            # Rejected attempts are not recorded, so hammering cannot extend the lockout.
            # Subtract first: `hits[0] - now` is exact for close floats, while adding the window
            # to a large clock reading first can round up past it (3601 s for a 3600 s window).
            return math.ceil((hits[0] - now) + self._window)
        hits.append(now)
        return None

    def refund(self, key: str) -> None:
        """Give back the newest recorded hit, e.g. for work that turned out to be unneeded."""
        hits = self._hits.get(key)
        if hits:
            hits.pop()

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


def normalize_client_ip(ip: str) -> str:
    """The network a client is counted as: its IPv4 address, or the /64 of its IPv6 address.

    An IPv4-mapped IPv6 address is its IPv4 address: masked to /64, all of them would be one
    client. Text that is not an address is kept, so it still has a bucket.
    """
    cleaned = ip.strip()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1].strip()
    cleaned = cleaned.split("%", 1)[0]  # an IPv6 zone id, as in fe80::1%eth0
    try:
        address = ipaddress.ip_address(cleaned)
    except ValueError:
        return cleaned or UNKNOWN_CLIENT
    if isinstance(address, ipaddress.IPv4Address):
        return str(address)
    if address.ipv4_mapped is not None:
        return str(address.ipv4_mapped)
    return str(ipaddress.IPv6Network((address, IPV6_CLIENT_PREFIX), strict=False))


def hash_client_ip(ip: str, *, secret: str) -> str:
    """Salted SHA-256 digest of the client's network (see `normalize_client_ip`), so raw client
    IPs are never held in memory or logs.
    """
    return hashlib.sha256(f"{normalize_client_ip(ip)}:{secret}".encode()).hexdigest()


def resolve_client_ip(request: Request) -> str:
    # Behind Cloud Run the socket peer is the Google front end. It keeps whatever
    # X-Forwarded-For the client sent and appends the address it observed, so only the entries
    # added by trusted proxies, counted from the right, can be believed. Locally the whole
    # header is client-controlled and is ignored.
    settings = get_settings()
    if settings.ENV != "local":
        # Every header line counts: a client may send its own lines before the appended one.
        forwarded = ",".join(request.headers.getlist("x-forwarded-for"))
        hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
        if len(hops) >= settings.TRUSTED_PROXY_HOPS:
            return hops[-settings.TRUSTED_PROXY_HOPS]
    return request.client.host if request.client else UNKNOWN_CLIENT


def _client_key(request: Request) -> str:
    return hash_client_ip(resolve_client_ip(request), secret=get_settings().JWT_SECRET_KEY)


def _enforce(
    request: Request, limiter: SlidingWindowRateLimiter, *, error_code: ErrorCode, detail: str
) -> None:
    """429 + `Retry-After` once the client's budget on `limiter` is spent."""
    retry_after = limiter.hit(_client_key(request))
    if retry_after is not None:
        raise AppError(
            error_code,
            detail,
            status_code=429,
            headers={"Retry-After": str(retry_after)},
        )


# These are route dependencies (not parameters), so they run before the DB session is opened
# and before the body is validated: rejected and malformed requests cost no connection or hash.


def enforce_demo_rate_limit(request: Request) -> None:
    """Dependency for `POST /auth/demo`."""
    _enforce(
        request,
        request.app.state.demo_rate_limiter,
        error_code=ErrorCode.AUTH_DEMO_RATE_LIMITED,
        detail="Too many demo sessions requested. Try again later.",
    )


def enforce_register_rate_limit(request: Request) -> None:
    """Dependency for `POST /auth/register`."""
    _enforce(
        request,
        request.app.state.register_rate_limiter,
        error_code=ErrorCode.AUTH_RATE_LIMITED,
        detail="Too many registration attempts. Try again later.",
    )


def enforce_login_rate_limit(request: Request) -> None:
    """Dependency for `POST /auth/login`; every attempt counts, successful or not."""
    _enforce(
        request,
        request.app.state.login_rate_limiter,
        error_code=ErrorCode.AUTH_RATE_LIMITED,
        detail="Too many sign-in attempts. Try again later.",
    )


def enforce_refresh_rate_limit(request: Request) -> None:
    """Dependency for `POST /auth/refresh`: each renewal inserts a row that is kept for days.

    `POST /auth/logout` has no limit on purpose. It inserts nothing, and the page signs out
    whatever the server answers, so a refusal would leave a valid token behind unnoticed.
    """
    _enforce(
        request,
        request.app.state.refresh_rate_limiter,
        error_code=ErrorCode.AUTH_RATE_LIMITED,
        detail="Too many session renewals. Try again later.",
    )


def enforce_audit_upload_rate_limit(request: Request) -> None:
    """Dependency for `POST /audits`; rejected uploads count too, like failed sign-ins."""
    _enforce(
        request,
        request.app.state.audit_upload_rate_limiter,
        error_code=ErrorCode.AUDIT_RATE_LIMITED,
        detail="Too many spreadsheet uploads. Try again later.",
    )


def check_executive_report_rate_limit(request: Request) -> None:
    """Called by the executive report service only when it is about to generate a report (a
    cache miss or `force=true`); cached reads never reach it, so they are not limited.

    It runs after the tenant lookup and the completion guard, so 404s and 409s cost nothing.
    """
    _enforce(
        request,
        request.app.state.executive_report_rate_limiter,
        error_code=ErrorCode.AUDIT_REPORT_RATE_LIMITED,
        detail="Too many executive report generations. Try again later.",
    )


def refund_executive_report_rate_limit(request: Request) -> None:
    """Give the generation back when another request cached the report while this one waited."""
    request.app.state.executive_report_rate_limiter.refund(_client_key(request))


def check_audit_export_rate_limit(request: Request) -> None:
    """Called by `GET /audits/{job_id}/export` once the caller is authenticated, so the 401 that
    makes the page renew its session costs nothing. Cached workbooks count too: what the budget
    bounds is the traffic of the signed download URLs.
    """
    _enforce(
        request,
        request.app.state.audit_export_rate_limiter,
        error_code=ErrorCode.AUDIT_EXPORT_RATE_LIMITED,
        detail="Too many Excel exports. Try again later.",
    )


def enforce_batch_evaluation_rate_limit(request: Request) -> None:
    """Dependency for `POST /batches` (feature 004): every submission counts, synchronous or
    queued, valid or not, because each valid one may reach Vertex AI.
    """
    _enforce(
        request,
        request.app.state.batch_evaluation_rate_limiter,
        error_code=ErrorCode.BATCH_EVALUATION_RATE_LIMITED,
        detail="Too many transaction batch submissions. Try again later.",
    )
