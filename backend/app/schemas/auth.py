from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, EmailStr, Field

from app.core.exceptions import ErrorCode
from app.schemas.text import STORABLE
from app.schemas.user import UserResponse

# ErrorCode lives in app.core.exceptions; re-exported so existing schema imports keep working.
__all__ = ["ErrorCode"]

EMAIL_MAX_LENGTH = 255
PASSWORD_MAX_LENGTH = 128
# One "@", a non-empty local part (RFC 5321 caps it at 64) and a non-empty domain, no whitespace.
LENIENT_EMAIL_PATTERN = r"^[^@\s]{1,64}@[^@\s]+$"


class _StrictModel(BaseModel):
    # openapi.yaml marks every auth schema `additionalProperties: false`.
    model_config = ConfigDict(extra="forbid")


def _normalize_email(value: object) -> object:
    return value.strip().lower() if isinstance(value, str) else value


# Registration is strict (no reserved domains such as `.local`). Login is lenient so that a
# demo address (`@demo.quantis.local`) reaches credential verification and gets the same
# 401 AUTH_INVALID_CREDENTIALS as any other failure instead of a revealing 422.
RegisterEmail = Annotated[
    EmailStr, BeforeValidator(_normalize_email), Field(max_length=EMAIL_MAX_LENGTH)
]
LoginEmail = Annotated[
    str,
    # The constraints must come before the BeforeValidator: after it, Pydantic still enforces
    # `pattern` but leaves it out of the generated JSON schema, which has to match openapi.yaml.
    Field(max_length=EMAIL_MAX_LENGTH, pattern=LENIENT_EMAIL_PATTERN),
    BeforeValidator(_normalize_email),
    STORABLE,
]


# A password being chosen. The pattern uses lookaheads, which the default Rust regex engine does
# not support, so a model with this field sets `regex_engine="python-re"`.
NewPassword = Annotated[
    str,
    Field(
        min_length=8,
        max_length=PASSWORD_MAX_LENGTH,
        pattern=r"^(?=.*[A-Za-z])(?=.*\d).{8,128}$",
    ),
]


class UserRegisterRequest(_StrictModel):
    model_config = ConfigDict(extra="forbid", regex_engine="python-re")

    email: RegisterEmail
    password: NewPassword


class UserLoginRequest(_StrictModel):
    email: LoginEmail
    # Complexity is enforced at registration only; login must not reveal the rules.
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)


REFRESH_TOKEN_MIN_LENGTH = 16
REFRESH_TOKEN_MAX_LENGTH = 256
RefreshTokenValue = Annotated[
    str, Field(min_length=REFRESH_TOKEN_MIN_LENGTH, max_length=REFRESH_TOKEN_MAX_LENGTH)
]


class RefreshRequest(_StrictModel):
    refresh_token: RefreshTokenValue


class LogoutRequest(_StrictModel):
    refresh_token: RefreshTokenValue


class ChangePasswordRequest(_StrictModel):
    model_config = ConfigDict(extra="forbid", regex_engine="python-re")

    # No complexity rule, as at login: it is compared with what is stored.
    current_password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)
    new_password: NewPassword


class TokenResponse(_StrictModel):
    # openapi.yaml lists `token_type` as required in the response, even though it has a default.
    model_config = ConfigDict(extra="forbid", json_schema_serialization_defaults_required=True)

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
