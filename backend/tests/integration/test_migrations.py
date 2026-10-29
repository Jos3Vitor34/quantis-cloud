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
ADMIN_URL = "postgresql+asyncpg://quantis:quantis@localhost:5432/postgres"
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
    command.upgrade(alembic_config, "head")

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


def test_downgrade_removes_tables(scratch_database_url: str, alembic_config: Config) -> None:
    command.upgrade(alembic_config, "head")
    command.downgrade(alembic_config, "base")

    def tables(conn: Connection) -> set[str]:
        return set(inspect(conn).get_table_names())

    remaining = _inspect_database(scratch_database_url, tables)
    assert "users" not in remaining
    assert "refresh_tokens" not in remaining
