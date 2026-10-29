from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.user import UserResponse


class ErrorCode(StrEnum):
    AUTH_EMAIL_ALREADY_EXISTS = "AUTH_EMAIL_ALREADY_EXISTS"
    AUTH_INVALID_CREDENTIALS = "AUTH_INVALID_CREDENTIALS"
    AUTH_TOKEN_INVALID = "AUTH_TOKEN_INVALID"  # noqa: S105 - error code, not a credential
    AUTH_TOKEN_EXPIRED = "AUTH_TOKEN_EXPIRED"  # noqa: S105
    AUTH_TOKEN_REVOKED = "AUTH_TOKEN_REVOKED"  # noqa: S105
    AUTH_DEMO_SESSION_EXPIRED = "AUTH_DEMO_SESSION_EXPIRED"
    AUTH_DEMO_RATE_LIMITED = "AUTH_DEMO_RATE_LIMITED"
    VALIDATION_ERROR = "VALIDATION_ERROR"


class _StrictModel(BaseModel):
    # openapi.yaml marks every auth schema `additionalProperties: false`.
    model_config = ConfigDict(extra="forbid")


class TokenResponse(_StrictModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 - scheme name, not a credential
    expires_in: int
    user: UserResponse


class MessageResponse(_StrictModel):
    message: str


class ErrorResponse(_StrictModel):
    detail: str
    error_code: ErrorCode
