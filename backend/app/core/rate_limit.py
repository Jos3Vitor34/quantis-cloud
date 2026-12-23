import hashlib
import ipaddress
import math
import time
from collections import deque
from collections.abc import Callable
from typing import NoReturn

from fastapi import Request

from app.core.audit_log import emit_security_event
from app.core.config import get_settings
from app.core.exceptions import AppError, ErrorCode

DEMO_RATE_LIMIT_WINDOW_SECONDS = 3600
REGISTER_RATE_LIMIT_WINDOW_SECONDS = 3600
LOGIN_RATE_LIMIT_WINDOW_SECONDS = 60
REFRESH_RATE_LIMIT_WINDOW_SECONDS = 3600
PASSWORD_CHANGE_RATE_LIMIT_WINDOW_SECONDS = 3600
AUDIT_UPLOAD_RATE_LIMIT_WINDOW_SECONDS = 3600
EXECUTIVE_REPORT_RATE_LIMIT_WINDOW_SECONDS = 3600
AUDIT_EXPORT_RATE_LIMIT_WINDOW_SECONDS = 3600
BATCH_EVALUATION_RATE_LIMIT_WINDOW_SECONDS = 3600
# Bounds memory against rotating (spoofed) client IPs: each key is a 64-char digest plus a deque.
DEFAULT_MAX_KEYS = 10_000
UNKNOWN_CLIENT = "unknown"
# The same words for a spent network and a spent account.
LOGIN_RATE_LIMITED_DETAIL = "Too many sign-in attempts. Try again later."
# One home or cloud customer gets at least a /64, and may use any address in it.
IPV6_CLIENT_PREFIX = 64


class SlidingWindowRateLimiter:
    """In-memory, per-instance sliding window (no Redis: see research.md section 5).

    State is not shared between Cloud Run instances, so the effective budget can reach
    `limit * max-instances`. No method awaits, so each is atomic on the event loop.

    `hit` checks and counts a request in one step. Where only some outcomes count, as with failed
    sign-ins, `retry_after` checks first and `record` counts afterwards.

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
        hits = self._track(key, now)
        retry_after = self._wait(hits, now)
        if retry_after is None:
            # Rejected attempts are not recorded, so hammering cannot extend the lockout.
            hits.append(now)
        return retry_after

    def retry_after(self, key: str) -> int | None:
        """What `hit` would answer, without recording anything."""
        hits = self._hits.get(key)
        if hits is None:
            return None
        now = self._clock()
        self._expire(hits, now)
        if not hits:
            del self._hits[key]
            return None
        return self._wait(hits, now)

    def record(self, key: str) -> None:
        """Count one event. Past the limit it is dropped, so a burst that got through the check
        together cannot extend the lockout.
        """
        self.hit(key)

    def reset(self, key: str) -> None:
        """Forget the key, which starts over with a whole budget."""
        self._hits.pop(key, None)

    def refund(self, key: str) -> None:
        """Give back the newest recorded hit, e.g. for work that turned out to be unneeded."""
        hits = self._hits.get(key)
        if hits:
            hits.pop()

    def _track(self, key: str, now: float) -> deque[float]:
        """The key's hits within the window, tracking it from now on."""
        self._sweep(now)
        hits = self._hits.get(key)
        if hits is None:
            if len(self._hits) >= self._max_keys:
                del self._hits[next(iter(self._hits))]  # dicts iterate in insertion order
            hits = self._hits[key] = deque()
        self._expire(hits, now)
        return hits

    def _wait(self, hits: deque[float], now: float) -> int | None:
        """Whole seconds until a slot frees, or None if one is free."""
        if len(hits) < self._limit:
            return None
        # Subtract first: `hits[0] - now` is exact for close floats, while adding the window
        # to a large clock reading first can round up past it (3601 s for a 3600 s window).
        return math.ceil((hits[0] - now) + self._window)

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


def hash_account_key(email: str, *, secret: str) -> str:
    """Salted SHA-256 digest of a normalized e-mail address, so none is held in memory or logs.
    The prefix keeps it apart from the digests of client addresses.
    """
    return hashlib.sha256(f"account:{email.strip().lower()}:{secret}".encode()).hexdigest()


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


def client_key(request: Request) -> str:
    """The digest that stands for the caller's network in the limiters and the security log."""
    return hash_client_ip(resolve_client_ip(request), secret=get_settings().JWT_SECRET_KEY)


def account_key(email: str) -> str:
    """The digest that stands for an account, registered or not, in the same places."""
    return hash_account_key(email, secret=get_settings().JWT_SECRET_KEY)


def _reject(
    request: Request,
    *,
    limiter_name: str,
    retry_after: int,
    error_code: ErrorCode,
    detail: str,
    account_hash: str | None = None,
) -> NoReturn:
    """Log the refusal and answer 429 + `Retry-After`."""
    emit_security_event(
        event="rate_limit.rejected",
        severity="WARNING",
        scope="ip" if account_hash is None else "account",
        limiter=limiter_name,
        error_code=error_code,
        retry_after=retry_after,
        ip_hash=client_key(request),
        account_hash=account_hash,
    )
    raise AppError(error_code, detail, status_code=429, headers={"Retry-After": str(retry_after)})


def _enforce(
    request: Request,
    limiter: SlidingWindowRateLimiter,
    *,
    limiter_name: str,
    error_code: ErrorCode,
    detail: str,
) -> None:
    """Count the request, or refuse it once the client's budget on `limiter` is spent."""
    retry_after = limiter.hit(client_key(request))
    if retry_after is not None:
        _reject(
            request,
            limiter_name=limiter_name,
            retry_after=retry_after,
            error_code=error_code,
            detail=detail,
        )


# These are route dependencies (not parameters), so they run before the DB session is opened
# and before the body is validated: rejected and malformed requests cost no connection or hash.


def enforce_demo_rate_limit(request: Request) -> None:
    """Dependency for `POST /auth/demo`."""
    _enforce(
        request,
        request.app.state.demo_rate_limiter,
        limiter_name="demo",
        error_code=ErrorCode.AUTH_DEMO_RATE_LIMITED,
        detail="Too many demo sessions requested. Try again later.",
    )


def enforce_register_rate_limit(request: Request) -> None:
    """Dependency for `POST /auth/register`."""
    _enforce(
        request,
        request.app.state.register_rate_limiter,
        limiter_name="register",
        error_code=ErrorCode.AUTH_RATE_LIMITED,
        detail="Too many registration attempts. Try again later.",
    )


def enforce_login_rate_limit(request: Request) -> None:
    """Dependency for `POST /auth/login`; every attempt counts, successful or not."""
    _enforce(
        request,
        request.app.state.login_rate_limiter,
        limiter_name="login",
        error_code=ErrorCode.AUTH_RATE_LIMITED,
        detail=LOGIN_RATE_LIMITED_DETAIL,
    )


def check_login_account_rate_limit(request: Request, email: str) -> None:
    """Refuse a sign-in once the account has spent its failures, whichever networks they came
    from (domain.md section 2.11). `POST /auth/login` calls it before any query or password work.

    Every address is counted, registered or not, so the refusal does not say which it is.
    """
    limiter: SlidingWindowRateLimiter = request.app.state.login_account_rate_limiter
    key = account_key(email)
    retry_after = limiter.retry_after(key)
    if retry_after is not None:
        _reject(
            request,
            limiter_name="login_account",
            retry_after=retry_after,
            error_code=ErrorCode.AUTH_RATE_LIMITED,
            detail=LOGIN_RATE_LIMITED_DETAIL,
            account_hash=key,
        )


def record_failed_login_attempt(request: Request, email: str) -> None:
    request.app.state.login_account_rate_limiter.record(account_key(email))


def reset_failed_login_attempts(request: Request, email: str) -> None:
    """After a successful sign-in, so a few typos never add up over the day."""
    request.app.state.login_account_rate_limiter.reset(account_key(email))


def enforce_refresh_rate_limit(request: Request) -> None:
    """Dependency for `POST /auth/refresh`: each renewal inserts a row that is kept for days.

    `POST /auth/logout` has no limit on purpose. It inserts nothing, and the page signs out
    whatever the server answers, so a refusal would leave a valid token behind unnoticed.
    """
    _enforce(
        request,
        request.app.state.refresh_rate_limiter,
        limiter_name="refresh",
        error_code=ErrorCode.AUTH_RATE_LIMITED,
        detail="Too many session renewals. Try again later.",
    )


def enforce_password_change_rate_limit(request: Request) -> None:
    """Dependency for `POST /auth/change-password`, where it bounds guesses at the current
    password. The route authenticates the caller first: an expired token, which the page renews
    before it repeats the request, and strangers on the same network cost nothing.
    """
    _enforce(
        request,
        request.app.state.password_change_rate_limiter,
        limiter_name="password_change",
        error_code=ErrorCode.AUTH_RATE_LIMITED,
        detail="Too many password change attempts. Try again later.",
    )


def enforce_audit_upload_rate_limit(request: Request) -> None:
    """Dependency for `POST /audits`; rejected uploads count too, like failed sign-ins."""
    _enforce(
        request,
        request.app.state.audit_upload_rate_limiter,
        limiter_name="audit_upload",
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
        limiter_name="executive_report",
        error_code=ErrorCode.AUDIT_REPORT_RATE_LIMITED,
        detail="Too many executive report generations. Try again later.",
    )


def refund_executive_report_rate_limit(request: Request) -> None:
    """Give the generation back when another request cached the report while this one waited."""
    request.app.state.executive_report_rate_limiter.refund(client_key(request))


def check_audit_export_rate_limit(request: Request) -> None:
    """Called by `GET /audits/{job_id}/export` once the caller is authenticated, so the 401 that
    makes the page renew its session costs nothing. Cached workbooks count too: what the budget
    bounds is the traffic of the signed download URLs.
    """
    _enforce(
        request,
        request.app.state.audit_export_rate_limiter,
        limiter_name="audit_export",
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
        limiter_name="batch_evaluation",
        error_code=ErrorCode.BATCH_EVALUATION_RATE_LIMITED,
        detail="Too many transaction batch submissions. Try again later.",
    )
