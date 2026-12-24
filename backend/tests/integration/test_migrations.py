"""Applies Alembic migrations to a scratch database on the local Compose PostgreSQL.

These tests are synchronous on purpose: alembic's async env.py calls asyncio.run(), which
cannot run inside pytest-asyncio's already-running event loop.
"""

import asyncio
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Inspector, inspect, text
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.models import Base

BACKEND_DIR = Path(__file__).resolve().parents[2]
# 127.0.0.1, not localhost: see ADMIN_DATABASE_URL in tests/conftest.py.
ADMIN_URL = "postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/postgres"
JWT_SECRET = "integration-test-only-key"


def _run_admin(statement: str) -> None:
    async def run() -> None:
        engine = create_async_engine(ADMIN_URL, isolation_level="AUTOCOMMIT", poolclass=NullPool)
        async with engine.connect() as conn:
            await conn.execute(text(statement))
        await engine.dispose()

    asyncio.run(run())


def _inspect_database(url: str, fn: Any) -> Any:
    async def run() -> Any:
        engine = create_async_engine(url, poolclass=NullPool)
        async with engine.connect() as conn:
            result = await conn.run_sync(fn)
        await engine.dispose()
        return result

    return asyncio.run(run())


@pytest.fixture
def scratch_database_url(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    name = f"quantis_migration_{uuid.uuid4().hex[:12]}"
    url = make_url(ADMIN_URL).set(database=name).render_as_string(hide_password=False)
    _run_admin(f'CREATE DATABASE "{name}"')
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("JWT_SECRET_KEY", JWT_SECRET)
    get_settings.cache_clear()
    yield url
    get_settings.cache_clear()
    _run_admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture
def alembic_config() -> Config:
    return Config(str(BACKEND_DIR / "alembic.ini"))


def _schema(conn: Connection) -> dict[str, Any]:
    inspector: Inspector = inspect(conn)
    return {
        "tables": set(inspector.get_table_names()),
        "users_indexes": {i["name"]: i for i in inspector.get_indexes("users")},
        "tokens_indexes": {i["name"]: i for i in inspector.get_indexes("refresh_tokens")},
        "tokens_fks": inspector.get_foreign_keys("refresh_tokens"),
        "users_columns": {c["name"]: c for c in inspector.get_columns("users")},
        "tokens_columns": {c["name"]: c for c in inspector.get_columns("refresh_tokens")},
        "version": conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one(),
    }


def test_upgrade_creates_users_and_refresh_tokens(
    scratch_database_url: str, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "0001")

    schema = _inspect_database(scratch_database_url, _schema)

    assert {"users", "refresh_tokens"} <= schema["tables"]
    assert schema["version"] == "0001"
    assert schema["users_indexes"]["ix_users_email"]["unique"] is True
    assert "ix_users_is_demo" in schema["users_indexes"]
    assert schema["tokens_indexes"]["ix_refresh_tokens_token_hash"]["unique"] is True
    assert "ix_refresh_tokens_user_id" in schema["tokens_indexes"]
    [fk] = schema["tokens_fks"]
    assert fk["referred_table"] == "users"
    assert fk["constrained_columns"] == ["user_id"]
    assert fk["options"]["ondelete"] == "CASCADE"
    for column in ("created_at", "updated_at"):
        assert schema["users_columns"][column]["type"].timezone is True
        assert schema["users_columns"][column]["nullable"] is False
    assert schema["tokens_columns"]["revoked_at"]["nullable"] is True
    assert schema["tokens_columns"]["expires_at"]["type"].timezone is True


def test_migration_matches_models(scratch_database_url: str, alembic_config: Config) -> None:
    command.upgrade(alembic_config, "head")

    def diff(conn: Connection) -> list[Any]:
        context = MigrationContext.configure(conn)
        return list(compare_metadata(context, Base.metadata))

    assert _inspect_database(scratch_database_url, diff) == []


def _check_constraints(conn: Connection) -> dict[str, dict[str, str]]:
    inspector: Inspector = inspect(conn)
    return {
        table: {str(c["name"]): c["sqltext"] for c in inspector.get_check_constraints(table)}
        for table in (
            "users",
            "refresh_tokens",
            "audit_jobs",
            "anomalies",
            "transaction_batch_evaluations",
            "flagged_transaction_anomalies",
            "vertex_daily_usage",
        )
    }


def test_migration_check_constraints_match_the_models(
    scratch_database_url: str, alembic_config: Config
) -> None:
    # compare_metadata ignores CHECK constraints, and the test database is built from the
    # models, so compare what PostgreSQL reflects for a migrated DB and a create_all DB.
    command.upgrade(alembic_config, "head")
    migrated = _inspect_database(scratch_database_url, _check_constraints)

    name = f"quantis_models_{uuid.uuid4().hex[:12]}"
    models_url = make_url(ADMIN_URL).set(database=name).render_as_string(hide_password=False)
    _run_admin(f'CREATE DATABASE "{name}"')
    try:

        def create_and_reflect(conn: Connection) -> dict[str, dict[str, str]]:
            Base.metadata.create_all(conn)
            return _check_constraints(conn)

        from_models = _inspect_database(models_url, create_and_reflect)
    finally:
        _run_admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')

    assert len(migrated["audit_jobs"]) == 8
    assert len(migrated["anomalies"]) == 3
    assert len(migrated["transaction_batch_evaluations"]) == 10
    assert len(migrated["flagged_transaction_anomalies"]) == 4
    assert set(migrated["vertex_daily_usage"]) == {"ck_vertex_daily_usage_attempts_non_negative"}
    assert set(migrated["users"]) == {"ck_users_token_version_non_negative"}
    assert migrated == from_models


def _audit_schema(conn: Connection) -> dict[str, Any]:
    inspector: Inspector = inspect(conn)
    return {
        "tables": set(inspector.get_table_names()),
        "jobs_columns": {c["name"]: c for c in inspector.get_columns("audit_jobs")},
        "jobs_indexes": {i["name"]: i for i in inspector.get_indexes("audit_jobs")},
        "jobs_fks": inspector.get_foreign_keys("audit_jobs"),
        "jobs_checks": {c["name"] for c in inspector.get_check_constraints("audit_jobs")},
        "anomaly_columns": {c["name"]: c for c in inspector.get_columns("anomalies")},
        "anomaly_indexes": {i["name"]: i for i in inspector.get_indexes("anomalies")},
        "anomaly_fks": inspector.get_foreign_keys("anomalies"),
        "anomaly_checks": {c["name"] for c in inspector.get_check_constraints("anomalies")},
        "version": conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one(),
    }


def test_upgrade_creates_audit_jobs_and_anomalies(
    scratch_database_url: str, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "0002")

    schema = _inspect_database(scratch_database_url, _audit_schema)

    assert {"audit_jobs", "anomalies"} <= schema["tables"]
    assert schema["version"] == "0002"
    assert {
        "ix_audit_jobs_user_id",
        "ix_audit_jobs_is_sample",
        "ix_audit_jobs_status",
        "ix_audit_jobs_user_created_at",
    } <= set(schema["jobs_indexes"])
    listing = schema["jobs_indexes"]["ix_audit_jobs_user_created_at"]
    assert listing["column_names"] == ["user_id", "created_at"]
    assert listing["column_sorting"] == {"created_at": ("desc",)}
    assert {"ix_anomalies_audit_job_id", "ix_anomalies_job_type_severity"} <= set(
        schema["anomaly_indexes"]
    )
    assert schema["anomaly_indexes"]["ix_anomalies_job_type_severity"]["column_names"] == [
        "audit_job_id",
        "anomaly_type",
        "severity",
    ]
    [job_fk] = schema["jobs_fks"]
    assert (job_fk["referred_table"], job_fk["options"]["ondelete"]) == ("users", "CASCADE")
    [anomaly_fk] = schema["anomaly_fks"]
    assert (anomaly_fk["referred_table"], anomaly_fk["options"]["ondelete"]) == (
        "audit_jobs",
        "CASCADE",
    )
    assert schema["jobs_columns"]["user_id"]["nullable"] is True
    assert schema["jobs_columns"]["file_size_bytes"]["type"].python_type is int
    assert schema["anomaly_columns"]["details"]["type"].__class__.__name__ == "JSONB"
    assert schema["jobs_columns"]["metadata_summary"]["type"].__class__.__name__ == "JSONB"
    assert schema["jobs_columns"]["key_columns"]["type"].__class__.__name__ == "JSONB"
    assert schema["jobs_columns"]["key_columns"]["nullable"] is True
    assert "ck_audit_jobs_sample_ownership" in schema["jobs_checks"]
    assert {"ck_anomalies_anomaly_type", "ck_anomalies_severity"} <= schema["anomaly_checks"]


FEATURE_003_COLUMNS = {"executive_report", "executive_report_generated_at", "export_storage_key"}
FEATURE_003_REVISION = "0003_exec_report_export"
HEAD_REVISION = "0008_ai_language"


def test_upgrade_adds_the_executive_report_and_export_columns(
    scratch_database_url: str, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, FEATURE_003_REVISION)

    schema = _inspect_database(scratch_database_url, _audit_schema)
    columns = schema["jobs_columns"]

    assert schema["version"] == FEATURE_003_REVISION
    assert columns["executive_report"]["type"].__class__.__name__ == "JSONB"
    assert columns["executive_report_generated_at"]["type"].timezone is True
    assert columns["export_storage_key"]["type"].length == 512
    for name in FEATURE_003_COLUMNS:
        assert columns[name]["nullable"] is True, name
        assert columns[name]["default"] is None, name


def test_downgrade_to_0002_drops_only_the_feature_003_columns(
    scratch_database_url: str, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "0002")
    before = _inspect_database(scratch_database_url, _audit_schema)
    command.upgrade(alembic_config, "head")

    command.downgrade(alembic_config, "0002")

    after = _inspect_database(scratch_database_url, _audit_schema)
    assert after["version"] == "0002"
    assert not FEATURE_003_COLUMNS & set(after["jobs_columns"])
    assert set(after["jobs_columns"]) == set(before["jobs_columns"])
    assert set(after["jobs_indexes"]) == set(before["jobs_indexes"])
    assert after["jobs_checks"] == before["jobs_checks"]


def test_downgrade_to_0001_removes_only_the_audit_tables(
    scratch_database_url: str, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "0001")

    def tables_and_version(conn: Connection) -> tuple[set[str], str]:
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        return set(inspect(conn).get_table_names()), version

    remaining, version = _inspect_database(scratch_database_url, tables_and_version)
    assert version == "0001"
    assert {"users", "refresh_tokens"} <= remaining
    assert (
        not {
            "audit_jobs",
            "anomalies",
            "transaction_batch_evaluations",
            "flagged_transaction_anomalies",
        }
        & remaining
    )


def test_downgrade_removes_tables(scratch_database_url: str, alembic_config: Config) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "base")

    def tables(conn: Connection) -> set[str]:
        return set(inspect(conn).get_table_names())

    remaining = _inspect_database(scratch_database_url, tables)
    assert remaining <= {"alembic_version"}


# --- Feature 004 (T006): 0004 creates the transaction batch evaluation tables -------------------

BATCH_TABLES = {"transaction_batch_evaluations", "flagged_transaction_anomalies"}
BATCH_CHECKS = {
    "ck_transaction_batch_evaluations_status",
    "ck_transaction_batch_evaluations_evaluation_mode",
    "ck_transaction_batch_evaluations_risk_tier",
    "ck_transaction_batch_evaluations_total_transactions_bounds",
    "ck_transaction_batch_evaluations_monetary_volume_non_negative",
    "ck_transaction_batch_evaluations_exposure_non_negative",
    "ck_transaction_batch_evaluations_batch_risk_score_bounds",
    "ck_transaction_batch_evaluations_anomaly_count_non_negative",
    "ck_transaction_batch_evaluations_sample_ownership",
    "ck_transaction_batch_evaluations_language",
}
FLAGGED_CHECKS = {
    "ck_flagged_transaction_anomalies_anomaly_category",
    "ck_flagged_transaction_anomalies_severity",
    "ck_flagged_transaction_anomalies_confidence_score_bounds",
    "ck_flagged_transaction_anomalies_row_index_positive",
}


def _batch_schema(conn: Connection) -> dict[str, Any]:
    inspector: Inspector = inspect(conn)
    batches, flagged = "transaction_batch_evaluations", "flagged_transaction_anomalies"
    return {
        "tables": set(inspector.get_table_names()),
        "batch_columns": {c["name"]: c for c in inspector.get_columns(batches)},
        "batch_indexes": {i["name"]: i for i in inspector.get_indexes(batches)},
        "batch_fks": inspector.get_foreign_keys(batches),
        "batch_checks": {c["name"] for c in inspector.get_check_constraints(batches)},
        "batch_pk": inspector.get_pk_constraint(batches),
        "flagged_columns": {c["name"]: c for c in inspector.get_columns(flagged)},
        "flagged_indexes": {i["name"]: i for i in inspector.get_indexes(flagged)},
        "flagged_fks": inspector.get_foreign_keys(flagged),
        "flagged_checks": {c["name"] for c in inspector.get_check_constraints(flagged)},
        "flagged_pk": inspector.get_pk_constraint(flagged),
        "version": conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one(),
    }


def test_upgrade_creates_the_transaction_batch_tables(
    scratch_database_url: str, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "head")

    schema = _inspect_database(scratch_database_url, _batch_schema)

    assert schema["version"] == HEAD_REVISION
    assert schema["tables"] >= BATCH_TABLES
    assert schema["batch_pk"]["name"] == "pk_transaction_batch_evaluations"
    assert schema["flagged_pk"]["name"] == "pk_flagged_transaction_anomalies"
    assert set(schema["batch_indexes"]) == {
        "ix_transaction_batch_evaluations_user_id",
        "ix_transaction_batch_evaluations_is_sample",
        "ix_transaction_batch_evaluations_status",
        "ix_batch_evaluations_user_created_at",
    }
    listing = schema["batch_indexes"]["ix_batch_evaluations_user_created_at"]
    assert listing["column_names"] == ["user_id", "created_at"]
    assert listing["column_sorting"] == {"created_at": ("desc",)}
    assert set(schema["flagged_indexes"]) == {
        "ix_flagged_transaction_anomalies_batch_evaluation_id",
        "ix_flagged_tx_batch_severity",
    }
    assert schema["flagged_indexes"]["ix_flagged_tx_batch_severity"]["column_names"] == [
        "batch_evaluation_id",
        "severity",
        "row_index",
    ]
    assert not any(index["unique"] for index in schema["batch_indexes"].values())
    assert not any(index["unique"] for index in schema["flagged_indexes"].values())
    [batch_fk] = schema["batch_fks"]
    assert (batch_fk["referred_table"], batch_fk["options"]["ondelete"]) == ("users", "CASCADE")
    assert batch_fk["name"] == "fk_transaction_batch_evaluations_user_id_users"
    [flagged_fk] = schema["flagged_fks"]
    assert (flagged_fk["referred_table"], flagged_fk["options"]["ondelete"]) == (
        "transaction_batch_evaluations",
        "CASCADE",
    )
    assert flagged_fk["name"] == "fk_flagged_tx_anomalies_batch_evaluation_id"
    assert schema["batch_checks"] == BATCH_CHECKS
    assert schema["flagged_checks"] == FLAGGED_CHECKS


def test_the_transaction_batch_columns_match_the_data_model(
    scratch_database_url: str, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "head")

    schema = _inspect_database(scratch_database_url, _batch_schema)
    batch, flagged = schema["batch_columns"], schema["flagged_columns"]

    assert {name for name, column in batch.items() if column["nullable"]} == {
        "user_id",
        "storage_key",
        "error_message",
        "completed_at",
    }
    assert not any(column["nullable"] for column in flagged.values())
    for name, length in (
        ("batch_name", 255),
        ("status", 32),
        ("evaluation_mode", 32),
        ("model_name", 128),
        ("currency", 8),
        ("risk_tier", 32),
        ("language", 8),
        ("storage_key", 512),
    ):
        assert batch[name]["type"].length == length, name
    for name, length in (
        ("transaction_id", 128),
        ("anomaly_category", 64),
        ("severity", 16),
        ("counterparty", 255),
        ("transaction_timestamp", 64),
    ):
        assert flagged[name]["type"].length == length, name
    for name in ("total_monetary_volume", "total_anomalous_exposure", "batch_risk_score"):
        assert batch[name]["type"].__class__.__name__ == "DOUBLE_PRECISION", name
    for name in ("confidence_score", "amount"):
        assert flagged[name]["type"].__class__.__name__ == "DOUBLE_PRECISION", name
    assert flagged["audit_flags"]["type"].__class__.__name__ == "JSONB"
    for name in ("created_at", "updated_at", "completed_at"):
        assert batch[name]["type"].timezone is True, name
    assert flagged["created_at"]["type"].timezone is True
    assert "updated_at" not in flagged
    # Server defaults cover inserts that bypass the ORM (the demo sample seed).
    assert {name for name, column in batch.items() if column["default"] is not None} == {
        "is_sample",
        "status",
        "evaluation_mode",
        "is_fallback",
        "model_name",
        "currency",
        "total_monetary_volume",
        "total_anomalous_exposure",
        "batch_risk_score",
        "risk_tier",
        "anomaly_count",
        "summary_narrative",
        "language",
        "created_at",
        "updated_at",
    }
    assert {name for name, column in flagged.items() if column["default"] is not None} == {
        "audit_flags",
        "created_at",
    }
    assert "COMPLETED" in batch["status"]["default"]
    assert "DETERMINISTIC_FALLBACK" in batch["evaluation_mode"]["default"]
    assert "deterministic-fallback-v1" in batch["model_name"]["default"]
    assert batch["is_fallback"]["default"] == "true"
    assert batch["is_sample"]["default"] == "false"


def _server_defaults(conn: Connection) -> dict[str, dict[str, str | None]]:
    inspector: Inspector = inspect(conn)
    return {
        table: {c["name"]: c["default"] for c in inspector.get_columns(table)}
        for table in sorted(BATCH_TABLES)
    }


def test_migration_server_defaults_match_the_batch_models(
    scratch_database_url: str, alembic_config: Config
) -> None:
    # compare_metadata does not compare server defaults; compare a migrated DB with create_all.
    command.upgrade(alembic_config, "head")
    migrated = _inspect_database(scratch_database_url, _server_defaults)

    name = f"quantis_models_{uuid.uuid4().hex[:12]}"
    models_url = make_url(ADMIN_URL).set(database=name).render_as_string(hide_password=False)
    _run_admin(f'CREATE DATABASE "{name}"')
    try:

        def create_and_reflect(conn: Connection) -> dict[str, dict[str, str | None]]:
            Base.metadata.create_all(conn)
            return _server_defaults(conn)

        from_models = _inspect_database(models_url, create_and_reflect)
    finally:
        _run_admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')

    assert migrated == from_models


def test_downgrade_to_0003_drops_only_the_transaction_batch_tables(
    scratch_database_url: str, alembic_config: Config
) -> None:
    def tables_and_indexes(conn: Connection) -> tuple[set[str], set[str], str]:
        inspector: Inspector = inspect(conn)
        tables = set(inspector.get_table_names())
        indexes = {str(index["name"]) for table in tables for index in inspector.get_indexes(table)}
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        return tables, indexes, version

    command.upgrade(alembic_config, FEATURE_003_REVISION)
    before = _inspect_database(scratch_database_url, tables_and_indexes)
    command.upgrade(alembic_config, "head")

    command.downgrade(alembic_config, FEATURE_003_REVISION)

    after = _inspect_database(scratch_database_url, tables_and_indexes)
    assert after == before
    assert after[2] == FEATURE_003_REVISION
    assert not BATCH_TABLES & after[0]


# --- 0005 creates the daily count of Vertex AI attempts (specs/domain.md section 2.10) -----------


def _usage_schema(conn: Connection) -> dict[str, Any]:
    inspector: Inspector = inspect(conn)
    return {
        "columns": {c["name"]: c for c in inspector.get_columns("vertex_daily_usage")},
        "pk": inspector.get_pk_constraint("vertex_daily_usage"),
    }


def test_upgrade_creates_the_daily_vertex_usage_table(
    scratch_database_url: str, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "head")

    schema = _inspect_database(scratch_database_url, _usage_schema)
    columns = schema["columns"]

    assert set(columns) == {"usage_date", "attempts", "created_at", "updated_at"}
    assert schema["pk"]["constrained_columns"] == ["usage_date"]
    assert not any(column["nullable"] for column in columns.values())
    assert columns["usage_date"]["type"].__class__.__name__ == "DATE"
    assert columns["attempts"]["default"] == "0"
    for name in ("created_at", "updated_at"):
        assert columns[name]["type"].timezone is True
        assert columns[name]["default"] == "now()"


# --- Feature 008 (T003): 0006 adds the token version, token families and session ceilings --------

FEATURE_007_REVISION = "0005_vertex_daily_usage"
SESSION_COLUMNS = {"family_id", "session_expires_at"}


def _insert_as_the_previous_revision(url: str) -> None:
    """A user and a refresh token, written without the columns 0006 adds."""

    async def run() -> None:
        row = {"id": uuid.uuid4(), "unique": uuid.uuid4().hex}
        engine = create_async_engine(url, poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO users (id, email, hashed_password, is_demo) "
                    "VALUES (:id, :unique, 'locked', false)"
                ),
                row,
            )
            await conn.execute(
                text(
                    "INSERT INTO refresh_tokens (id, user_id, token_hash, expires_at) "
                    "VALUES (:id, :id, :unique, now())"
                ),
                row,
            )
        await engine.dispose()

    asyncio.run(run())


def test_upgrade_adds_the_session_security_columns(
    scratch_database_url: str, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "0006_session_security")

    schema = _inspect_database(scratch_database_url, _schema)
    version = schema["users_columns"]["token_version"]

    assert schema["version"] == "0006_session_security"
    assert version["type"].__class__.__name__ == "INTEGER"
    assert version["nullable"] is False
    assert version["default"] == "0"
    assert schema["tokens_columns"]["family_id"]["type"].__class__.__name__ == "UUID"
    assert schema["tokens_columns"]["session_expires_at"]["type"].timezone is True
    for name in SESSION_COLUMNS:
        assert schema["tokens_columns"][name]["nullable"] is True, name
    family = schema["tokens_indexes"]["ix_refresh_tokens_family_id"]
    assert (family["column_names"], family["unique"]) == (["family_id"], False)


def test_the_previous_revision_keeps_writing_after_the_session_security_upgrade(
    scratch_database_url: str, alembic_config: Config
) -> None:
    # CD migrates while the old revision serves the traffic: it knows none of the new columns.
    command.upgrade(alembic_config, FEATURE_007_REVISION)
    _insert_as_the_previous_revision(scratch_database_url)
    command.upgrade(alembic_config, "head")
    _insert_as_the_previous_revision(scratch_database_url)

    def rows(conn: Connection) -> list[tuple[Any, ...]]:
        found = conn.execute(
            text(
                "SELECT u.token_version, t.family_id, t.session_expires_at "
                "FROM users u JOIN refresh_tokens t ON t.user_id = u.id"
            )
        )
        return [tuple(row) for row in found]

    assert _inspect_database(scratch_database_url, rows) == [(0, None, None)] * 2


def test_downgrade_to_0005_drops_only_the_session_security_columns(
    scratch_database_url: str, alembic_config: Config
) -> None:
    def names(conn: Connection) -> dict[str, set[str]]:
        schema, checks = _schema(conn), _check_constraints(conn)
        return {
            key: set(schema[key])
            for key in ("users_columns", "users_indexes", "tokens_columns", "tokens_indexes")
        } | {"checks": set(checks["users"]) | set(checks["refresh_tokens"])}

    command.upgrade(alembic_config, FEATURE_007_REVISION)
    before = _inspect_database(scratch_database_url, names)
    command.upgrade(alembic_config, "head")
    upgraded = _inspect_database(scratch_database_url, names)

    command.downgrade(alembic_config, FEATURE_007_REVISION)

    assert upgraded["tokens_columns"] - before["tokens_columns"] == SESSION_COLUMNS
    assert upgraded["users_columns"] - before["users_columns"] == {"token_version"}
    assert _inspect_database(scratch_database_url, names) == before


# --- C3: 0007 records which numbering a job's findings have --------------------------------------

FEATURE_008_REVISION = "0006_session_security"


_INSERT_SAMPLE_JOB = text(
    "INSERT INTO audit_jobs (id, is_sample, filename, file_format, file_size_bytes) "
    "VALUES (:id, true, 'a.csv', 'CSV', 10)"
)
_SET_BASIS = text("UPDATE audit_jobs SET row_index_basis = :basis WHERE id = :id")


def _insert_sample_job(url: str, *, basis: str | None = None) -> None:
    """A shared sample (it needs no user), inserted with only the columns every revision knows."""

    async def run() -> None:
        job_id = uuid.uuid4()
        engine = create_async_engine(url, poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                await conn.execute(_INSERT_SAMPLE_JOB, {"id": job_id})
                if basis is not None:
                    await conn.execute(_SET_BASIS, {"id": job_id, "basis": basis})
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_jobs_of_the_previous_revision_keep_the_old_row_numbering(
    scratch_database_url: str, alembic_config: Config
) -> None:
    # Those stored before the upgrade, and those the old revision still inserts after it.
    command.upgrade(alembic_config, FEATURE_008_REVISION)
    _insert_sample_job(scratch_database_url)
    command.upgrade(alembic_config, "0007_row_index_basis")
    _insert_sample_job(scratch_database_url)

    def bases(conn: Connection) -> list[str]:
        return list(conn.execute(text("SELECT row_index_basis FROM audit_jobs")).scalars())

    assert _inspect_database(scratch_database_url, bases) == ["DATA_ROW"] * 2


def test_the_row_index_basis_is_one_of_two_values(
    scratch_database_url: str, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "0007_row_index_basis")

    _insert_sample_job(scratch_database_url, basis="PHYSICAL")
    with pytest.raises(IntegrityError, match="ck_audit_jobs_row_index_basis"):
        _insert_sample_job(scratch_database_url, basis="SHEET")


def test_downgrade_to_0006_drops_only_the_row_index_basis(
    scratch_database_url: str, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, FEATURE_008_REVISION)
    before = _inspect_database(scratch_database_url, _audit_schema)
    command.upgrade(alembic_config, "0007_row_index_basis")
    upgraded = _inspect_database(scratch_database_url, _audit_schema)

    command.downgrade(alembic_config, FEATURE_008_REVISION)

    after = _inspect_database(scratch_database_url, _audit_schema)
    assert set(upgraded["jobs_columns"]) - set(before["jobs_columns"]) == {"row_index_basis"}
    assert set(after["jobs_columns"]) == set(before["jobs_columns"])
    assert after["jobs_checks"] == before["jobs_checks"]


# --- AI text in the reader's language: 0008 ------------------------------------------------------

_INSERT_SAMPLE_BATCH = text(
    "INSERT INTO transaction_batch_evaluations (id, is_sample, batch_name, total_transactions) "
    "VALUES (:id, true, 'Sample batch', 3)"
)


def _insert_sample_batch(url: str) -> None:
    """A shared sample batch, inserted with only the columns every revision knows."""

    async def run() -> None:
        engine = create_async_engine(url, poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                await conn.execute(_INSERT_SAMPLE_BATCH, {"id": uuid.uuid4()})
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_batches_and_reports_of_the_previous_revision_are_english(
    scratch_database_url: str, alembic_config: Config
) -> None:
    # Those stored before the upgrade, and those the old revision still inserts after it.
    command.upgrade(alembic_config, "0007_row_index_basis")
    _insert_sample_batch(scratch_database_url)
    _insert_sample_job(scratch_database_url)
    command.upgrade(alembic_config, "0008_ai_language")
    _insert_sample_batch(scratch_database_url)
    _insert_sample_job(scratch_database_url)

    def stored(conn: Connection) -> tuple[list[str], list[Any]]:
        languages = conn.execute(text("SELECT language FROM transaction_batch_evaluations"))
        reports = conn.execute(text("SELECT executive_report_pt_br FROM audit_jobs"))
        return list(languages.scalars()), list(reports.scalars())

    assert _inspect_database(scratch_database_url, stored) == (["en"] * 2, [None] * 2)


def test_downgrade_to_0007_drops_only_the_language_columns(
    scratch_database_url: str, alembic_config: Config
) -> None:
    def names(conn: Connection) -> dict[str, set[str]]:
        jobs, batches = _audit_schema(conn), _batch_schema(conn)
        return {
            "jobs": set(jobs["jobs_columns"]),
            "jobs_checks": set(jobs["jobs_checks"]),
            "batches": set(batches["batch_columns"]),
            "batch_checks": set(batches["batch_checks"]),
        }

    command.upgrade(alembic_config, "0007_row_index_basis")
    before = _inspect_database(scratch_database_url, names)
    command.upgrade(alembic_config, "0008_ai_language")
    upgraded = _inspect_database(scratch_database_url, names)

    command.downgrade(alembic_config, "0007_row_index_basis")

    assert upgraded["jobs"] - before["jobs"] == {"executive_report_pt_br"}
    assert upgraded["batches"] - before["batches"] == {"language"}
    assert _inspect_database(scratch_database_url, names) == before
