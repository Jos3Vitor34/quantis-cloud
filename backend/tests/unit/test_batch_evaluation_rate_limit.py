"""Unit tests for the batch submission limit (feature 004, T021). No database."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request

from app.core.config import get_settings
from app.core.exceptions import AuthError, ErrorCode
from app.core.rate_limit import (
    BATCH_EVALUATION_RATE_LIMIT_WINDOW_SECONDS,
    SlidingWindowRateLimiter,
    enforce_batch_evaluation_rate_limit,
)


def request_from(app: FastAPI | SimpleNamespace, host: str = "203.0.113.7") -> Request:
    return Request({"type": "http", "headers": [], "client": (host, 50000), "app": app})


def limited_app(limit: int) -> SimpleNamespace:
    limiter = SlidingWindowRateLimiter(limit=limit, window_seconds=3600)
    return SimpleNamespace(state=SimpleNamespace(batch_evaluation_rate_limiter=limiter))


def test_submissions_within_the_budget_pass() -> None:
    app = limited_app(2)

    enforce_batch_evaluation_rate_limit(request_from(app))
    enforce_batch_evaluation_rate_limit(request_from(app))


def test_the_submission_past_the_budget_is_a_429_with_retry_after() -> None:
    app = limited_app(1)
    enforce_batch_evaluation_rate_limit(request_from(app))

    with pytest.raises(AuthError) as raised:
        enforce_batch_evaluation_rate_limit(request_from(app))

    assert raised.value.status_code == 429
    assert raised.value.error_code == ErrorCode.BATCH_EVALUATION_RATE_LIMITED
    assert raised.value.headers is not None
    assert 0 < int(raised.value.headers["Retry-After"]) <= 3600


def test_the_budget_is_per_client_ip() -> None:
    app = limited_app(1)
    enforce_batch_evaluation_rate_limit(request_from(app, "203.0.113.7"))

    enforce_batch_evaluation_rate_limit(request_from(app, "198.51.100.9"))


def test_the_window_is_one_hour() -> None:
    assert BATCH_EVALUATION_RATE_LIMIT_WINDOW_SECONDS == 3600


def test_each_app_gets_a_limiter_sized_by_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.main import create_app

    monkeypatch.setenv("BATCH_EVALUATION_RATE_LIMIT_PER_HOUR", "1")
    get_settings.cache_clear()
    app = create_app()
    enforce_batch_evaluation_rate_limit(request_from(app))

    with pytest.raises(AuthError):
        enforce_batch_evaluation_rate_limit(request_from(app))
    assert create_app().state.batch_evaluation_rate_limiter is not (
        app.state.batch_evaluation_rate_limiter
    )


def test_the_default_budget_is_ten_per_hour() -> None:
    from app.main import create_app

    app = create_app()
    for _ in range(10):
        enforce_batch_evaluation_rate_limit(request_from(app))

    with pytest.raises(AuthError):
        enforce_batch_evaluation_rate_limit(request_from(app))
