import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from app.core.config import get_settings
from app.core.exceptions import AppError, ErrorCode

JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_TYPE = "access"  # noqa: S105 - claim value, not a credential
# Tolerated clock drift between instances when checking `iat`/`exp`.
CLOCK_SKEW_LEEWAY_SECONDS = 5
REQUIRED_CLAIMS = ("sub", "email", "is_demo", "iat", "exp", "jti", "type")

_password_hash = PasswordHash((Argon2Hasher(time_cost=3, memory_cost=65536, parallelism=4),))


class TokenError(Exception):
    """Base class for access-token verification failures."""


class TokenExpiredError(TokenError):
    """The token's signature is valid but its `exp` has passed (AUTH_TOKEN_EXPIRED)."""


class TokenInvalidError(TokenError):
    """The token is malformed, forged, or not an access token (AUTH_TOKEN_INVALID)."""


@dataclass(frozen=True, slots=True)
class AccessTokenClaims:
    sub: uuid.UUID
    email: str
    is_demo: bool
    iat: datetime
    exp: datetime
    jti: str
    # The `users.token_version` the token was signed for.
    ver: int = 0


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    return _password_hash.verify(password, hashed_password)


def create_access_token(
    *,
    user_id: uuid.UUID,
    email: str,
    is_demo: bool,
    token_version: int = 0,
    expires_in: timedelta | None = None,
    now: datetime | None = None,
) -> str:
    """Sign an access JWT.

    `expires_in` lets callers clamp the lifetime (demo sessions are capped at
    `created_at + 1h`); `now` exists so tests can mint already-expired tokens.
    """
    settings = get_settings()
    issued_at = now or datetime.now(UTC)
    lifetime = (
        timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
        if expires_in is None
        else expires_in
    )
    if lifetime <= timedelta(0):
        # A clamp that reaches zero means "no valid token may be issued"; never fall back
        # to the full default lifetime.
        raise ValueError("expires_in must be a positive duration")
    payload = {
        "sub": str(user_id),
        "email": email,
        "is_demo": is_demo,
        "ver": token_version,
        "iat": issued_at,
        "exp": issued_at + lifetime,
        "jti": uuid.uuid4().hex,
        "type": ACCESS_TOKEN_TYPE,
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> AccessTokenClaims:
    try:
        payload = jwt.decode(
            token,
            get_settings().JWT_SECRET_KEY,
            algorithms=[JWT_ALGORITHM],
            options={"require": list(REQUIRED_CLAIMS)},
            leeway=CLOCK_SKEW_LEEWAY_SECONDS,
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenExpiredError from exc
    except jwt.InvalidTokenError as exc:
        raise TokenInvalidError from exc

    # Not a required claim: revisions from before feature 008 sign tokens without it.
    version = payload.get("ver", 0)
    if (
        payload["type"] != ACCESS_TOKEN_TYPE
        or not isinstance(payload["email"], str)
        or not isinstance(payload["is_demo"], bool)
        or type(version) is not int  # `True` is an instance of int
        or version < 0
    ):
        raise TokenInvalidError
    try:
        subject = uuid.UUID(payload["sub"])
    except ValueError as exc:
        raise TokenInvalidError from exc

    return AccessTokenClaims(
        sub=subject,
        email=payload["email"],
        is_demo=payload["is_demo"],
        iat=datetime.fromtimestamp(payload["iat"], UTC),
        exp=datetime.fromtimestamp(payload["exp"], UTC),
        jti=payload["jti"],
        ver=version,
    )


def unauthorized(error_code: ErrorCode, detail: str) -> AppError:
    return AppError(error_code, detail, headers={"WWW-Authenticate": "Bearer"})


def authenticate_access_token(token: str | None) -> AccessTokenClaims:
    """The claims of a presented bearer token, or the 401 every protected route answers with."""
    if not token:
        raise unauthorized(ErrorCode.AUTH_TOKEN_INVALID, "Missing or malformed bearer token.")
    try:
        return decode_access_token(token)
    except TokenExpiredError as exc:
        raise unauthorized(ErrorCode.AUTH_TOKEN_EXPIRED, "Access token has expired.") from exc
    except TokenInvalidError as exc:
        raise unauthorized(ErrorCode.AUTH_TOKEN_INVALID, "Invalid access token.") from exc


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
