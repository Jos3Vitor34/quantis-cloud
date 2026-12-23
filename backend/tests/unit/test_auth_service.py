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
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import jwt
import pytest
from pydantic import ValidationError
from starlette.requests import Request

from app.core import rate_limit
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.rate_limit import SlidingWindowRateLimiter, hash_client_ip, resolve_client_ip
from app.core.security import (
    JWT_ALGORITHM,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.main import create_app, summarize_validation_errors
from app.models import User
from app.schemas import auth as auth_schemas
from app.schemas.auth import ErrorCode
from app.services import auth_service
from app.services.auth_service import (
    demo_access_lifetime,
    generate_locked_password_hash,
    new_demo_refresh_token,
    new_demo_user,
)
from tests.utils import SecurityLog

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

    with pytest.raises(AppError) as exc_info:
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

    with pytest.raises(AppError) as exc_info:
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


# --- feature 007: peeking, recording failures only, and starting over -------------------------


def test_peeking_records_nothing() -> None:
    limiter = make_limiter(FakeClock(), limit=1)

    assert [limiter.retry_after("account") for _ in range(5)] == [None] * 5
    assert limiter.tracked_keys == 0
    assert limiter.hit("account") is None  # the whole budget is still there


def test_recorded_failures_spend_the_budget_and_the_peek_says_how_long_to_wait() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, limit=2)
    limiter.record("account")
    clock.now = 100
    assert limiter.retry_after("account") is None

    limiter.record("account")

    assert limiter.retry_after("account") == 3500  # the t=0 failure leaves at t=3600
    assert limiter.retry_after("other") is None


def test_failures_recorded_past_the_limit_do_not_extend_the_lockout() -> None:
    # Attempts already past the peek can all fail together.
    clock = FakeClock()
    limiter = make_limiter(clock, limit=1)
    limiter.record("account")
    clock.now = 1800
    limiter.record("account")

    assert limiter.retry_after("account") == 1800
    clock.now = 3600
    assert limiter.retry_after("account") is None


def test_an_old_failure_leaves_the_window_before_a_new_one_is_recorded() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, limit=1)
    limiter.record("account")

    clock.now = 3600
    limiter.record("account")

    assert limiter.retry_after("account") == 3600


def test_peeking_forgets_a_key_whose_window_is_over() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, limit=1)
    limiter.record("account")

    clock.now = 3600

    assert limiter.retry_after("account") is None
    assert limiter.tracked_keys == 0


def test_resetting_a_key_gives_it_a_whole_budget_and_leaves_the_others() -> None:
    limiter = make_limiter(FakeClock(), limit=1)
    limiter.record("account")
    limiter.record("other")

    limiter.reset("account")
    limiter.reset("never-seen")

    assert limiter.retry_after("account") is None
    assert limiter.retry_after("other") is not None


def test_recording_evicts_the_oldest_key_at_the_cap() -> None:
    limiter = make_capped_limiter(max_keys=2)
    for key in ("a", "b", "b", "c"):
        limiter.record(key)

    assert limiter.tracked_keys == 2
    assert limiter.retry_after("a") is None
    assert limiter.retry_after("b") is not None
    assert limiter.retry_after("c") is not None


def test_recording_drops_the_keys_that_went_idle() -> None:
    clock = FakeClock()
    limiter = make_limiter(clock, limit=1)
    limiter.record("stale")

    clock.now = 3601
    limiter.record("fresh")

    assert limiter.tracked_keys == 1


def test_the_account_key_is_a_salted_digest_of_the_normalized_email() -> None:
    key = rate_limit.hash_account_key("  Analyst@Quantis.IO ", secret="pepper")

    assert key == hashlib.sha256(b"account:analyst@quantis.io:pepper").hexdigest()
    assert key == rate_limit.hash_account_key("analyst@quantis.io", secret="pepper")
    assert key != rate_limit.hash_account_key("analyst@quantis.io", secret="other")


def test_an_account_key_is_never_an_address_key() -> None:
    assert rate_limit.hash_account_key("unknown", secret="pepper") != hash_client_ip(
        "unknown", secret="pepper"
    )


def login_request(app: SimpleNamespace, host: str) -> Request:
    return Request({"type": "http", "headers": [], "client": (host, 5000), "app": app})


def test_an_account_out_of_failures_is_refused_from_every_address() -> None:
    limiter = make_limiter(FakeClock(), limit=2)
    app = SimpleNamespace(state=SimpleNamespace(login_account_rate_limiter=limiter))
    for host in ("198.51.100.1", "198.51.100.2"):
        rate_limit.check_login_account_rate_limit(login_request(app, host), "a@quantis.io")
        rate_limit.record_failed_login_attempt(login_request(app, host), "a@quantis.io")

    with pytest.raises(AppError) as raised:
        rate_limit.check_login_account_rate_limit(
            login_request(app, "198.51.100.3"), "a@quantis.io"
        )

    assert raised.value.status_code == 429
    assert raised.value.error_code == ErrorCode.AUTH_RATE_LIMITED
    assert raised.value.detail == "Too many sign-in attempts. Try again later."
    assert raised.value.headers == {"Retry-After": "3600"}
    rate_limit.check_login_account_rate_limit(login_request(app, "198.51.100.3"), "b@quantis.io")
    rate_limit.reset_failed_login_attempts(login_request(app, "198.51.100.3"), "a@quantis.io")
    rate_limit.check_login_account_rate_limit(login_request(app, "198.51.100.3"), "a@quantis.io")


def test_the_app_sizes_the_account_limiter_by_its_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW", "1")
    monkeypatch.setenv("LOGIN_ACCOUNT_RATE_LIMIT_WINDOW_SECONDS", "120")
    get_settings.cache_clear()

    limiter = create_app().state.login_account_rate_limiter
    limiter.record("account")

    assert limiter.retry_after("account") == 120


# --- client identity --------------------------------------------------------------------------


def make_request(client: tuple[str, int] | None, forwarded_for: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", forwarded_for.encode())] if forwarded_for else []
    return Request({"type": "http", "headers": headers, "client": client})


def test_client_ip_hash_is_a_salted_sha256_hex_digest() -> None:
    digest = hash_client_ip("203.0.113.7", secret="pepper")

    assert digest == hashlib.sha256(b"203.0.113.7:pepper").hexdigest()
    assert "203.0.113.7" not in digest
    assert digest != hash_client_ip("203.0.113.7", secret="other")


# The feature 007 names are reached as module attributes, so each test fails on its own until
# they exist.


@pytest.mark.parametrize(
    "address",
    [
        pytest.param("2001:db8:abcd:12::1", id="compressed"),
        pytest.param("2001:0db8:abcd:0012:ffff:ffff:ffff:ffff", id="expanded"),
        pytest.param("2001:DB8:ABCD:12::dead:beef", id="uppercase"),
        pytest.param("[2001:db8:abcd:12::7]", id="bracketed"),
        pytest.param("2001:db8:abcd:12::9%eth0", id="zone-id"),
        pytest.param(" [2001:db8:abcd:12::a%1] ", id="padded-bracketed-zone-id"),
    ],
)
def test_ipv6_addresses_of_one_64_network_share_a_bucket(address: str) -> None:
    assert rate_limit.normalize_client_ip(address) == "2001:db8:abcd:12::/64"
    assert hash_client_ip(address, secret="pepper") == hash_client_ip(
        "2001:db8:abcd:12::1", secret="pepper"
    )


def test_ipv6_addresses_of_different_64_networks_keep_their_own_buckets() -> None:
    assert rate_limit.normalize_client_ip("2001:db8:abcd:13::1") == "2001:db8:abcd:13::/64"
    assert hash_client_ip("2001:db8:abcd:12::1", secret="pepper") != hash_client_ip(
        "2001:db8:abcd:13::1", secret="pepper"
    )


@pytest.mark.parametrize("mapped", ["::ffff:198.51.100.1", "::ffff:c633:6401"])
def test_an_ipv4_mapped_ipv6_address_is_its_ipv4_address(mapped: str) -> None:
    # Masked to /64 instead, every mapped IPv4 client would share one bucket.
    assert rate_limit.normalize_client_ip(mapped) == "198.51.100.1"
    assert hash_client_ip(mapped, secret="pepper") == hash_client_ip(
        "198.51.100.1", secret="pepper"
    )
    assert hash_client_ip(mapped, secret="pepper") != hash_client_ip(
        "::ffff:198.51.100.2", secret="pepper"
    )


@pytest.mark.parametrize(
    ("raw", "bucket"),
    [
        pytest.param("203.0.113.7", "203.0.113.7", id="ipv4"),
        pytest.param(" 203.0.113.7 ", "203.0.113.7", id="padded-ipv4"),
        pytest.param("unknown", "unknown", id="unknown"),
        pytest.param(" testclient ", "testclient", id="not-an-address"),
        pytest.param("", "unknown", id="empty"),
        pytest.param("   ", "unknown", id="blank"),
        pytest.param("[]", "unknown", id="empty-brackets"),
        pytest.param("%eth0", "unknown", id="zone-id-alone"),
    ],
)
def test_ipv4_addresses_and_fallbacks_are_kept(raw: str, bucket: str) -> None:
    assert rate_limit.normalize_client_ip(raw) == bucket


@pytest.mark.parametrize(
    ("limiter", "guard"),
    [
        ("demo_rate_limiter", rate_limit.enforce_demo_rate_limit),
        ("register_rate_limiter", rate_limit.enforce_register_rate_limit),
        ("login_rate_limiter", rate_limit.enforce_login_rate_limit),
        ("refresh_rate_limiter", rate_limit.enforce_refresh_rate_limit),
        ("audit_upload_rate_limiter", rate_limit.enforce_audit_upload_rate_limit),
        ("executive_report_rate_limiter", rate_limit.check_executive_report_rate_limit),
        ("audit_export_rate_limiter", rate_limit.check_audit_export_rate_limit),
        ("batch_evaluation_rate_limiter", rate_limit.enforce_batch_evaluation_rate_limit),
    ],
)
def test_every_limiter_counts_a_rotating_ipv6_client_once(
    limiter: str, guard: Callable[[Request], None]
) -> None:
    state = SimpleNamespace(**{limiter: make_limiter(FakeClock(), limit=2)})

    def call_from(host: str) -> None:
        scope = {"type": "http", "headers": [], "client": (host, 5000)}
        guard(Request({**scope, "app": SimpleNamespace(state=state)}))

    with SecurityLog.capture() as log:
        call_from("2001:db8:abcd:12::1")
        call_from("2001:db8:abcd:12::2")
        assert log.events == []
        with pytest.raises(AppError) as raised:
            call_from("2001:db8:abcd:12:ffff::3")
        assert raised.value.status_code == 429
        call_from("2001:db8:abcd:13::1")  # another network has its own budget

    network = hash_client_ip("2001:db8:abcd:12::", secret=get_settings().JWT_SECRET_KEY)
    assert log.events == [
        {
            "severity": "WARNING",
            "logger": "app.security",
            "event": "rate_limit.rejected",
            "scope": "ip",
            "limiter": limiter.removesuffix("_rate_limiter"),
            "error_code": raised.value.error_code.value,
            "retry_after": 3600,
            "ip_hash": network[:16],
        }
    ]


def test_locally_the_socket_address_is_used_and_forwarded_headers_are_ignored() -> None:
    request = make_request(("127.0.0.1", 5000), forwarded_for="198.51.100.9")

    assert resolve_client_ip(request) == "127.0.0.1"


def test_on_cloud_run_the_hop_appended_by_the_front_end_is_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Cloud Run keeps whatever the client sent and appends the address it observed.
    monkeypatch.setenv("ENV", "staging")
    get_settings.cache_clear()
    request = make_request(("10.0.0.1", 5000), forwarded_for=" 203.0.113.66 , 198.51.100.9 ")

    assert resolve_client_ip(request) == "198.51.100.9"


def test_blank_forwarded_entries_are_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENV", "production")
    get_settings.cache_clear()
    request = make_request(("10.0.0.1", 5000), forwarded_for="198.51.100.9, , ")

    assert resolve_client_ip(request) == "198.51.100.9"


def test_trusted_proxy_hops_counts_from_the_right(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "2")
    get_settings.cache_clear()
    request = make_request(("10.0.0.1", 5000), forwarded_for="203.0.113.66, 198.51.100.9, 10.0.0.1")

    assert resolve_client_ip(request) == "198.51.100.9"


def test_fewer_forwarded_entries_than_trusted_hops_falls_back_to_the_socket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "2")
    get_settings.cache_clear()
    request = make_request(("10.0.0.1", 5000), forwarded_for="198.51.100.9")

    assert resolve_client_ip(request) == "10.0.0.1"


def test_on_cloud_run_without_a_forwarded_header_the_socket_address_is_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENV", "production")
    get_settings.cache_clear()

    assert resolve_client_ip(make_request(("10.0.0.1", 5000))) == "10.0.0.1"


def test_repeated_forwarded_headers_are_read_as_one_list(monkeypatch: pytest.MonkeyPatch) -> None:
    # A client may send its own X-Forwarded-For lines; the front end's entry is still last.
    monkeypatch.setenv("ENV", "production")
    get_settings.cache_clear()
    headers = [(b"x-forwarded-for", b"10.9.9.9"), (b"x-forwarded-for", b"198.51.100.9")]
    request = Request({"type": "http", "headers": headers, "client": ("10.0.0.1", 5000)})

    assert resolve_client_ip(request) == "198.51.100.9"


def test_a_request_without_a_client_address_maps_to_a_shared_bucket() -> None:
    assert resolve_client_ip(make_request(None)) == "unknown"


# --- US2: e-mail and password validation (T034 schemas) ---------------------------------------
# The new names are reached as module attributes so each test fails on its own until it exists.

REQUEST_MODELS = ["UserRegisterRequest", "UserLoginRequest"]
VALID_PASSWORD = "Passw0rd1"


def build_request(model_name: str, **fields: object) -> object:
    model = getattr(auth_schemas, model_name)
    return model(**{"email": "analyst@quantis.io", "password": VALID_PASSWORD, **fields})


@pytest.mark.parametrize("model_name", REQUEST_MODELS)
def test_email_is_trimmed_and_lowercased_before_it_is_validated(model_name: str) -> None:
    request = build_request(model_name, email="  Analyst@Quantis.IO\t")

    assert request.email == "analyst@quantis.io"  # type: ignore[attr-defined]


@pytest.mark.parametrize("model_name", REQUEST_MODELS)
@pytest.mark.parametrize(
    "email", ["", "   ", "not-an-email", "two@@quantis.io", "x" * 250 + "@q.io"]
)
def test_malformed_or_oversized_emails_are_rejected(model_name: str, email: str) -> None:
    with pytest.raises(ValidationError):
        build_request(model_name, email=email)


@pytest.mark.parametrize("model_name", REQUEST_MODELS)
def test_unknown_fields_are_rejected_so_nobody_can_self_register_as_demo(model_name: str) -> None:
    with pytest.raises(ValidationError):
        build_request(model_name, is_demo=True)


@pytest.mark.parametrize(
    "password",
    [
        pytest.param("Passw0rd", id="8-chars"),
        pytest.param("a" * 127 + "1", id="128-chars"),
        pytest.param("with space 1a", id="spaces"),
    ],
)
def test_register_accepts_passwords_with_a_letter_and_a_digit_in_range(password: str) -> None:
    request = build_request("UserRegisterRequest", password=password)

    assert request.password == password  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "password",
    [
        pytest.param("Passw0r", id="7-chars"),
        pytest.param("a" * 128 + "1", id="129-chars"),
        pytest.param("12345678", id="no-letter"),
        pytest.param("abcdefgh", id="no-digit"),
        pytest.param("", id="empty"),
    ],
)
def test_register_rejects_weak_or_out_of_range_passwords(password: str) -> None:
    with pytest.raises(ValidationError):
        build_request("UserRegisterRequest", password=password)


def test_register_keeps_the_password_exactly_as_typed() -> None:
    request = build_request("UserRegisterRequest", password="  Passw0rd1  ")

    assert request.password == "  Passw0rd1  "  # type: ignore[attr-defined]


@pytest.mark.parametrize("password", ["x", "a" * 128])
def test_login_accepts_any_password_of_one_to_128_characters(password: str) -> None:
    # Complexity is enforced at registration only; login must not reveal the rules.
    request = build_request("UserLoginRequest", password=password)

    assert request.password == password  # type: ignore[attr-defined]


@pytest.mark.parametrize("password", ["", "a" * 129])
def test_login_rejects_empty_or_oversized_passwords(password: str) -> None:
    with pytest.raises(ValidationError):
        build_request("UserLoginRequest", password=password)


# --- US2: standard-user refresh token (T035) --------------------------------------------------


def test_standard_user_refresh_token_lasts_seven_days_and_is_stored_as_a_digest() -> None:
    user = make_user(LOCKED_HASH)

    raw, row = auth_service.new_refresh_token(user, now=NOW)

    assert row.expires_at == NOW + timedelta(days=7)
    assert row.token_hash == hash_refresh_token(raw)
    assert row.user_id == user.id
    assert row.revoked_at is None


def test_the_general_refresh_token_still_caps_demo_users_at_one_hour() -> None:
    demo = make_demo_user(created_at=NOW)

    _, row = auth_service.new_refresh_token(demo, now=NOW + timedelta(minutes=10))

    assert row.expires_at == NOW + timedelta(hours=1)


# --- feature 008: token families and the end of a session (T006) -------------------------------

SESSION_END = NOW + timedelta(days=30)
FAMILY = uuid.UUID(int=8)


def access_claims(access_token: str) -> dict[str, Any]:
    """Claims of a token minted at the fixed `NOW`, which the real clock has passed."""
    return jwt.decode(
        access_token,
        get_settings().JWT_SECRET_KEY,
        algorithms=[JWT_ALGORITHM],
        options={"verify_exp": False, "verify_iat": False},
    )


def test_a_sign_in_starts_a_family_that_ends_after_thirty_days() -> None:
    user = make_user(LOCKED_HASH)

    _, laptop = auth_service.new_refresh_token(user, now=NOW)
    _, phone = auth_service.new_refresh_token(user, now=NOW)

    assert laptop.session_expires_at == phone.session_expires_at == SESSION_END
    assert isinstance(laptop.family_id, uuid.UUID)
    assert laptop.family_id != phone.family_id


def test_a_rotation_keeps_the_family_and_the_end_of_the_session() -> None:
    later = NOW + timedelta(days=5)

    _, row = auth_service.new_refresh_token(
        make_user(LOCKED_HASH), now=later, family_id=FAMILY, session_expires_at=SESSION_END
    )

    assert (row.family_id, row.session_expires_at) == (FAMILY, SESSION_END)
    assert row.expires_at == later + timedelta(days=7)


def test_near_the_end_of_the_session_both_tokens_end_with_it() -> None:
    response, row = auth_service.issue_token_pair(
        make_user(LOCKED_HASH),
        now=SESSION_END - timedelta(minutes=10),
        family_id=FAMILY,
        session_expires_at=SESSION_END,
    )

    claims = access_claims(response.access_token)
    assert row.expires_at == SESSION_END
    assert response.expires_in == claims["exp"] - claims["iat"] == 600


def test_far_from_the_end_of_the_session_the_access_token_lasts_fifteen_minutes() -> None:
    response, row = auth_service.issue_token_pair(
        make_user(LOCKED_HASH),
        now=SESSION_END - timedelta(minutes=16),
        family_id=FAMILY,
        session_expires_at=SESSION_END,
    )

    assert response.expires_in == 900
    assert row.expires_at == SESSION_END


@pytest.mark.parametrize("late_by", [timedelta(0), timedelta(days=1)])
def test_no_token_is_issued_once_the_session_is_over(late_by: timedelta) -> None:
    user = make_user(LOCKED_HASH)

    for issue in (auth_service.new_refresh_token, auth_service.issue_token_pair):
        with pytest.raises(AppError) as exc_info:
            issue(user, now=SESSION_END + late_by, session_expires_at=SESSION_END)  # type: ignore[operator]

        assert exc_info.value.error_code == ErrorCode.AUTH_TOKEN_EXPIRED
        assert exc_info.value.status_code == 401
        assert exc_info.value.log_user_id == user.id


def test_a_demo_session_has_a_family_and_ends_with_its_hour() -> None:
    demo = make_demo_user(created_at=NOW)

    _, first = new_demo_refresh_token(demo, now=NOW)
    _, rotated = auth_service.new_refresh_token(
        demo, now=NOW + timedelta(minutes=10), family_id=first.family_id
    )

    assert isinstance(first.family_id, uuid.UUID)
    assert rotated.family_id == first.family_id
    for row in (first, rotated):
        assert row.session_expires_at == row.expires_at == NOW + timedelta(hours=1)


def test_the_access_token_is_signed_for_the_current_version_of_the_user() -> None:
    user = make_user(LOCKED_HASH)
    user.token_version = 4

    response, _ = auth_service.issue_token_pair(user, now=NOW)

    assert access_claims(response.access_token)["ver"] == 4


# --- US2: credential verification (T035) ------------------------------------------------------


class VerifySpy:
    """Stands in for `verify_password`, recording which hash each call was checked against."""

    def __init__(self, *, result: bool = False) -> None:
        self.result = result
        self.hashes: list[str] = []

    def __call__(self, password: str, hashed_password: str) -> bool:
        self.hashes.append(hashed_password)
        return self.result


@pytest.fixture(scope="module")
def standard_hash() -> str:
    return hash_password(VALID_PASSWORD)


def make_user(hashed_password: str, *, is_demo: bool = False) -> User:
    return User(
        id=uuid.uuid4(),
        email="analyst@quantis.io",
        hashed_password=hashed_password,
        is_demo=is_demo,
        token_version=0,
        created_at=NOW,
        updated_at=NOW,
    )


async def test_the_right_password_returns_the_user(standard_hash: str) -> None:
    user = make_user(standard_hash)

    assert await auth_service.verify_credentials(user, VALID_PASSWORD) is user


async def test_a_wrong_password_is_invalid_credentials(standard_hash: str) -> None:
    with pytest.raises(AppError) as exc_info:
        await auth_service.verify_credentials(make_user(standard_hash), "Wr0ngPassword")

    assert exc_info.value.error_code == ErrorCode.AUTH_INVALID_CREDENTIALS
    assert exc_info.value.status_code == 401


async def test_unknown_wrong_password_and_demo_accounts_are_indistinguishable(
    standard_hash: str,
) -> None:
    # A demo account is refused even when the right password is supplied.
    cases = [
        (None, VALID_PASSWORD),
        (make_user(standard_hash), "Wr0ngPassword"),
        (make_user(standard_hash, is_demo=True), VALID_PASSWORD),
    ]

    errors = []
    for user, password in cases:
        with pytest.raises(AppError) as exc_info:
            await auth_service.verify_credentials(user, password)
        errors.append(exc_info.value)

    assert {(e.error_code, e.detail, e.status_code) for e in errors} == {
        (ErrorCode.AUTH_INVALID_CREDENTIALS, "Invalid email or password.", 401)
    }


async def test_every_login_attempt_costs_one_password_verification(
    standard_hash: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Without this, an unknown e-mail or a demo account would answer measurably faster.
    spy = VerifySpy(result=False)
    monkeypatch.setattr(auth_service, "verify_password", spy)
    standard = make_user(standard_hash)
    demo = make_user(standard_hash, is_demo=True)

    for user in (None, demo, standard):
        spy.hashes.clear()
        with pytest.raises(AppError):
            await auth_service.verify_credentials(user, VALID_PASSWORD)
        assert len(spy.hashes) == 1

    # Unknown and demo accounts are checked against the same constant dummy hash,
    # never against the demo account's own hash.
    spy.hashes.clear()
    for user in (None, demo):
        with pytest.raises(AppError):
            await auth_service.verify_credentials(user, VALID_PASSWORD)
    assert spy.hashes[0] == spy.hashes[1]
    assert spy.hashes[0] != demo.hashed_password
    assert spy.hashes[0].startswith("$argon2id$")


def test_the_dummy_hash_costs_as_much_as_a_real_password_hash(standard_hash: str) -> None:
    # Its embedded parameters set the verification cost: if they drift from `hash_password`,
    # unknown e-mails and demo accounts would answer measurably faster than real ones.
    def parameters(encoded: str) -> str:
        return encoded.split("$")[3]

    assert parameters(auth_service.DUMMY_PASSWORD_HASH) == parameters(standard_hash)
    assert not verify_password(VALID_PASSWORD, auth_service.DUMMY_PASSWORD_HASH)


async def test_concurrent_password_verification_is_bounded_to_two_at_a_time(
    standard_hash: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Login is unauthenticated and each verification allocates 64 MiB.
    lock = threading.Lock()
    running = 0
    peak = 0

    def slow_verify(password: str, hashed_password: str) -> bool:
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return True

    monkeypatch.setattr(auth_service, "verify_password", slow_verify)
    user = make_user(standard_hash)

    await asyncio.gather(*(auth_service.verify_credentials(user, VALID_PASSWORD) for _ in range(8)))

    assert peak == 2


# --- T039a: bounded rate-limiter memory -------------------------------------------------------


def make_capped_limiter(max_keys: int) -> SlidingWindowRateLimiter:
    return SlidingWindowRateLimiter(
        limit=1, window_seconds=3600, clock=FakeClock(), max_keys=max_keys
    )


def test_the_limiter_forgets_the_oldest_key_when_the_cap_is_reached() -> None:
    limiter = make_capped_limiter(max_keys=3)
    for key in ("a", "b", "c"):
        assert limiter.hit(key) is None

    assert limiter.hit("d") is None  # evicts "a", the oldest key

    assert limiter.tracked_keys == 3
    assert limiter.hit("c") is not None  # still tracked, still over budget
    assert limiter.hit("a") is None  # was evicted, so it starts over


def test_hitting_an_already_tracked_key_at_the_cap_evicts_nothing() -> None:
    limiter = make_capped_limiter(max_keys=2)
    limiter.hit("a")
    limiter.hit("b")

    assert limiter.hit("a") is not None

    assert limiter.tracked_keys == 2
    assert limiter.hit("b") is not None  # "b" survived


def test_the_default_cap_is_ten_thousand_keys_so_spoofed_ips_cannot_grow_memory() -> None:
    limiter = SlidingWindowRateLimiter(limit=1, window_seconds=3600, clock=FakeClock())

    for index in range(10_005):
        limiter.hit(f"spoofed-{index}")

    assert limiter.tracked_keys == 10_000


# --- T039a: password pool saturation ----------------------------------------------------------


def slow_verify(password: str, hashed_password: str) -> bool:
    time.sleep(0.4)
    return True


def set_password_op_timeout(monkeypatch: pytest.MonkeyPatch, seconds: str) -> None:
    monkeypatch.setenv("PASSWORD_OP_TIMEOUT_SECONDS", seconds)
    get_settings.cache_clear()


async def occupy_both_password_slots(
    monkeypatch: pytest.MonkeyPatch,
) -> list["asyncio.Task[User]"]:
    monkeypatch.setattr(auth_service, "verify_password", slow_verify)
    holders = [
        asyncio.create_task(auth_service.verify_credentials(make_user(LOCKED_HASH), VALID_PASSWORD))
        for _ in range(2)
    ]
    await asyncio.sleep(0.05)  # both are now inside their worker threads
    return holders


@pytest.mark.parametrize("operation", ["verify", "hash"])
async def test_a_saturated_password_pool_answers_429_instead_of_queueing(
    operation: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_password_op_timeout(monkeypatch, "0.1")
    holders = await occupy_both_password_slots(monkeypatch)

    started = time.perf_counter()
    with pytest.raises(AppError) as exc_info:
        if operation == "verify":
            await auth_service.verify_credentials(make_user(LOCKED_HASH), VALID_PASSWORD)
        else:
            await auth_service.create_locked_password_hash()
    elapsed = time.perf_counter() - started

    assert exc_info.value.error_code == ErrorCode.AUTH_RATE_LIMITED
    assert exc_info.value.status_code == 429
    assert exc_info.value.headers == {"Retry-After": "5"}
    # It gave up at the timeout rather than waiting for the 0.4s holders to finish.
    assert 0.09 <= elapsed < 0.3
    assert len(await asyncio.gather(*holders)) == 2  # the running operations are unaffected


async def test_a_timed_out_waiter_does_not_leak_a_password_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_password_op_timeout(monkeypatch, "0.1")
    holders = await occupy_both_password_slots(monkeypatch)
    with pytest.raises(AppError):
        await auth_service.verify_credentials(make_user(LOCKED_HASH), VALID_PASSWORD)
    await asyncio.gather(*holders)

    set_password_op_timeout(monkeypatch, "2.0")
    lock = threading.Lock()
    running = 0
    peak = 0

    def tracked_verify(password: str, hashed_password: str) -> bool:
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return True

    monkeypatch.setattr(auth_service, "verify_password", tracked_verify)
    user = make_user(LOCKED_HASH)
    await asyncio.gather(*(auth_service.verify_credentials(user, VALID_PASSWORD) for _ in range(4)))

    assert peak == 2  # both slots are usable again


async def test_the_timeout_bounds_the_wait_for_a_slot_not_the_hash_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_password_op_timeout(monkeypatch, "0.1")
    monkeypatch.setattr(auth_service, "verify_password", slow_verify)  # takes 0.4s > 0.1s
    user = make_user(LOCKED_HASH)

    assert await auth_service.verify_credentials(user, VALID_PASSWORD) is user


# --- T039a: login e-mail schema parity --------------------------------------------------------

LOGIN_EMAIL_PATTERN = r"^[^@\s]{1,64}@[^@\s]+$"


def email_schema(model_name: str) -> dict[str, object]:
    properties: dict[str, dict[str, object]] = getattr(
        auth_schemas, model_name
    ).model_json_schema()["properties"]
    return properties["email"]


def test_the_login_email_schema_is_the_lenient_pattern_without_an_email_format() -> None:
    schema = email_schema("UserLoginRequest")

    assert schema["pattern"] == LOGIN_EMAIL_PATTERN
    assert schema["maxLength"] == 255
    assert "format" not in schema


def test_the_register_email_schema_stays_a_strict_email_format() -> None:
    assert email_schema("UserRegisterRequest")["format"] == "email"


@pytest.mark.parametrize(
    "email",
    [
        pytest.param("demo-1234@demo.quantis.local", id="demo-local-domain"),
        pytest.param("a@b", id="dotless-domain"),
        pytest.param("x" * 64 + "@quantis.io", id="64-char-local-part"),
    ],
)
def test_login_accepts_addresses_that_reach_credential_verification(email: str) -> None:
    assert build_request("UserLoginRequest", email=email).email == email  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "email",
    [
        pytest.param("x" * 65 + "@quantis.io", id="65-char-local-part"),
        pytest.param("a b@quantis.io", id="space-in-local-part"),
        pytest.param("a@quantis io", id="space-in-domain"),
        pytest.param("@quantis.io", id="empty-local-part"),
        pytest.param("analyst@", id="empty-domain"),
    ],
)
def test_login_rejects_addresses_the_lenient_pattern_rejects(email: str) -> None:
    with pytest.raises(ValidationError):
        build_request("UserLoginRequest", email=email)


def test_registration_still_rejects_the_reserved_demo_domain() -> None:
    with pytest.raises(ValidationError):
        build_request("UserRegisterRequest", email="demo-1234@demo.quantis.local")


# --- T039a: 422 detail sanitization -----------------------------------------------------------

PASSWORD_REGEX = r"^(?=.*[A-Za-z])(?=.*\d).{8,128}$"


def pattern_mismatch(*loc: str) -> dict[str, object]:
    return {
        "type": "string_pattern_mismatch",
        "loc": loc,
        "msg": f"String should match pattern '{PASSWORD_REGEX}'",
        "input": "hunter-secret",
        "ctx": {"pattern": PASSWORD_REGEX},
    }


def test_a_password_pattern_mismatch_is_summarized_without_the_regex() -> None:
    detail = summarize_validation_errors([pattern_mismatch("body", "password")])

    assert detail == "body.password: Must contain at least one letter and one number."


def test_an_email_pattern_mismatch_is_summarized_without_the_regex() -> None:
    detail = summarize_validation_errors([pattern_mismatch("body", "email")])

    assert detail == "body.email: Enter a valid email address."


def test_any_other_pattern_mismatch_gets_a_generic_message() -> None:
    detail = summarize_validation_errors([pattern_mismatch("body", "nickname")])

    assert detail == "body.nickname: Invalid format."
    assert "^" not in detail
    assert "(?=" not in detail


# --- US3: refresh and logout request schemas (T043) -------------------------------------------

TOKEN_REQUEST_MODELS = ["RefreshRequest", "LogoutRequest"]


def build_token_request(model_name: str, **fields: object) -> object:
    model = getattr(auth_schemas, model_name)
    return model(**{"refresh_token": "r" * 64, **fields})


@pytest.mark.parametrize("model_name", TOKEN_REQUEST_MODELS)
@pytest.mark.parametrize("length", [16, 64, 256])
def test_token_requests_accept_a_refresh_token_of_16_to_256_characters(
    model_name: str, length: int
) -> None:
    request = build_token_request(model_name, refresh_token="r" * length)

    assert request.refresh_token == "r" * length  # type: ignore[attr-defined]


@pytest.mark.parametrize("model_name", TOKEN_REQUEST_MODELS)
@pytest.mark.parametrize("token", ["", "r" * 15, "r" * 257])
def test_token_requests_reject_a_refresh_token_out_of_range(model_name: str, token: str) -> None:
    with pytest.raises(ValidationError):
        build_token_request(model_name, refresh_token=token)


@pytest.mark.parametrize("model_name", TOKEN_REQUEST_MODELS)
def test_token_requests_require_the_refresh_token_and_forbid_other_fields(model_name: str) -> None:
    model = getattr(auth_schemas, model_name)

    with pytest.raises(ValidationError):
        model()
    with pytest.raises(ValidationError):
        build_token_request(model_name, user_id=str(uuid.uuid4()))


@pytest.mark.parametrize("model_name", TOKEN_REQUEST_MODELS)
def test_token_request_json_schema_matches_the_spec_bounds(model_name: str) -> None:
    properties: dict[str, dict[str, object]] = getattr(
        auth_schemas, model_name
    ).model_json_schema()["properties"]

    assert properties["refresh_token"]["minLength"] == 16
    assert properties["refresh_token"]["maxLength"] == 256
