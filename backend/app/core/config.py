from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo-root .env, so it resolves whether uvicorn/pytest run from backend/ or the root.
# A missing file is ignored (containers receive real environment variables).
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
MIN_PRODUCTION_SECRET_BYTES = 32
PLACEHOLDER_SECRETS = frozenset(
    {
        "replace-me-with-a-generated-secret",
        "local-dev-only-secret-not-for-production-use-0123456789",
    }
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    ENV: Literal["local", "production"] = "local"
    DATABASE_URL: str
    JWT_SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=15, gt=0)
    REFRESH_TOKEN_EXPIRE_DAYS: int = Field(default=7, gt=0)
    # Capped at 60: the demo hard TTL of created_at + 1h is a domain invariant.
    DEMO_SESSION_TTL_MINUTES: int = Field(default=60, gt=0, le=60)
    DEMO_RATE_LIMIT_PER_HOUR: int = Field(default=10, gt=0)
    CORS_ORIGINS: list[str] = ["http://localhost:5173"]

    @model_validator(mode="after")
    def reject_weak_secret_in_production(self) -> Self:
        if self.ENV != "production":
            return self
        if self.JWT_SECRET_KEY in PLACEHOLDER_SECRETS:
            raise ValueError("JWT_SECRET_KEY must not be a known placeholder when ENV=production")
        if len(self.JWT_SECRET_KEY.encode()) < MIN_PRODUCTION_SECRET_BYTES:
            raise ValueError(
                f"JWT_SECRET_KEY must be at least {MIN_PRODUCTION_SECRET_BYTES} bytes "
                "when ENV=production"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
