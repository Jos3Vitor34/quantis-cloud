import secrets

import pytest
from pydantic import ValidationError

from app.core.config import Settings

LOCAL_DB_URL = "postgresql+asyncpg://quantis:quantis@localhost:5432/quantis"
STRONG_SECRET = secrets.token_urlsafe(48)

SETTINGS_ENV_VARS = (
    "ENV",
    "DATABASE_URL",
    "JWT_SECRET_KEY",
    "ACCESS_TOKEN_EXPIRE_MINUTES",
    "REFRESH_TOKEN_EXPIRE_DAYS",
    "DEMO_SESSION_TTL_MINUTES",
    "DEMO_RATE_LIMIT_PER_HOUR",
    "CORS_ORIGINS",
)


@pytest.fixture(autouse=True)
def clean_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in SETTINGS_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "DATABASE_URL": LOCAL_DB_URL,
        "JWT_SECRET_KEY": STRONG_SECRET,
        **overrides,
    }
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


def test_defaults_match_spec() -> None:
    settings = make_settings()

    assert settings.ENV == "local"
    assert settings.ACCESS_TOKEN_EXPIRE_MINUTES == 15
    assert settings.REFRESH_TOKEN_EXPIRE_DAYS == 7
    assert settings.DEMO_SESSION_TTL_MINUTES == 60
    assert settings.DEMO_RATE_LIMIT_PER_HOUR == 10
    assert settings.CORS_ORIGINS == ["http://localhost:5173"]


def test_values_are_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", LOCAL_DB_URL)
    monkeypatch.setenv("JWT_SECRET_KEY", STRONG_SECRET)
    monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "5")
    monkeypatch.setenv("CORS_ORIGINS", '["https://app.example.com","http://localhost:5173"]')

    settings = Settings(_env_file=None)

    assert settings.ACCESS_TOKEN_EXPIRE_MINUTES == 5
    assert settings.CORS_ORIGINS == ["https://app.example.com", "http://localhost:5173"]


def test_jwt_secret_key_is_required() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DATABASE_URL=LOCAL_DB_URL)


def test_unknown_env_value_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(ENV="staging")


@pytest.mark.parametrize(
    "placeholder",
    [
        "replace-me-with-a-generated-secret",
        "local-dev-only-secret-not-for-production-use-0123456789",
    ],
)
def test_production_rejects_placeholder_secret(placeholder: str) -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        make_settings(ENV="production", JWT_SECRET_KEY=placeholder)


def test_production_rejects_secret_shorter_than_32_bytes() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        make_settings(ENV="production", JWT_SECRET_KEY="x" * 31)


def test_production_counts_secret_length_in_bytes() -> None:
    # 16 two-byte characters = 32 bytes, 16 characters.
    settings = make_settings(ENV="production", JWT_SECRET_KEY="é" * 16)

    assert settings.ENV == "production"


def test_production_accepts_strong_secret() -> None:
    settings = make_settings(ENV="production")

    assert settings.JWT_SECRET_KEY == STRONG_SECRET


def test_local_allows_placeholder_secret() -> None:
    settings = make_settings(ENV="local", JWT_SECRET_KEY="replace-me-with-a-generated-secret")

    assert settings.ENV == "local"


@pytest.mark.parametrize(
    "name",
    [
        "ACCESS_TOKEN_EXPIRE_MINUTES",
        "REFRESH_TOKEN_EXPIRE_DAYS",
        "DEMO_SESSION_TTL_MINUTES",
        "DEMO_RATE_LIMIT_PER_HOUR",
    ],
)
@pytest.mark.parametrize("value", [0, -1])
def test_numeric_settings_must_be_positive(name: str, value: int) -> None:
    with pytest.raises(ValidationError, match=name):
        make_settings(**{name: value})


def test_demo_session_ttl_cannot_exceed_the_one_hour_invariant() -> None:
    assert make_settings(DEMO_SESSION_TTL_MINUTES=60).DEMO_SESSION_TTL_MINUTES == 60

    with pytest.raises(ValidationError, match="DEMO_SESSION_TTL_MINUTES"):
        make_settings(DEMO_SESSION_TTL_MINUTES=61)
