import re
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
)

from app.schemas.user import UserResponse

EMAIL_MAX_LENGTH = 255
PASSWORD_MAX_LENGTH = 128
# One "@", a non-empty local part (RFC 5321 caps it at 64) and a non-empty domain, no whitespace.
_LENIENT_EMAIL = re.compile(r"[^@\s]{1,64}@[^@\s]+")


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


def _normalize_email(value: object) -> object:
    return value.strip().lower() if isinstance(value, str) else value


def _check_lenient_email(value: str) -> str:
    if len(value) > EMAIL_MAX_LENGTH or _LENIENT_EMAIL.fullmatch(value) is None:
        raise ValueError("value is not a valid email address")
    return value


# Registration is strict (no reserved domains such as `.local`). Login is lenient so that a
# demo address (`@demo.quantis.local`) reaches credential verification and gets the same
# 401 AUTH_INVALID_CREDENTIALS as any other failure instead of a revealing 422.
RegisterEmail = Annotated[
    EmailStr, BeforeValidator(_normalize_email), Field(max_length=EMAIL_MAX_LENGTH)
]
LoginEmail = Annotated[
    str,
    BeforeValidator(_normalize_email),
    AfterValidator(_check_lenient_email),
    Field(max_length=EMAIL_MAX_LENGTH),
]


class UserRegisterRequest(_StrictModel):
    # The openapi.yaml password `pattern` uses lookaheads, which the default Rust regex engine
    # does not support.
    model_config = ConfigDict(extra="forbid", regex_engine="python-re")

    email: RegisterEmail
    password: str = Field(
        min_length=8,
        max_length=PASSWORD_MAX_LENGTH,
        pattern=r"^(?=.*[A-Za-z])(?=.*\d).{8,128}$",
    )


class UserLoginRequest(_StrictModel):
    email: LoginEmail
    # Complexity is enforced at registration only; login must not reveal the rules.
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)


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
