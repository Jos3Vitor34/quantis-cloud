"""Unit tests for demo provisioning (`auth_service`) and the demo rate limiter (`rate_limit`).

Everything here is DB-free: persistence of `create_demo_session` is covered by the endpoint
integration tests.
"""

import asyncio
import hashlib
import re
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from starlette.requests import Request

from app.core.config import get_settings
from app.core.exceptions import AuthError
from app.core.rate_limit import SlidingWindowRateLimiter, hash_client_ip, resolve_client_ip
from app.core.security import hash_refresh_token, verify_password
from app.models import User
from app.schemas.auth import ErrorCode
from app.services import auth_service
from app.services.auth_service import (
    demo_access_lifetime,
    generate_locked_password_hash,
    new_demo_refresh_token,
    new_demo_user,
)

NOW = datetime(2026, 10, 29, 12, 0, tzinfo=UTC)
DEMO_EMAIL = re.compile(r"^demo-([0-9a-f-]{36})@demo\.quantis\.local$")
LOCKED_HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA"


def make_demo_user(created_at: datetime = NOW) -> User:
    return new_demo_user(hashed_password=LOCKED_HASH, now=created_at)


# --- demo user provisioning -------------------------------------------------------------------


def test_demo_user_is_flagged_and_stamped_with_the_creation_time() -> None:
    user = make_demo_user()

    assert user.is_demo is True
    assert user.created_at == NOW
    assert user.hashed_password == LOCKED_HASH


def test_demo_user_email_embeds_the_user_id_in_the_reserved_demo_domain() -> None:
    user = make_demo_user()

    match = DEMO_EMAIL.fullmatch(user.email)
    assert match is not None
    assert uuid.UUID(match.group(1)) == user.id


def test_each_demo_user_is_isolated() -> None:
    first, second = make_demo_user(), make_demo_user()

    assert first.id != second.id
    assert first.email != second.email


def test_locked_password_hash_is_argon2id_and_unique_per_call() -> None:
    first, second = generate_locked_password_hash(), generate_locked_password_hash()

    assert first.startswith("$argon2id$")
    assert first != second


def test_locked_password_hash_matches_no_guessable_password() -> None:
    locked = generate_locked_password_hash()

    assert not any(verify_password(guess, locked) for guess in ("", "password", "demo"))


@pytest.mark.parametrize("requests", [1, 8])
async def test_concurrent_locked_hashing_is_bounded_to_two_at_a_time(
    requests: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each Argon2id hash takes 64 MiB; unbounded parallelism could exhaust a 512 MiB instance.
    lock = threading.Lock()
    running = 0
    peak = 0

    def slow_hash() -> str:
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return LOCKED_HASH

    monkeypatch.setattr(auth_service, "generate_locked_password_hash", slow_hash)

    hashes = await asyncio.gather(
        *(auth_service.create_locked_password_hash() for _ in range(requests))
    )

    assert hashes == [LOCKED_HASH] * requests
    assert peak == min(requests, 2)


# --- demo refresh token -----------------------------------------------------------------------


def test_demo_refresh_token_is_stored_only_as_a_sha256_digest() -> None:
    user = make_demo_user()

    raw, row = new_demo_refresh_token(user, now=NOW)

    assert len(raw) == 64  # secrets.token_urlsafe(48)
    assert row.token_hash == hashlib.sha256(raw.encode()).hexdigest()
    assert row.token_hash == hash_refresh_token(raw)
    assert row.user_id == user.id
    assert row.revoked_at is None


def test_demo_refresh_token_expires_one_hour_after_the_user_was_created() -> None:
    user = make_demo_user(created_at=NOW)

    _, row = new_demo_refresh_token(user, now=NOW)

    assert row.expires_at == NOW + timedelta(hours=1)


def test_demo_refresh_token_expiry_is_capped_at_the_user_creation_time_not_issue_time() -> None:
    user = make_demo_user(created_at=NOW)

    _, row = new_demo_refresh_token(user, now=NOW + timedelta(minutes=20))

    assert row.expires_at == NOW + timedelta(hours=1)


def test_no_refresh_token_is_issued_once_the_demo_session_has_expired() -> None:
    user = make_demo_user(created_at=NOW)

    with pytest.raises(AuthError) as exc_info:
        new_demo_refresh_token(user, now=NOW + timedelta(hours=1))

    assert exc_info.value.error_code == ErrorCode.AUTH_DEMO_SESSION_EXPIRED
    assert exc_info.value.status_code == 401


# --- demo access token lifetime ---------------------------------------------------------------


def test_fresh_demo_session_gets_the_full_access_token_lifetime() -> None:
    assert demo_access_lifetime(make_demo_user(), now=NOW) == timedelta(minutes=15)


def test_access_lifetime_is_clamped_to_the_remaining_demo_session() -> None:
    user = make_demo_user(created_at=NOW)

    assert demo_access_lifetime(user, now=NOW + timedelta(minutes=50)) == timedelta(minutes=10)


def test_no_access_token_is_issued_once_the_demo_session_has_expired() -> None:
    user = make_demo_user(created_at=NOW)

    with pytest.raises(AuthError) as exc_info:
        demo_access_lifetime(user, now=NOW + timedelta(hours=1))

    assert exc_info.value.error_code == ErrorCode.AUTH_DEMO_SESSION_EXPIRED


# --- sliding-window rate limiter --------------------------------------------------------------


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def make_limiter(clock: FakeClock, limit: int = 10) -> SlidingWindowRateLimiter:
    return SlidingWindowRateLimiter(limit=limit, window_seconds=3600, clock=clock)


def test_requests_up_to_the_limit_are_allowed() -> None:
    limiter = make_limiter(FakeClock())

    assert [limiter.hit("ip") for _ in range(10)] == [None] * 10


def test_the_request_over_the_limit_is_rejected_with_a_retry_after() -> None:
    limiter = make_limiter(FakeClock())
    for _ in range(10):
        limiter.hit("ip")

    assert limiter.hit("ip") == 3600


def test_the_window_slides_instead_of_resetting_in_fixed_blocks() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock)
    for _ in range(5):
        limiter.hit("ip")  # t=0
    clock.now = 1800
    for _ in range(5):
        limiter.hit("ip")  # t=1800

    clock.now = 3000
    assert limiter.hit("ip") == 600  # the t=0 hits leave the window at t=3600

    clock.now = 3601
    assert [limiter.hit("ip") for _ in range(5)] == [None] * 5
    assert limiter.hit("ip") is not None  # t=1800 hits still count


def test_retry_after_is_rounded_up_to_whole_seconds() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, limit=1)
    limiter.hit("ip")

    clock.now = 0.4

    assert limiter.hit("ip") == 3600  # 3599.6s remaining


def test_rejected_attempts_do_not_extend_the_lockout() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, limit=1)
    limiter.hit("ip")  # t=0
    clock.now = 100
    assert limiter.hit("ip") is not None
    clock.now = 200
    assert limiter.hit("ip") is not None

    clock.now = 3600

    assert limiter.hit("ip") is None


def test_each_key_has_its_own_budget() -> None:
    limiter = make_limiter(FakeClock(), limit=1)
    limiter.hit("a")

    assert limiter.hit("a") is not None
    assert limiter.hit("b") is None


def test_idle_keys_are_forgotten() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, limit=1)
    limiter.hit("stale")

    clock.now = 3601
    limiter.hit("fresh")

    assert limiter.tracked_keys == 1


# --- client identity --------------------------------------------------------------------------


def make_request(client: tuple[str, int] | None, forwarded_for: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", forwarded_for.encode())] if forwarded_for else []
    return Request({"type": "http", "headers": headers, "client": client})


def test_client_ip_hash_is_a_salted_sha256_hex_digest() -> None:
    digest = hash_client_ip("203.0.113.7", secret="pepper")

    assert digest == hashlib.sha256(b"203.0.113.7:pepper").hexdigest()
    assert "203.0.113.7" not in digest
    assert digest != hash_client_ip("203.0.113.7", secret="other")


def test_locally_the_socket_address_is_used_and_forwarded_headers_are_ignored() -> None:
    request = make_request(("127.0.0.1", 5000), forwarded_for="198.51.100.9")

    assert resolve_client_ip(request) == "127.0.0.1"


def test_on_cloud_run_the_first_forwarded_hop_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENV", "staging")
    get_settings.cache_clear()
    request = make_request(("10.0.0.1", 5000), forwarded_for=" 198.51.100.9 , 10.0.0.1")

    assert resolve_client_ip(request) == "198.51.100.9"


def test_on_cloud_run_without_a_forwarded_header_the_socket_address_is_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENV", "production")
    get_settings.cache_clear()

    assert resolve_client_ip(make_request(("10.0.0.1", 5000))) == "10.0.0.1"


def test_a_request_without_a_client_address_maps_to_a_shared_bucket() -> None:
    assert resolve_client_ip(make_request(None)) == "unknown"
