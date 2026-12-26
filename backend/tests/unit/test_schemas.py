import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from app.models import User
from app.schemas.auth import ErrorCode, ErrorResponse, MessageResponse, TokenResponse
from app.schemas.user import UserResponse

NOW = datetime(2026, 10, 29, 12, 0, tzinfo=UTC)


def _user_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": uuid.uuid4(),
        "email": "analyst@quantis.io",
        "is_demo": False,
        "created_at": NOW,
        "updated_at": NOW,
    }
    payload.update(overrides)
    return payload


def _token_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "access_token": "access",
        "refresh_token": "refresh",
        "expires_in": 900,
        "user": _user_payload(),
    }
    payload.update(overrides)
    return payload


# --- UserResponse (T015) -------------------------------------------------------------------


def test_user_response_fields_match_openapi() -> None:
    assert set(UserResponse.model_fields) == {"id", "email", "is_demo", "created_at", "updated_at"}


def test_user_response_never_exposes_hashed_password() -> None:
    user = User(
        id=uuid.uuid4(),
        email="analyst@quantis.io",
        hashed_password="$argon2id$secret-material",
        is_demo=False,
        created_at=NOW,
        updated_at=NOW,
    )

    response = UserResponse.model_validate(user)

    assert "hashed_password" not in response.model_dump()
    assert "secret-material" not in response.model_dump_json()


def test_user_response_accepts_reserved_local_demo_email() -> None:
    email = f"demo-{uuid.uuid4()}@demo.quantis.local"

    assert UserResponse(**_user_payload(email=email, is_demo=True)).email == email


def test_user_response_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        UserResponse(**_user_payload(hashed_password="x"))


def test_user_response_serializes_to_json_types() -> None:
    dumped = UserResponse(**_user_payload()).model_dump(mode="json")

    assert isinstance(dumped["id"], str)
    assert dumped["created_at"].startswith("2026-10-29T12:00:00")


# --- ErrorResponse / MessageResponse (T016) ------------------------------------------------


def test_error_codes_match_openapi_enum() -> None:
    # Same values in the same order as the canonical spec's ErrorResponse.error_code enum, so
    # the generated /openapi.json lists them identically (feature 002 added the AUDIT_* codes,
    # feature 003 AUDIT_JOB_NOT_COMPLETED and AUDIT_REPORT_RATE_LIMITED, feature 004 the
    # BATCH_EVALUATION_* codes, the limits of 2026-12-22 AUDIT_EXPORT_RATE_LIMITED, feature 008
    # AUTH_DEMO_FORBIDDEN, and the work of 2026-12-26 STORAGE_UNAVAILABLE).
    assert [code.value for code in ErrorCode] == [
        "AUTH_EMAIL_ALREADY_EXISTS",
        "AUTH_INVALID_CREDENTIALS",
        "AUTH_TOKEN_INVALID",
        "AUTH_TOKEN_EXPIRED",
        "AUTH_TOKEN_REVOKED",
        "AUTH_DEMO_SESSION_EXPIRED",
        "AUTH_DEMO_RATE_LIMITED",
        "AUTH_RATE_LIMITED",
        "AUTH_DEMO_FORBIDDEN",
        "AUDIT_FILE_TOO_LARGE",
        "AUDIT_FILE_INVALID",
        "AUDIT_JOB_NOT_FOUND",
        "AUDIT_JOB_NOT_COMPLETED",
        "AUDIT_RATE_LIMITED",
        "AUDIT_REPORT_RATE_LIMITED",
        "AUDIT_EXPORT_RATE_LIMITED",
        "BATCH_EVALUATION_NOT_FOUND",
        "BATCH_EVALUATION_RATE_LIMITED",
        "STORAGE_UNAVAILABLE",
        "VALIDATION_ERROR",
    ]


def test_error_response_serializes_code_as_plain_string() -> None:
    response = ErrorResponse(
        detail="Invalid email or password.", error_code=ErrorCode.AUTH_INVALID_CREDENTIALS
    )

    assert response.model_dump(mode="json") == {
        "detail": "Invalid email or password.",
        "error_code": "AUTH_INVALID_CREDENTIALS",
    }


def test_error_response_rejects_unknown_error_code() -> None:
    with pytest.raises(ValidationError):
        ErrorResponse.model_validate({"detail": "nope", "error_code": "SOMETHING_ELSE"})


def test_message_response_carries_a_message() -> None:
    assert MessageResponse(message="Session terminated successfully.").message.startswith("Session")


# --- TokenResponse (T016) ------------------------------------------------------------------


def test_token_response_defaults_to_bearer_and_nests_user() -> None:
    response = TokenResponse(**_token_payload())

    assert response.token_type == "bearer"
    assert response.expires_in == 900
    assert response.user.email == "analyst@quantis.io"


def test_token_response_serialization_has_exactly_the_openapi_fields() -> None:
    dumped = TokenResponse(**_token_payload()).model_dump(mode="json")

    assert set(dumped) == {"access_token", "refresh_token", "token_type", "expires_in", "user"}
    assert "hashed_password" not in dumped["user"]


def test_token_response_rejects_non_bearer_token_type() -> None:
    with pytest.raises(ValidationError):
        TokenResponse(**_token_payload(token_type="mac"))


def test_token_response_requires_integer_expires_in() -> None:
    with pytest.raises(ValidationError):
        TokenResponse(**_token_payload(expires_in="soon"))
