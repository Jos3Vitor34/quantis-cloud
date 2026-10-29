from collections.abc import AsyncIterator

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
