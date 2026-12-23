"""Security events for the people who watch the service (domain.md section 2.11).

Each event is one line of JSON on `app.security`, which Cloud Run turns into a `jsonPayload` that
Cloud Logging can filter and count. `main._configure_app_logging` sets the logger up.

An event never holds an e-mail address, an IP address, a password or a token. Callers pass the
salted digests the rate limiters use, and only their first characters are written: enough to tell
that two events come from the same client or aim at the same account.
"""

import json
import logging
import uuid
from typing import Literal

from app.core.exceptions import ErrorCode

SECURITY_LOGGER_NAME = "app.security"
HASH_PREFIX_LENGTH = 16

_logger = logging.getLogger(SECURITY_LOGGER_NAME)


def emit_security_event(
    *,
    event: str,
    severity: Literal["INFO", "WARNING"],
    ip_hash: str,
    user_id: uuid.UUID | None = None,
    account_hash: str | None = None,
    reason: str | None = None,
    scope: Literal["ip", "account"] | None = None,
    limiter: str | None = None,
    error_code: ErrorCode | None = None,
    retry_after: int | None = None,
) -> None:
    """Write one event. Fields left out are not in the line."""
    fields = {
        "severity": severity,
        "logger": SECURITY_LOGGER_NAME,
        "event": event,
        "ip_hash": ip_hash[:HASH_PREFIX_LENGTH],
        "user_id": None if user_id is None else str(user_id),
        "account_hash": None if account_hash is None else account_hash[:HASH_PREFIX_LENGTH],
        "reason": reason,
        "scope": scope,
        "limiter": limiter,
        "error_code": None if error_code is None else error_code.value,
        "retry_after": retry_after,
    }
    line = json.dumps(
        {name: value for name, value in fields.items() if value is not None},
        separators=(",", ":"),
        sort_keys=True,
    )
    if severity == "WARNING":
        _logger.warning(line)
    else:
        _logger.info(line)
