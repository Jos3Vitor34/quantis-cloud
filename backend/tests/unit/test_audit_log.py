"""Security events: one line of JSON each, with no personal data (feature 007, T010)."""

import json
import logging
import uuid
from collections.abc import Iterator

import pytest

from app.core import database
from app.core.audit_log import emit_security_event
from app.core.exceptions import ErrorCode
from app.main import create_app
from tests.utils import SecurityLog

IP_HASH = "0123456789abcdef" * 4
ACCOUNT_HASH = "fedcba9876543210" * 4
USER_ID = uuid.UUID("6f1c1c1e-7f0b-4c59-9c52-0c8d5f3f6a01")


@pytest.fixture
def security_log() -> Iterator[SecurityLog]:
    with SecurityLog.capture() as log:
        yield log


def test_an_event_is_one_line_of_compact_json_without_the_empty_fields(
    security_log: SecurityLog,
) -> None:
    emit_security_event(
        event="auth.login.succeeded", severity="INFO", ip_hash=IP_HASH, user_id=USER_ID
    )

    (record,) = security_log.records
    assert record.name == "app.security"
    assert record.levelno == logging.INFO
    assert record.getMessage() == (
        '{"event":"auth.login.succeeded","ip_hash":"0123456789abcdef","logger":"app.security",'
        '"severity":"INFO","user_id":"6f1c1c1e-7f0b-4c59-9c52-0c8d5f3f6a01"}'
    )


def test_a_warning_carries_every_field_with_its_hashes_cut_to_16_characters(
    security_log: SecurityLog,
) -> None:
    emit_security_event(
        event="rate_limit.rejected",
        severity="WARNING",
        ip_hash=IP_HASH,
        account_hash=ACCOUNT_HASH,
        reason="spent",
        scope="account",
        limiter="login_account",
        error_code=ErrorCode.AUTH_RATE_LIMITED,
        retry_after=900,
    )

    (record,) = security_log.records
    assert record.levelno == logging.WARNING
    assert json.loads(record.getMessage()) == {
        "severity": "WARNING",
        "logger": "app.security",
        "event": "rate_limit.rejected",
        "ip_hash": "0123456789abcdef",
        "account_hash": "fedcba9876543210",
        "reason": "spent",
        "scope": "account",
        "limiter": "login_account",
        "error_code": "AUTH_RATE_LIMITED",
        "retry_after": 900,
    }


def test_a_percent_sign_or_a_line_break_cannot_break_the_line(security_log: SecurityLog) -> None:
    emit_security_event(event="x", severity="INFO", ip_hash=IP_HASH, reason="100%s\nforged")

    assert security_log.lines[0].count("\n") == 0
    assert security_log.events[0]["reason"] == "100%s\nforged"


def test_the_app_writes_security_events_as_bare_json_exactly_once() -> None:
    create_app()
    create_app()

    logger = logging.getLogger("app.security")
    # The exact type: pytest adds its own subclasses to a logger that does not propagate.
    streams = [h for h in logger.handlers if type(h) is logging.StreamHandler]
    assert len(streams) == 1
    # Through the `app` logger too, each event would be written twice, once with a text prefix.
    assert logger.propagate is False
    assert logger.isEnabledFor(logging.INFO)
    record = logger.makeRecord("app.security", logging.INFO, "", 0, '{"a":1}', (), None)
    assert streams[0].format(record) == '{"a":1}'


def test_the_engine_keeps_bound_values_out_of_its_errors() -> None:
    database.get_engine.cache_clear()
    try:
        assert database.get_engine().sync_engine.hide_parameters is True
    finally:
        database.get_engine.cache_clear()
