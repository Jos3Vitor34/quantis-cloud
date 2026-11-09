"""Unit tests for the executive report generation limit (feature 003, T013). No database."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request

from app.core.config import get_settings
from app.core.exceptions import AuthError, ErrorCode
from app.core.rate_limit import (
    EXECUTIVE_REPORT_RATE_LIMIT_WINDOW_SECONDS,
    SlidingWindowRateLimiter,
    check_executive_report_rate_limit,
    refund_executive_report_rate_limit,
)


def request_from(app: FastAPI | SimpleNamespace, host: str = "203.0.113.7") -> Request:
    return Request({"type": "http", "headers": [], "client": (host, 50000), "app": app})


def limited_app(limit: int) -> SimpleNamespace:
    limiter = SlidingWindowRateLimiter(limit=limit, window_seconds=3600)
    return SimpleNamespace(state=SimpleNamespace(executive_report_rate_limiter=limiter))


def test_generations_within_the_budget_pass() -> None:
    app = limited_app(2)

    check_executive_report_rate_limit(request_from(app))
    check_executive_report_rate_limit(request_from(app))


def test_the_generation_past_the_budget_is_a_429_with_retry_after() -> None:
    app = limited_app(1)
    check_executive_report_rate_limit(request_from(app))

    with pytest.raises(AuthError) as raised:
        check_executive_report_rate_limit(request_from(app))

    assert raised.value.status_code == 429
    assert raised.value.error_code == ErrorCode.AUDIT_REPORT_RATE_LIMITED
    assert raised.value.headers is not None
    assert 0 < int(raised.value.headers["Retry-After"]) <= 3600


def test_the_budget_is_per_client_ip() -> None:
    app = limited_app(1)
    check_executive_report_rate_limit(request_from(app, "203.0.113.7"))

    check_executive_report_rate_limit(request_from(app, "198.51.100.9"))


def test_the_window_is_one_hour() -> None:
    assert EXECUTIVE_REPORT_RATE_LIMIT_WINDOW_SECONDS == 3600


def test_each_app_gets_a_limiter_sized_by_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.main import create_app

    monkeypatch.setenv("AUDIT_REPORT_RATE_LIMIT_PER_HOUR", "1")
    get_settings.cache_clear()
    app = create_app()
    check_executive_report_rate_limit(request_from(app))

    with pytest.raises(AuthError):
        check_executive_report_rate_limit(request_from(app))
    assert create_app().state.executive_report_rate_limiter is not (
        app.state.executive_report_rate_limiter
    )


def test_a_refund_returns_the_newest_slot() -> None:
    limiter = SlidingWindowRateLimiter(limit=1, window_seconds=3600)
    assert limiter.hit("client") is None
    assert limiter.hit("client") is not None

    limiter.refund("client")

    assert limiter.hit("client") is None


def test_refunding_an_unknown_or_spent_key_does_nothing() -> None:
    limiter = SlidingWindowRateLimiter(limit=1, window_seconds=3600)

    limiter.refund("never-seen")
    assert limiter.hit("client") is None
    limiter.refund("client")
    limiter.refund("client")

    assert limiter.hit("client") is None
    assert limiter.hit("client") is not None


def test_a_refunded_generation_can_be_spent_again() -> None:
    app = limited_app(1)
    check_executive_report_rate_limit(request_from(app))

    refund_executive_report_rate_limit(request_from(app))

    check_executive_report_rate_limit(request_from(app))
    with pytest.raises(AuthError):
        check_executive_report_rate_limit(request_from(app))


def test_retry_after_never_exceeds_the_window_on_a_large_clock_value() -> None:
    # At this monotonic reading `now + 3600 - now` rounds to 3600.0000000000005, which
    # `math.ceil` turned into a 3601-second Retry-After.
    limiter = SlidingWindowRateLimiter(
        limit=1, window_seconds=3600, clock=lambda: 8385533.526050798
    )
    assert limiter.hit("client") is None

    assert limiter.hit("client") == 3600
