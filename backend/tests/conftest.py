"""Shared pytest fixtures.

Strategy (agy ruling, T008/T019): DB-backed tests run against the local Docker Compose
PostgreSQL 16 (`docker compose up -d postgres`), in a dedicated `quantis_test` database that
is created once per run. Each test gets its own NullPool engine (no cross-event-loop pooled
connections) and an outer transaction that is always rolled back, so service code may call
`commit()` freely without leaking rows between tests.

Races need several real connections instead: `committed_db` opens sessions that really commit, and
empties every table afterwards.
"""

import asyncio
import os
import secrets
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.models import Base
from tests.utils import build_app

# 127.0.0.1, not localhost: Compose publishes Postgres on IPv4 loopback only, and on Windows a
# connect to `localhost` tries ::1 first and waits ~2 s before falling back to IPv4.
ADMIN_DATABASE_URL = "postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/postgres"
# Dropped and created by every run: two runs at the same time need a suffix each.
TEST_DATABASE_NAME = "quantis_test" + os.environ.get("TEST_DATABASE_SUFFIX", "")
TEST_DATABASE_URL = f"postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/{TEST_DATABASE_NAME}"
TEST_JWT_SECRET = secrets.token_urlsafe(48)

# `app.main` builds its module-level `app` at import time, which needs valid settings.
# Test modules import it during collection, before any fixture runs.
os.environ["ENV"] = "local"
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["JWT_SECRET_KEY"] = TEST_JWT_SECRET


async def _recreate_test_database() -> None:
    admin = create_async_engine(
        ADMIN_DATABASE_URL, isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    async with admin.connect() as conn:
        await conn.execute(text(f'DROP DATABASE IF EXISTS "{TEST_DATABASE_NAME}" WITH (FORCE)'))
        await conn.execute(text(f'CREATE DATABASE "{TEST_DATABASE_NAME}"'))
    await admin.dispose()

    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()


async def _drop_test_database() -> None:
    admin = create_async_engine(
        ADMIN_DATABASE_URL, isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    async with admin.connect() as conn:
        await conn.execute(text(f'DROP DATABASE IF EXISTS "{TEST_DATABASE_NAME}" WITH (FORCE)'))
    await admin.dispose()


@pytest.fixture(autouse=True)
def app_settings_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Point app settings at the test database without requiring it to exist."""
    monkeypatch.setenv("ENV", "local")
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(scope="session")
def test_database() -> Iterator[str]:
    asyncio.run(_recreate_test_database())
    yield TEST_DATABASE_URL
    asyncio.run(_drop_test_database())


@pytest.fixture
async def db_session(
    test_database: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(test_database, poolclass=NullPool)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        # The background audit worker opens its own sessions (research.md section 1). Bind them
        # to this connection too, so they see the test's rows and are rolled back with them.
        worker_sessions = async_sessionmaker(
            bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        monkeypatch.setattr("app.services.audit_service.get_sessionmaker", lambda: worker_sessions)
        monkeypatch.setattr(
            "app.services.batch_anomaly_service.get_sessionmaker", lambda: worker_sessions
        )
        monkeypatch.setattr(
            "app.services.vertex_usage_service.get_sessionmaker", lambda: worker_sessions
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()
    await engine.dispose()


@pytest.fixture
async def committed_db(test_database: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Real, independently committing sessions on the test database, one connection each.

    It has no pool, so it only suits preparing and inspecting rows, or racing service calls. For
    the app's own pool see `live_app` in `test_concurrency.py`.
    """
    engine = create_async_engine(test_database, poolclass=NullPool)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        async with engine.begin() as connection:
            tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
            await connection.execute(text(f"TRUNCATE {tables}"))
        await engine.dispose()


@pytest.fixture
def app(db_session: AsyncSession) -> FastAPI:
    return build_app(db_session)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client
