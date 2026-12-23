import hashlib
import secrets
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core import security
from app.core.config import get_settings
from app.core.security import (
    TokenExpiredError,
    TokenInvalidError,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)

JWT_SECRET = secrets.token_urlsafe(48)
USER_ID = uuid.uuid4()
EMAIL = "analyst@quantis.io"


@pytest.fixture(autouse=True)
def configured_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/quantis"
    )
    monkeypatch.setenv("JWT_SECRET_KEY", JWT_SECRET)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _token(**overrides: object) -> str:
    kwargs: dict[str, object] = {"user_id": USER_ID, "email": EMAIL, "is_demo": False}
    kwargs.update(overrides)
    return create_access_token(**kwargs)  # type: ignore[arg-type]


def _forge(payload: dict[str, object], *, key: str = JWT_SECRET, algorithm: str = "HS256") -> str:
    return jwt.encode(payload, key, algorithm=algorithm)


def _valid_payload(**overrides: object) -> dict[str, object]:
    now = datetime.now(UTC)
    payload: dict[str, object] = {
        "sub": str(USER_ID),
        "email": EMAIL,
        "is_demo": False,
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "jti": uuid.uuid4().hex,
        "type": "access",
    }
    payload.update(overrides)
    return payload


# --- Argon2id password hashing -------------------------------------------------------------


def test_hash_password_produces_argon2id_digest() -> None:
    assert hash_password("correct-horse-1").startswith("$argon2id$")


def test_hash_password_uses_spec_cost_parameters() -> None:
    assert "m=65536,t=3,p=4" in hash_password("correct-horse-1")


def test_hash_password_is_salted() -> None:
    assert hash_password("correct-horse-1") != hash_password("correct-horse-1")


def test_verify_password_accepts_the_original_password() -> None:
    digest = hash_password("correct-horse-1")

    assert verify_password("correct-horse-1", digest) is True


def test_verify_password_rejects_a_different_password() -> None:
    digest = hash_password("correct-horse-1")

    assert verify_password("correct-horse-2", digest) is False


# --- HS256 access tokens -------------------------------------------------------------------


def test_access_token_carries_the_specified_claims() -> None:
    raw = jwt.decode(_token(is_demo=True), JWT_SECRET, algorithms=["HS256"])

    assert raw["sub"] == str(USER_ID)
    assert raw["email"] == EMAIL
    assert raw["is_demo"] is True
    assert raw["type"] == "access"
    assert {"iat", "exp", "jti"} <= raw.keys()


def test_access_token_is_signed_with_hs256() -> None:
    assert jwt.get_unverified_header(_token())["alg"] == "HS256"


def test_access_token_defaults_to_fifteen_minutes() -> None:
    raw = jwt.decode(_token(), JWT_SECRET, algorithms=["HS256"])

    assert raw["exp"] - raw["iat"] == 900


def test_access_token_honours_a_shorter_lifetime() -> None:
    raw = jwt.decode(_token(expires_in=timedelta(minutes=2)), JWT_SECRET, algorithms=["HS256"])

    assert raw["exp"] - raw["iat"] == 120


def test_access_tokens_have_unique_jti() -> None:
    first = jwt.decode(_token(), JWT_SECRET, algorithms=["HS256"])
    second = jwt.decode(_token(), JWT_SECRET, algorithms=["HS256"])

    assert first["jti"] != second["jti"]


def test_decode_returns_typed_claims() -> None:
    claims = decode_access_token(_token(is_demo=True))

    assert claims.sub == USER_ID
    assert claims.email == EMAIL
    assert claims.is_demo is True
    assert claims.jti
    assert claims.exp > claims.iat


def test_decode_rejects_an_expired_token() -> None:
    expired = _token(now=datetime.now(UTC) - timedelta(hours=1))

    with pytest.raises(TokenExpiredError):
        decode_access_token(expired)


def test_decode_rejects_a_bad_signature() -> None:
    forged = _forge(_valid_payload(), key=secrets.token_urlsafe(48))

    with pytest.raises(TokenInvalidError):
        decode_access_token(forged)


def test_decode_rejects_garbage() -> None:
    with pytest.raises(TokenInvalidError):
        decode_access_token("not-a-jwt")


def test_decode_rejects_a_non_access_token_type() -> None:
    with pytest.raises(TokenInvalidError):
        decode_access_token(_forge(_valid_payload(type="refresh")))


def test_decode_rejects_unsigned_alg_none_tokens() -> None:
    # PyJWT's "none" algorithm takes "" as no key (None no longer type-checks once cryptography,
    # a google-auth dependency, makes PyJWT's key annotations concrete).
    unsigned = jwt.encode(_valid_payload(), key="", algorithm="none")
    assert unsigned.endswith(".")  # header.payload. with an empty signature

    with pytest.raises(TokenInvalidError):
        decode_access_token(unsigned)


def test_decode_rejects_other_hmac_algorithms() -> None:
    with pytest.raises(TokenInvalidError):
        decode_access_token(_forge(_valid_payload(), algorithm="HS512"))


@pytest.mark.parametrize("missing", ["sub", "email", "is_demo", "iat", "exp", "jti", "type"])
def test_decode_rejects_a_token_missing_a_required_claim(missing: str) -> None:
    payload = _valid_payload()
    del payload[missing]

    with pytest.raises(TokenInvalidError):
        decode_access_token(_forge(payload))


def test_decode_rejects_a_subject_that_is_not_a_uuid() -> None:
    with pytest.raises(TokenInvalidError):
        decode_access_token(_forge(_valid_payload(sub="not-a-uuid")))


def test_the_token_version_travels_in_the_ver_claim() -> None:
    token = _token(token_version=3)

    assert jwt.decode(token, JWT_SECRET, algorithms=["HS256"])["ver"] == 3
    assert decode_access_token(token).ver == 3


def test_a_token_carries_version_zero_unless_told_otherwise() -> None:
    raw = jwt.decode(_token(), JWT_SECRET, algorithms=["HS256"])

    assert raw["ver"] == 0


def test_a_token_from_before_feature_008_counts_as_version_zero() -> None:
    # The old revision keeps signing tokens without `ver` until the new one takes the traffic.
    legacy = _valid_payload()
    assert "ver" not in legacy

    assert decode_access_token(_forge(legacy)).ver == 0


@pytest.mark.parametrize("version", [True, False, -1, 1.0, "1", None, [1]])
def test_decode_rejects_a_version_that_is_not_a_whole_number(version: object) -> None:
    with pytest.raises(TokenInvalidError):
        decode_access_token(_forge(_valid_payload(ver=version)))


def test_token_errors_share_a_common_base() -> None:
    assert issubclass(TokenExpiredError, security.TokenError)
    assert issubclass(TokenInvalidError, security.TokenError)


# --- Opaque refresh tokens -----------------------------------------------------------------


def test_refresh_token_has_384_bits_of_entropy() -> None:
    token = generate_refresh_token()

    # token_urlsafe(48) -> 48 random bytes -> 64 base64url characters.
    assert len(token) == 64


def test_refresh_tokens_are_unique() -> None:
    assert generate_refresh_token() != generate_refresh_token()


def test_refresh_token_hash_is_sha256_hex() -> None:
    token = generate_refresh_token()

    digest = hash_refresh_token(token)

    assert digest == hashlib.sha256(token.encode()).hexdigest()
    assert len(digest) == 64


def test_refresh_token_hash_is_deterministic_and_input_sensitive() -> None:
    assert hash_refresh_token("a" * 32) == hash_refresh_token("a" * 32)
    assert hash_refresh_token("a" * 32) != hash_refresh_token("b" * 32)


@pytest.mark.parametrize("lifetime", [timedelta(0), timedelta(seconds=-1)])
def test_access_token_refuses_a_non_positive_lifetime(lifetime: timedelta) -> None:
    # A zero clamp must never silently fall back to the full 15-minute default.
    with pytest.raises(ValueError, match="expires_in"):
        _token(expires_in=lifetime)


# --- Clock-skew leeway ----------------------------------------------------------------------


def test_decode_tolerates_a_token_issued_a_few_seconds_in_the_future() -> None:
    # Two Cloud Run instances can disagree on the clock by a moment.
    skewed = _forge(_valid_payload(iat=datetime.now(UTC) + timedelta(seconds=3)))

    assert decode_access_token(skewed).sub == USER_ID


def test_decode_rejects_a_token_issued_far_in_the_future() -> None:
    future = _forge(_valid_payload(iat=datetime.now(UTC) + timedelta(minutes=5)))

    with pytest.raises(TokenInvalidError):
        decode_access_token(future)


def test_decode_leeway_does_not_extend_expiry_beyond_five_seconds() -> None:
    just_expired = _forge(_valid_payload(exp=datetime.now(UTC) - timedelta(seconds=30)))

    with pytest.raises(TokenExpiredError):
        decode_access_token(just_expired)
