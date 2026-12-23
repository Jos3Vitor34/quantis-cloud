import re
import secrets
import tempfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings

LOCAL_DB_URL = "postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/quantis"
STRONG_SECRET = secrets.token_urlsafe(48)

SETTINGS_ENV_VARS = (
    "ENV",
    "DATABASE_URL",
    "JWT_SECRET_KEY",
    "ACCESS_TOKEN_EXPIRE_MINUTES",
    "REFRESH_TOKEN_EXPIRE_DAYS",
    "DEMO_SESSION_TTL_MINUTES",
    "DEMO_RATE_LIMIT_PER_HOUR",
    "REGISTER_RATE_LIMIT_PER_HOUR",
    "LOGIN_RATE_LIMIT_PER_MINUTE",
    "REFRESH_RATE_LIMIT_PER_HOUR",
    "LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW",
    "LOGIN_ACCOUNT_RATE_LIMIT_WINDOW_SECONDS",
    "MAX_SESSION_LIFETIME_DAYS",
    "PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR",
    "PASSWORD_OP_TIMEOUT_SECONDS",
    "CORS_ORIGINS",
    "K_SERVICE",
    "LOCAL_UPLOAD_DIR",
    "MAX_UPLOAD_BYTES_STANDARD",
    "MAX_UPLOAD_BYTES_DEMO",
    "MAX_ROWS_STANDARD",
    "MAX_ROWS_DEMO",
    "MAX_COLUMNS_STANDARD",
    "MAX_COLUMNS_DEMO",
    "MAX_XLSX_UNCOMPRESSED_BYTES",
    "MAX_PERSISTED_ANOMALIES_PER_JOB",
    "AUDIT_UPLOAD_RATE_LIMIT_PER_HOUR",
    "AUDIT_WORKER_CONCURRENCY",
    "AUDIT_REPORT_RATE_LIMIT_PER_HOUR",
    "AUDIT_EXPORT_RATE_LIMIT_PER_HOUR",
    "VERTEX_AI_ENABLED",
    "GCP_PROJECT_ID",
    "GCP_LOCATION",
    "VERTEX_MODEL_NAME",
    "VERTEX_TIMEOUT_SECONDS",
    "VERTEX_MAX_RETRIES",
    "GCS_UPLOAD_BUCKET",
    "GCS_SIGNED_URL_EXPIRE_SECONDS",
    "CLOUD_TASKS_QUEUE_PATH",
    "CLOUD_TASKS_HANDLER_URL",
    "CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL",
    "CLOUD_TASKS_OIDC_AUDIENCE",
    "CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS",
    "BATCH_EVALUATION_RATE_LIMIT_PER_HOUR",
    "STALE_AUDIT_JOB_TIMEOUT_MINUTES",
    "STALE_BATCH_EVALUATION_TIMEOUT_MINUTES",
    "DEMO_USER_RETENTION_HOURS",
    "REFRESH_TOKEN_RETENTION_DAYS",
    "LOCAL_STORAGE_RETENTION_HOURS",
    "STANDARD_DATA_RETENTION_DAYS",
    "MAX_AUDIT_JOBS_PER_USER",
    "MAX_BATCH_EVALUATIONS_PER_USER",
    "MAX_STANDARD_AUDIT_JOBS_TOTAL",
    "MAX_STANDARD_BATCH_EVALUATIONS_TOTAL",
    "SYNC_BATCH_SLOT_TIMEOUT_SECONDS",
    "TRUSTED_PROXY_HOPS",
    "VERTEX_DAILY_ATTEMPT_LIMIT",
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
    assert settings.REGISTER_RATE_LIMIT_PER_HOUR == 10
    assert settings.LOGIN_RATE_LIMIT_PER_MINUTE == 10
    assert settings.REFRESH_RATE_LIMIT_PER_HOUR == 60
    assert env_example_values()["REFRESH_RATE_LIMIT_PER_HOUR"] == "60"
    assert settings.PASSWORD_OP_TIMEOUT_SECONDS == 2.0
    assert settings.CORS_ORIGINS == ["http://localhost:5173"]


def test_an_account_takes_ten_failed_logins_per_fifteen_minutes() -> None:
    settings = make_settings()

    assert settings.LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW == 10
    assert settings.LOGIN_ACCOUNT_RATE_LIMIT_WINDOW_SECONDS == 900
    documented = env_example_values()
    assert documented["LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW"] == "10"
    assert documented["LOGIN_ACCOUNT_RATE_LIMIT_WINDOW_SECONDS"] == "900"


# --- Feature 008: session lifetime and password changes (T001) ---------------------------------


def test_a_session_lasts_thirty_days_and_a_network_changes_five_passwords_an_hour() -> None:
    settings = make_settings()

    assert settings.MAX_SESSION_LIFETIME_DAYS == 30
    assert settings.PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR == 5
    documented = env_example_values()
    assert documented["MAX_SESSION_LIFETIME_DAYS"] == "30"
    assert documented["PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR"] == "5"


@pytest.mark.parametrize(
    "name", ["MAX_SESSION_LIFETIME_DAYS", "PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR"]
)
@pytest.mark.parametrize("value", [0, -1])
def test_feature_008_settings_must_be_positive(name: str, value: int) -> None:
    with pytest.raises(ValidationError, match=name):
        make_settings(**{name: value})


def test_a_session_may_not_end_before_its_first_refresh_token() -> None:
    message = "MAX_SESSION_LIFETIME_DAYS must not be less than REFRESH_TOKEN_EXPIRE_DAYS"

    with pytest.raises(ValidationError, match=message):
        make_settings(MAX_SESSION_LIFETIME_DAYS=6, REFRESH_TOKEN_EXPIRE_DAYS=7)


def test_a_session_may_last_exactly_as_long_as_one_refresh_token() -> None:
    settings = make_settings(MAX_SESSION_LIFETIME_DAYS=7, REFRESH_TOKEN_EXPIRE_DAYS=7)

    assert settings.MAX_SESSION_LIFETIME_DAYS == 7


# --- Feature 002: spreadsheet ingestion & audit worker (T005) --------------------------------

AUDIT_LIMIT_SETTINGS = (
    "MAX_UPLOAD_BYTES_STANDARD",
    "MAX_UPLOAD_BYTES_DEMO",
    "MAX_ROWS_STANDARD",
    "MAX_ROWS_DEMO",
    "MAX_COLUMNS_STANDARD",
    "MAX_COLUMNS_DEMO",
    "MAX_XLSX_UNCOMPRESSED_BYTES",
    "MAX_PERSISTED_ANOMALIES_PER_JOB",
    "AUDIT_UPLOAD_RATE_LIMIT_PER_HOUR",
    "AUDIT_WORKER_CONCURRENCY",
)


def test_audit_defaults_match_spec() -> None:
    settings = make_settings()

    assert settings.MAX_UPLOAD_BYTES_STANDARD == 26_214_400
    assert settings.MAX_UPLOAD_BYTES_DEMO == 5_242_880
    assert settings.MAX_ROWS_STANDARD == 100_000
    assert settings.MAX_ROWS_DEMO == 25_000
    assert settings.MAX_XLSX_UNCOMPRESSED_BYTES == 262_144_000
    assert settings.MAX_PERSISTED_ANOMALIES_PER_JOB == 1_000
    assert settings.AUDIT_UPLOAD_RATE_LIMIT_PER_HOUR == 20
    assert settings.AUDIT_WORKER_CONCURRENCY == 1


def test_local_upload_dir_defaults_to_uploads_under_the_os_temp_dir() -> None:
    # /tmp/uploads on Linux containers; the OS temp dir on a Windows host.
    assert Path(tempfile.gettempdir()) / "uploads" == make_settings().LOCAL_UPLOAD_DIR


def test_local_upload_dir_is_read_from_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("LOCAL_UPLOAD_DIR", str(tmp_path))

    assert tmp_path == make_settings().LOCAL_UPLOAD_DIR


@pytest.mark.parametrize("name", AUDIT_LIMIT_SETTINGS)
@pytest.mark.parametrize("value", [0, -1])
def test_audit_limits_must_be_positive(name: str, value: int) -> None:
    with pytest.raises(ValidationError, match=name):
        make_settings(**{name: value})


def test_demo_upload_cap_cannot_exceed_the_standard_cap() -> None:
    with pytest.raises(ValidationError, match="MAX_UPLOAD_BYTES_DEMO"):
        make_settings(MAX_UPLOAD_BYTES_STANDARD=1_000, MAX_UPLOAD_BYTES_DEMO=1_001)


def test_demo_row_cap_cannot_exceed_the_standard_cap() -> None:
    with pytest.raises(ValidationError, match="MAX_ROWS_DEMO"):
        make_settings(MAX_ROWS_STANDARD=1_000, MAX_ROWS_DEMO=1_001)


# --- Post-Phase 4 rulings (T029a): column caps and one worker slot per instance ---------------


def test_column_caps_default_to_100_standard_and_50_demo() -> None:
    settings = make_settings()

    assert settings.MAX_COLUMNS_STANDARD == 100
    assert settings.MAX_COLUMNS_DEMO == 50


def test_demo_column_cap_cannot_exceed_the_standard_cap() -> None:
    with pytest.raises(ValidationError, match="MAX_COLUMNS_DEMO"):
        make_settings(MAX_COLUMNS_STANDARD=10, MAX_COLUMNS_DEMO=11)


def test_demo_column_cap_may_equal_the_standard_cap() -> None:
    settings = make_settings(MAX_COLUMNS_STANDARD=10, MAX_COLUMNS_DEMO=10)

    assert settings.MAX_COLUMNS_DEMO == settings.MAX_COLUMNS_STANDARD == 10


def env_example_values() -> dict[str, str]:
    example = Path(__file__).resolve().parents[3] / ".env.example"
    return {
        name.strip(): value.strip()
        for line in example.read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.lstrip().startswith("#")
        for name, value in [line.split("=", 1)]
    }


def test_env_example_matches_the_column_caps_and_worker_concurrency_defaults() -> None:
    values = env_example_values()

    assert values["MAX_COLUMNS_STANDARD"] == "100"
    assert values["MAX_COLUMNS_DEMO"] == "50"
    assert values["AUDIT_WORKER_CONCURRENCY"] == "1"


# --- Feature 003: executive reports, Vertex AI, GCS exports and Cloud Tasks (T002/T003) ------

FEATURE_003_DEFAULTS: dict[str, object] = {
    "AUDIT_REPORT_RATE_LIMIT_PER_HOUR": 10,
    "VERTEX_AI_ENABLED": False,
    "GCP_PROJECT_ID": "",
    "GCP_LOCATION": "global",
    "VERTEX_MODEL_NAME": "gemini-4-hydrogen",
    "VERTEX_TIMEOUT_SECONDS": 35.0,
    "VERTEX_MAX_RETRIES": 3,
    "GCS_UPLOAD_BUCKET": "",
    "GCS_SIGNED_URL_EXPIRE_SECONDS": 60,
    "AUDIT_EXPORT_RATE_LIMIT_PER_HOUR": 10,
    "CLOUD_TASKS_QUEUE_PATH": "",
    "CLOUD_TASKS_HANDLER_URL": "",
    "CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL": "",
    "CLOUD_TASKS_OIDC_AUDIENCE": "",
}


def test_the_daily_vertex_limit_is_30_and_may_be_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    # specs/domain.md section 2.10. Zero is a switch: the model is never called.
    assert make_settings().VERTEX_DAILY_ATTEMPT_LIMIT == 30
    assert env_example_values()["VERTEX_DAILY_ATTEMPT_LIMIT"] == "30"

    monkeypatch.setenv("VERTEX_DAILY_ATTEMPT_LIMIT", "0")
    assert make_settings().VERTEX_DAILY_ATTEMPT_LIMIT == 0

    with pytest.raises(ValidationError, match="VERTEX_DAILY_ATTEMPT_LIMIT"):
        make_settings(VERTEX_DAILY_ATTEMPT_LIMIT=-1)


def test_feature_003_defaults_match_spec() -> None:
    settings = make_settings()

    actual = {name: getattr(settings, name) for name in FEATURE_003_DEFAULTS}

    assert actual == FEATURE_003_DEFAULTS
    assert type(settings.VERTEX_AI_ENABLED) is bool
    assert type(settings.VERTEX_TIMEOUT_SECONDS) is float


def test_feature_003_values_are_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VERTEX_AI_ENABLED", "true")
    monkeypatch.setenv("GCP_PROJECT_ID", "quantis-prod")
    monkeypatch.setenv("VERTEX_TIMEOUT_SECONDS", "7.5")
    monkeypatch.setenv("CLOUD_TASKS_QUEUE_PATH", "projects/p/locations/us-central1/queues/q")

    settings = make_settings()

    assert settings.VERTEX_AI_ENABLED is True
    assert settings.GCP_PROJECT_ID == "quantis-prod"
    assert settings.VERTEX_TIMEOUT_SECONDS == 7.5
    assert settings.CLOUD_TASKS_QUEUE_PATH == "projects/p/locations/us-central1/queues/q"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("AUDIT_REPORT_RATE_LIMIT_PER_HOUR", 0),
        ("AUDIT_REPORT_RATE_LIMIT_PER_HOUR", -1),
        ("VERTEX_TIMEOUT_SECONDS", 0),
        ("VERTEX_TIMEOUT_SECONDS", -0.5),
        ("VERTEX_MAX_RETRIES", 0),
        ("VERTEX_MAX_RETRIES", 11),
        ("GCS_SIGNED_URL_EXPIRE_SECONDS", 0),
        ("GCS_SIGNED_URL_EXPIRE_SECONDS", 3601),
    ],
)
def test_feature_003_numeric_settings_are_bounded(name: str, value: float) -> None:
    with pytest.raises(ValidationError, match=name):
        make_settings(**{name: value})


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("VERTEX_MAX_RETRIES", 1),
        ("VERTEX_MAX_RETRIES", 10),
        ("GCS_SIGNED_URL_EXPIRE_SECONDS", 1),
        ("GCS_SIGNED_URL_EXPIRE_SECONDS", 3600),
    ],
)
def test_feature_003_numeric_settings_accept_their_bounds(name: str, value: int) -> None:
    assert getattr(make_settings(**{name: value}), name) == value


def test_env_example_matches_the_feature_003_defaults() -> None:
    values = env_example_values()

    documented = {name: values.get(name) for name in FEATURE_003_DEFAULTS}

    assert documented == {
        name: str(value).lower() if isinstance(value, bool) else str(value)
        for name, value in FEATURE_003_DEFAULTS.items()
    }


# --- Feature 004: transaction batch evaluation rate limit (T002/T003) -------------------------


def test_batch_evaluation_rate_limit_defaults_to_ten_per_hour() -> None:
    assert make_settings().BATCH_EVALUATION_RATE_LIMIT_PER_HOUR == 10


def test_batch_evaluation_rate_limit_is_read_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BATCH_EVALUATION_RATE_LIMIT_PER_HOUR", "3")

    assert make_settings().BATCH_EVALUATION_RATE_LIMIT_PER_HOUR == 3


@pytest.mark.parametrize("value", [0, -1])
def test_batch_evaluation_rate_limit_must_be_positive(value: int) -> None:
    with pytest.raises(ValidationError, match="BATCH_EVALUATION_RATE_LIMIT_PER_HOUR"):
        make_settings(BATCH_EVALUATION_RATE_LIMIT_PER_HOUR=value)


def test_env_example_matches_the_batch_evaluation_rate_limit_default() -> None:
    assert env_example_values()["BATCH_EVALUATION_RATE_LIMIT_PER_HOUR"] == "10"


# --- Feature 005: maintenance sweep windows and the sync batch slot timeout (T001) -----------

FEATURE_005_DEFAULTS: dict[str, object] = {
    "STALE_AUDIT_JOB_TIMEOUT_MINUTES": 30,
    "STALE_BATCH_EVALUATION_TIMEOUT_MINUTES": 15,
    "DEMO_USER_RETENTION_HOURS": 2,
    "REFRESH_TOKEN_RETENTION_DAYS": 7,
    "LOCAL_STORAGE_RETENTION_HOURS": 24,
    "STANDARD_DATA_RETENTION_DAYS": 30,
    "MAX_AUDIT_JOBS_PER_USER": 25,
    "MAX_BATCH_EVALUATIONS_PER_USER": 25,
    "MAX_STANDARD_AUDIT_JOBS_TOTAL": 200,
    "MAX_STANDARD_BATCH_EVALUATIONS_TOTAL": 200,
    "SYNC_BATCH_SLOT_TIMEOUT_SECONDS": 15.0,
}


def test_feature_005_defaults_match_spec() -> None:
    settings = make_settings()

    actual = {name: getattr(settings, name) for name in FEATURE_005_DEFAULTS}

    assert actual == FEATURE_005_DEFAULTS
    assert type(settings.SYNC_BATCH_SLOT_TIMEOUT_SECONDS) is float
    for name in FEATURE_005_DEFAULTS:
        if name != "SYNC_BATCH_SLOT_TIMEOUT_SECONDS":
            assert type(getattr(settings, name)) is int, name


def test_feature_005_values_are_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STALE_AUDIT_JOB_TIMEOUT_MINUTES", "45")
    monkeypatch.setenv("STALE_BATCH_EVALUATION_TIMEOUT_MINUTES", "20")
    monkeypatch.setenv("DEMO_USER_RETENTION_HOURS", "3")
    monkeypatch.setenv("REFRESH_TOKEN_RETENTION_DAYS", "14")
    monkeypatch.setenv("LOCAL_STORAGE_RETENTION_HOURS", "48")
    monkeypatch.setenv("SYNC_BATCH_SLOT_TIMEOUT_SECONDS", "2.5")

    settings = make_settings()

    assert settings.STALE_AUDIT_JOB_TIMEOUT_MINUTES == 45
    assert settings.STALE_BATCH_EVALUATION_TIMEOUT_MINUTES == 20
    assert settings.DEMO_USER_RETENTION_HOURS == 3
    assert settings.REFRESH_TOKEN_RETENTION_DAYS == 14
    assert settings.LOCAL_STORAGE_RETENTION_HOURS == 48
    assert settings.SYNC_BATCH_SLOT_TIMEOUT_SECONDS == 2.5


@pytest.mark.parametrize("name", list(FEATURE_005_DEFAULTS))
@pytest.mark.parametrize("value", [0, -1])
def test_feature_005_settings_must_be_strictly_positive(name: str, value: int) -> None:
    with pytest.raises(ValidationError, match=name):
        make_settings(**{name: value})


def test_sync_batch_slot_timeout_accepts_a_fraction_of_a_second() -> None:
    assert (
        make_settings(SYNC_BATCH_SLOT_TIMEOUT_SECONDS=0.01).SYNC_BATCH_SLOT_TIMEOUT_SECONDS == 0.01
    )


def test_env_example_matches_the_feature_005_defaults() -> None:
    values = env_example_values()

    documented = {name: values.get(name) for name in FEATURE_005_DEFAULTS}

    assert documented == {name: str(value) for name, value in FEATURE_005_DEFAULTS.items()}


@pytest.mark.parametrize("catalog", ["en.ts", "ptBR.ts"])
def test_the_sign_up_copy_states_the_retention_defaults(catalog: str) -> None:
    path = Path(__file__).resolve().parents[3] / "frontend" / "src" / "i18n" / catalog
    copy = re.search(r'^ {4}retention:\s+"([^"]+)"', path.read_text(encoding="utf-8"), re.MULTILINE)

    assert copy is not None
    settings = make_settings()
    assert [int(number) for number in re.findall(r"\d+", copy[1])] == [
        settings.MAX_AUDIT_JOBS_PER_USER,
        settings.MAX_BATCH_EVALUATIONS_PER_USER,
        settings.STANDARD_DATA_RETENTION_DAYS,
    ]


# --- Polish P1: trusted proxy hops for the client IP -----------------------------------------


def test_trusted_proxy_hops_defaults_to_one() -> None:
    assert make_settings().TRUSTED_PROXY_HOPS == 1


@pytest.mark.parametrize("value", [0, 11])
def test_trusted_proxy_hops_must_be_between_one_and_ten(value: int) -> None:
    with pytest.raises(ValidationError, match="TRUSTED_PROXY_HOPS"):
        make_settings(TRUSTED_PROXY_HOPS=value)


def test_env_example_matches_the_trusted_proxy_hops_default() -> None:
    assert env_example_values()["TRUSTED_PROXY_HOPS"] == "1"


def test_env_example_database_url_uses_ipv4_loopback() -> None:
    assert "@127.0.0.1:5432/" in env_example_values()["DATABASE_URL"]


def test_values_are_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", LOCAL_DB_URL)
    monkeypatch.setenv("JWT_SECRET_KEY", STRONG_SECRET)
    monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "5")
    monkeypatch.setenv("CORS_ORIGINS", '["https://app.example.com","http://localhost:5173"]')

    settings = Settings(_env_file=None)

    assert settings.ACCESS_TOKEN_EXPIRE_MINUTES == 5
    assert settings.CORS_ORIGINS == ["https://app.example.com", "http://localhost:5173"]


@pytest.mark.parametrize(
    "name",
    [
        "REGISTER_RATE_LIMIT_PER_HOUR",
        "LOGIN_RATE_LIMIT_PER_MINUTE",
        "LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW",
        "LOGIN_ACCOUNT_RATE_LIMIT_WINDOW_SECONDS",
        "PASSWORD_OP_TIMEOUT_SECONDS",
    ],
)
@pytest.mark.parametrize("value", [0, -1])
def test_rate_limits_and_password_timeout_must_be_positive(name: str, value: int) -> None:
    with pytest.raises(ValidationError, match=name):
        make_settings(**{name: value})


def test_jwt_secret_key_is_required() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DATABASE_URL=LOCAL_DB_URL)


def test_unknown_env_value_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(ENV="development")


def test_staging_is_an_accepted_env() -> None:
    assert make_settings(ENV="staging").ENV == "staging"


HARDENED_ENVS = ["staging", "production"]


@pytest.mark.parametrize("env", HARDENED_ENVS)
@pytest.mark.parametrize(
    "placeholder",
    [
        "replace-me-with-a-generated-secret",
        "local-dev-only-secret-not-for-production-use-0123456789",
    ],
)
def test_hardened_envs_reject_placeholder_secret(env: str, placeholder: str) -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        make_settings(ENV=env, JWT_SECRET_KEY=placeholder)


@pytest.mark.parametrize("env", HARDENED_ENVS)
def test_hardened_envs_reject_secret_shorter_than_32_bytes(env: str) -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        make_settings(ENV=env, JWT_SECRET_KEY="x" * 31)


@pytest.mark.parametrize("env", HARDENED_ENVS)
def test_hardened_envs_count_secret_length_in_bytes(env: str) -> None:
    # 16 two-byte characters = 32 bytes. A length check on characters (16 < 32) would reject
    # this, so acceptance proves the guard counts bytes.
    secret = "é" * 16
    assert len(secret) < 32 <= len(secret.encode())

    settings = make_settings(ENV=env, JWT_SECRET_KEY=secret)

    assert secret == settings.JWT_SECRET_KEY


@pytest.mark.parametrize("env", HARDENED_ENVS)
def test_hardened_envs_accept_strong_secret(env: str) -> None:
    settings = make_settings(ENV=env)

    assert settings.JWT_SECRET_KEY == STRONG_SECRET


def test_error_message_names_the_offending_env() -> None:
    with pytest.raises(ValidationError, match="ENV=staging"):
        make_settings(ENV="staging", JWT_SECRET_KEY="x" * 31)


def test_cloud_run_with_env_local_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("K_SERVICE", "quantis-api")

    with pytest.raises(ValidationError, match="K_SERVICE"):
        make_settings(ENV="local")


def test_cloud_run_with_default_env_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    # The motivating case: a deploy that forgets ENV falls back to the "local" default.
    monkeypatch.setenv("K_SERVICE", "quantis-api")

    with pytest.raises(ValidationError, match="K_SERVICE"):
        make_settings()


@pytest.mark.parametrize("env", HARDENED_ENVS)
def test_cloud_run_is_allowed_with_a_hardened_env(
    env: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("K_SERVICE", "quantis-api")

    assert env == make_settings(ENV=env).ENV


def test_empty_k_service_is_not_treated_as_cloud_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("K_SERVICE", "")

    assert make_settings(ENV="local").ENV == "local"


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


# --- Feature 006: the Cloud Tasks dispatch deadline (T007) -----------------------------------


def test_cloud_tasks_dispatch_deadline_defaults_to_600_seconds() -> None:
    deadline = make_settings().CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS

    assert (deadline, type(deadline)) == (600, int)


def test_cloud_tasks_dispatch_deadline_is_read_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS", "900")

    assert make_settings().CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS == 900


@pytest.mark.parametrize("value", [15, 1800])
def test_cloud_tasks_dispatch_deadline_accepts_cloud_tasks_bounds(value: int) -> None:
    settings = make_settings(CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS=value)

    assert value == settings.CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS


@pytest.mark.parametrize("value", [14, 0, -1, 1801])
def test_cloud_tasks_dispatch_deadline_outside_cloud_tasks_bounds_is_rejected(value: int) -> None:
    with pytest.raises(ValidationError, match="CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS"):
        make_settings(CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS=value)


def test_env_example_matches_the_cloud_tasks_dispatch_deadline_default() -> None:
    assert env_example_values()["CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS"] == "600"


# --- Audit hardening: secrets stay out of repr, .env.example stays complete -----------------


def test_repr_never_leaks_the_database_url_or_signing_key() -> None:
    settings = make_settings(DATABASE_URL="postgresql+asyncpg://u:hunter2@db/quantis")

    rendered = f"{settings!r} {settings}"

    assert "hunter2" not in rendered
    assert STRONG_SECRET not in rendered


def test_env_example_documents_every_setting() -> None:
    example = Path(__file__).resolve().parents[3] / ".env.example"
    documented = {
        line.split("=", 1)[0].strip()
        for line in example.read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    }

    assert set(Settings.model_fields) <= documented


def test_env_example_lists_staging_as_an_allowed_env() -> None:
    example = Path(__file__).resolve().parents[3] / ".env.example"

    assert "local | staging | production" in example.read_text(encoding="utf-8")
