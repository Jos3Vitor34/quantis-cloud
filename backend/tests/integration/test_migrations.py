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
        for table in ("users", "refresh_tokens", "audit_jobs", "anomalies")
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

    assert len(migrated["audit_jobs"]) == 7
    assert len(migrated["anomalies"]) == 3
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
HEAD_REVISION = "0003_exec_report_export"


def test_upgrade_adds_the_executive_report_and_export_columns(
    scratch_database_url: str, alembic_config: Config
) -> None:
    command.upgrade(alembic_config, "head")

    schema = _inspect_database(scratch_database_url, _audit_schema)
    columns = schema["jobs_columns"]

    assert schema["version"] == HEAD_REVISION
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
    assert not {"audit_jobs", "anomalies"} & remaining


def test_downgrade_removes_tables(scratch_database_url: str, alembic_config: Config) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "base")

    def tables(conn: Connection) -> set[str]:
        return set(inspect(conn).get_table_names())

    remaining = _inspect_database(scratch_database_url, tables)
    assert not {"users", "refresh_tokens", "audit_jobs", "anomalies"} & remaining
