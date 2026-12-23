import contextlib
import json
import logging
from collections.abc import AsyncIterator, Iterator
from typing import Any, Self

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db_session


def build_app(db_session: AsyncSession) -> FastAPI:
    """Fresh app whose DB dependency yields the test's rollback-isolated session."""
    # Imported lazily: app.main builds its module-level `app` on import, which needs the
    # settings environment that tests/conftest.py exports first.
    from app.main import create_app

    app = create_app()

    async def _session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_db_session] = _session
    return app


class SecurityLog(logging.Handler):
    """What the app writes to `app.security`, which does not reach the root logger or `caplog`."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    @property
    def lines(self) -> list[str]:
        return [record.getMessage() for record in self.records]

    @property
    def events(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.lines]

    @classmethod
    @contextlib.contextmanager
    def capture(cls) -> Iterator[Self]:
        logger = logging.getLogger("app.security")
        handler = cls()
        level = logger.level
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        try:
            yield handler
        finally:
            logger.removeHandler(handler)
            logger.setLevel(level)
