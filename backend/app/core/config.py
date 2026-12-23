import os
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo-root .env, so it resolves whether uvicorn/pytest run from backend/ or the root.
# A missing file is ignored (containers receive real environment variables).
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
MIN_DEPLOYED_SECRET_BYTES = 32
PLACEHOLDER_SECRETS = frozenset(
    {
        "replace-me-with-a-generated-secret",
        "local-dev-only-secret-not-for-production-use-0123456789",
    }
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    ENV: Literal["local", "staging", "production"] = "local"
    DATABASE_URL: str = Field(repr=False)
    JWT_SECRET_KEY: str = Field(repr=False)
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=15, gt=0)
    REFRESH_TOKEN_EXPIRE_DAYS: int = Field(default=7, gt=0)
    # A standard session ends this long after sign-in, however often it is renewed (domain.md 2.2).
    MAX_SESSION_LIFETIME_DAYS: int = Field(default=30, gt=0)
    # Capped at 60: the demo hard TTL of created_at + 1h is a domain invariant.
    DEMO_SESSION_TTL_MINUTES: int = Field(default=60, gt=0, le=60)
    DEMO_RATE_LIMIT_PER_HOUR: int = Field(default=10, gt=0)
    REGISTER_RATE_LIMIT_PER_HOUR: int = Field(default=10, gt=0)
    LOGIN_RATE_LIMIT_PER_MINUTE: int = Field(default=10, gt=0)
    # Failed sign-ins on one e-mail address, whichever networks they come from (domain.md 2.11).
    LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW: int = Field(default=10, gt=0)
    LOGIN_ACCOUNT_RATE_LIMIT_WINDOW_SECONDS: int = Field(default=900, gt=0)
    # Every renewal inserts a refresh token row that is kept for days. A page renews about four
    # times an hour, so this leaves room for many visitors behind one address.
    REFRESH_RATE_LIMIT_PER_HOUR: int = Field(default=60, gt=0)
    PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR: int = Field(default=5, gt=0)
    # How long a request may wait for one of the two Argon2id slots before it gets a 429.
    PASSWORD_OP_TIMEOUT_SECONDS: float = Field(default=2.0, gt=0)
    CORS_ORIGINS: list[str] = ["http://localhost:5173"]

    # --- Feature 002: spreadsheet ingestion & audit worker ---
    # /tmp/uploads on Linux containers; the OS temp dir on a Windows host.
    LOCAL_UPLOAD_DIR: Path = Path(tempfile.gettempdir()) / "uploads"
    MAX_UPLOAD_BYTES_STANDARD: int = Field(default=26_214_400, gt=0)  # 25 MB
    MAX_UPLOAD_BYTES_DEMO: int = Field(default=5_242_880, gt=0)  # 5 MB
    MAX_ROWS_STANDARD: int = Field(default=100_000, gt=0)
    MAX_ROWS_DEMO: int = Field(default=25_000, gt=0)
    # A wide table is the costliest to audit; the worker fails a job past these caps.
    MAX_COLUMNS_STANDARD: int = Field(default=100, gt=0)
    MAX_COLUMNS_DEMO: int = Field(default=50, gt=0)
    MAX_XLSX_UNCOMPRESSED_BYTES: int = Field(default=262_144_000, gt=0)  # 250 MiB
    MAX_PERSISTED_ANOMALIES_PER_JOB: int = Field(default=1_000, gt=0)
    AUDIT_UPLOAD_RATE_LIMIT_PER_HOUR: int = Field(default=20, gt=0)
    # One 100k-row audit (~229 MiB peak) at a time keeps a 512 MiB Cloud Run instance safe.
    AUDIT_WORKER_CONCURRENCY: int = Field(default=1, gt=0)

    # --- Feature 003: executive reports, Excel exports, GCS and Cloud Tasks ---
    # Counts only uncached or force=true generations; cached reads are free.
    AUDIT_REPORT_RATE_LIMIT_PER_HOUR: int = Field(default=10, gt=0)
    # Every download counts, cached or not: storage bills the traffic either way.
    AUDIT_EXPORT_RATE_LIMIT_PER_HOUR: int = Field(default=10, gt=0)
    # Off: reports come from the deterministic fallback, with no Vertex AI call.
    VERTEX_AI_ENABLED: bool = False
    GCP_PROJECT_ID: str = ""
    # Gemini 4 Hydrogen is served from `global` (not `us-central1`). Its Ruling 3 smoke test passed
    # 3/3 on 2026-12-06 with 9.5-25.4 s attempts, hence the 35 s per-attempt timeout.
    GCP_LOCATION: str = "global"
    VERTEX_MODEL_NAME: str = "gemini-4-hydrogen"
    VERTEX_TIMEOUT_SECONDS: float = Field(default=35.0, gt=0)
    VERTEX_MAX_RETRIES: int = Field(default=3, ge=1, le=10)
    # Attempts per UTC day for the whole project, retries included (specs/domain.md section 2.10).
    # Past it, reports and batches use the deterministic engine. 0 stops every call to the model.
    VERTEX_DAILY_ATTEMPT_LIMIT: int = Field(default=30, ge=0)
    GCS_UPLOAD_BUCKET: str = ""
    # A signed URL can be downloaded any number of times until it expires. The page starts the
    # download at once, and one that has started is not cut off.
    GCS_SIGNED_URL_EXPIRE_SECONDS: int = Field(default=60, gt=0, le=3600)
    CLOUD_TASKS_QUEUE_PATH: str = ""
    CLOUD_TASKS_HANDLER_URL: str = ""
    CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL: str = ""
    CLOUD_TASKS_OIDC_AUDIENCE: str = ""
    # Feature 006: how long Cloud Tasks waits for the worker before it retries the task (Cloud
    # Tasks allows 15 s to 30 min for HTTP targets). Keep the Cloud Run timeout at least this.
    CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS: int = Field(default=600, ge=15, le=1800)

    # --- Feature 004: transaction batch anomaly evaluation ---
    # POST /api/v1/batches submissions per hour per IP (each may call Vertex AI).
    BATCH_EVALUATION_RATE_LIMIT_PER_HOUR: int = Field(default=10, gt=0)

    # --- Feature 005: maintenance sweep windows and the sync batch slot timeout ---
    # PENDING/PROCESSING audit jobs and QUEUED/RUNNING batches untouched for this long are FAILED.
    STALE_AUDIT_JOB_TIMEOUT_MINUTES: int = Field(default=30, gt=0)
    STALE_BATCH_EVALUATION_TIMEOUT_MINUTES: int = Field(default=15, gt=0)
    # Demo users are deleted this long after creation (the session itself ends after 1 hour).
    DEMO_USER_RETENTION_HOURS: int = Field(default=2, gt=0)
    # Refresh tokens expired or revoked longer ago than this are deleted.
    REFRESH_TOKEN_RETENTION_DAYS: int = Field(default=7, gt=0)
    # ENV=local: upload, export and batch files older than this are deleted (*.part after 1 h).
    LOCAL_STORAGE_RETENTION_HOURS: int = Field(default=24, gt=0)
    # Finished audits and batches of standard accounts (domain.md section 2.9): deleted at this
    # age, then beyond the newest of each account, then beyond the newest of all accounts. The
    # sign-up copy in frontend/src/i18n states the first two bounds: change them together.
    STANDARD_DATA_RETENTION_DAYS: int = Field(default=30, ge=1)
    MAX_AUDIT_JOBS_PER_USER: int = Field(default=25, ge=1)
    MAX_BATCH_EVALUATIONS_PER_USER: int = Field(default=25, ge=1)
    MAX_STANDARD_AUDIT_JOBS_TOTAL: int = Field(default=200, ge=1)
    MAX_STANDARD_BATCH_EVALUATIONS_TOTAL: int = Field(default=200, ge=1)
    # How long a sync=true batch may wait for a report worker slot before it gets a 429.
    SYNC_BATCH_SLOT_TIMEOUT_SECONDS: float = Field(default=15.0, gt=0)
    # Proxies that append to X-Forwarded-For in front of the app (Cloud Run's front end: 1).
    TRUSTED_PROXY_HOPS: int = Field(default=1, ge=1, le=10)

    @model_validator(mode="after")
    def demo_caps_do_not_exceed_standard_caps(self) -> Self:
        # Demo is the restricted tier (domain.md); a larger demo cap is a misconfiguration.
        if self.MAX_UPLOAD_BYTES_DEMO > self.MAX_UPLOAD_BYTES_STANDARD:
            raise ValueError("MAX_UPLOAD_BYTES_DEMO must not exceed MAX_UPLOAD_BYTES_STANDARD")
        if self.MAX_ROWS_DEMO > self.MAX_ROWS_STANDARD:
            raise ValueError("MAX_ROWS_DEMO must not exceed MAX_ROWS_STANDARD")
        if self.MAX_COLUMNS_DEMO > self.MAX_COLUMNS_STANDARD:
            raise ValueError("MAX_COLUMNS_DEMO must not exceed MAX_COLUMNS_STANDARD")
        return self

    @model_validator(mode="after")
    def a_session_outlasts_its_refresh_tokens(self) -> Self:
        if self.MAX_SESSION_LIFETIME_DAYS < self.REFRESH_TOKEN_EXPIRE_DAYS:
            raise ValueError(
                "MAX_SESSION_LIFETIME_DAYS must not be less than REFRESH_TOKEN_EXPIRE_DAYS"
            )
        return self

    @model_validator(mode="after")
    def reject_local_env_on_cloud_run(self) -> Self:
        # Cloud Run always sets K_SERVICE. ENV defaults to "local", so a deploy that
        # forgets ENV would otherwise skip the secret guard below.
        if self.ENV == "local" and os.getenv("K_SERVICE"):
            raise ValueError(
                "ENV=local is not allowed on Cloud Run (K_SERVICE is set); "
                "set ENV=staging or ENV=production"
            )
        return self

    @model_validator(mode="after")
    def reject_weak_secret_in_deployed_envs(self) -> Self:
        if self.ENV == "local":
            return self
        if self.JWT_SECRET_KEY in PLACEHOLDER_SECRETS:
            raise ValueError(f"JWT_SECRET_KEY must not be a known placeholder when ENV={self.ENV}")
        if len(self.JWT_SECRET_KEY.encode()) < MIN_DEPLOYED_SECRET_BYTES:
            raise ValueError(
                f"JWT_SECRET_KEY must be at least {MIN_DEPLOYED_SECRET_BYTES} bytes "
                f"when ENV={self.ENV}"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
