"""A database error reaches the private logs, so it must not quote the values it was given."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import StatementError

from app.core import database


async def test_a_database_error_does_not_quote_the_bound_values(test_database: str) -> None:
    database.get_engine.cache_clear()
    engine = database.get_engine()
    try:
        assert engine.url.render_as_string(hide_password=False) == test_database
        with pytest.raises(StatementError) as raised:
            async with engine.connect() as connection:
                await connection.execute(
                    text("SELECT * FROM missing_table WHERE email = :email"),
                    {"email": "analyst@quantis.io"},
                )
    finally:
        await engine.dispose()
        database.get_engine.cache_clear()

    assert "missing_table" in str(raised.value)
    assert "analyst@quantis.io" not in str(raised.value)
    assert "hide_parameters=True" in str(raised.value)
