from collections.abc import Iterator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core import database
from app.core.config import get_settings

LOCAL_DB_URL = "postgresql+asyncpg://quantis:quantis@127.0.0.1:5432/quantis"


@pytest.fixture(autouse=True)
def configured_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("DATABASE_URL", LOCAL_DB_URL)
    monkeypatch.setenv("JWT_SECRET_KEY", "unit-test-only-key")
    get_settings.cache_clear()
    database.get_engine.cache_clear()
    database.get_sessionmaker.cache_clear()
    yield
    get_settings.cache_clear()
    database.get_engine.cache_clear()
    database.get_sessionmaker.cache_clear()


def test_engine_is_async_and_uses_configured_url() -> None:
    engine = database.get_engine()

    assert isinstance(engine, AsyncEngine)
    assert engine.url.render_as_string(hide_password=False) == LOCAL_DB_URL


def test_engine_is_created_once() -> None:
    assert database.get_engine() is database.get_engine()


def test_sessionmaker_does_not_expire_on_commit() -> None:
    session = database.get_sessionmaker()()

    assert isinstance(session, AsyncSession)
    assert session.sync_session.expire_on_commit is False


async def test_get_db_session_yields_session_and_closes_it() -> None:
    generator = database.get_db_session()

    session = await anext(generator)
    assert isinstance(session, AsyncSession)
    assert session.in_transaction() is False

    with pytest.raises(StopAsyncIteration):
        await anext(generator)
