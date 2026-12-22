"""The daily count of Vertex AI attempts (`specs/domain.md` section 2.10).

At most `VERTEX_DAILY_ATTEMPT_LIMIT` attempts are reserved per UTC day, across every connection. A
reservation that cannot be made is refused, so a broken database never means unlimited spending.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.models import VertexDailyUsage
from app.services import vertex_usage_service
from app.services.vertex_usage_service import reserve_vertex_attempt, vertex_permit

NOON = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
TODAY = NOON.date()


def at(moment: datetime) -> Callable[[], datetime]:
    return lambda: moment


def limited_to(limit: int) -> Settings:
    return get_settings().model_copy(update={"VERTEX_DAILY_ATTEMPT_LIMIT": limit})


async def attempts_on(session: AsyncSession, day: date) -> int | None:
    count: int | None = await session.scalar(
        select(VertexDailyUsage.attempts).where(VertexDailyUsage.usage_date == day)
    )
    return count


async def test_the_limit_is_the_last_attempt_allowed(db_session: AsyncSession) -> None:
    answers = [await reserve_vertex_attempt(3, now=at(NOON)) for _ in range(5)]

    assert answers == [True, True, True, False, False]
    # A refusal is not an attempt.
    assert await attempts_on(db_session, TODAY) == 3


async def test_the_count_starts_again_on_the_next_utc_day(db_session: AsyncSession) -> None:
    last_second = datetime(2026, 12, 22, 23, 59, 59, tzinfo=UTC)
    midnight = datetime(2026, 12, 23, 0, 0, tzinfo=UTC)

    assert await reserve_vertex_attempt(1, now=at(last_second)) is True
    assert await reserve_vertex_attempt(1, now=at(last_second)) is False
    assert await reserve_vertex_attempt(1, now=at(midnight)) is True
    assert await attempts_on(db_session, date(2026, 12, 23)) == 1


async def test_the_row_shows_the_first_and_the_latest_attempt(db_session: AsyncSession) -> None:
    later = NOON.replace(hour=18)

    await reserve_vertex_attempt(5, now=at(NOON))
    await reserve_vertex_attempt(5, now=at(later))

    usage = (await db_session.scalars(select(VertexDailyUsage))).one()
    assert (usage.created_at, usage.updated_at) == (NOON, later)


async def test_a_limit_of_zero_refuses_without_a_query(monkeypatch: pytest.MonkeyPatch) -> None:
    # The INSERT branch of the statement would ignore the limit on the first attempt of a day.
    def no_database() -> Any:
        raise AssertionError("the database must not be asked")

    monkeypatch.setattr(vertex_usage_service, "get_sessionmaker", no_database)

    assert await reserve_vertex_attempt(0, now=at(NOON)) is False


@pytest.mark.parametrize("limit", [1, 3])
async def test_connections_racing_for_the_first_row_never_pass_the_limit(
    limit: int,
    committed_db: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(vertex_usage_service, "get_sessionmaker", lambda: committed_db)

    answers = await asyncio.gather(*(reserve_vertex_attempt(limit, now=at(NOON)) for _ in range(8)))

    assert sum(answers) == limit
    async with committed_db() as session:
        assert await attempts_on(session, TODAY) == limit


async def test_a_reservation_is_committed_before_the_permit_answers(
    committed_db: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    # An open transaction would hold the day's row for the length of the call to the model.
    monkeypatch.setattr(vertex_usage_service, "get_sessionmaker", lambda: committed_db)
    permit = vertex_permit(limited_to(2))

    assert await asyncio.to_thread(permit) is True

    async with committed_db() as session:
        row = await session.scalar(select(VertexDailyUsage).with_for_update(nowait=True))
        assert row is not None and row.attempts == 1


async def test_the_ceiling_is_logged_with_its_day_and_limit(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=vertex_usage_service.__name__):
        await reserve_vertex_attempt(1, now=at(NOON))
        assert caplog.messages == []
        await reserve_vertex_attempt(1, now=at(NOON))

    [message] = caplog.messages
    assert "ceiling" in message and "2026-12-22" in message and "1" in message


async def test_a_database_error_refuses_the_attempt(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> Any:
        raise ConnectionRefusedError("database is down")

    monkeypatch.setattr(vertex_usage_service, "get_sessionmaker", broken)
    permit = vertex_permit(limited_to(30))

    with caplog.at_level(logging.WARNING, logger=vertex_usage_service.__name__):
        assert await asyncio.to_thread(permit) is False

    # Told apart from a reached ceiling: this one needs an operator.
    [message] = caplog.messages
    assert "ceiling" not in message and "could not be reserved" in message


async def test_a_slow_database_refuses_the_attempt_in_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cancelled = asyncio.Event()

    async def never(*_args: Any, **_kwargs: Any) -> bool:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return True

    monkeypatch.setattr(vertex_usage_service, "reserve_vertex_attempt", never)
    permit = vertex_permit(limited_to(30), timeout=0.05)

    started = time.monotonic()
    assert await asyncio.to_thread(permit) is False
    assert time.monotonic() - started < 5
    await asyncio.wait_for(cancelled.wait(), timeout=5)


@pytest.mark.filterwarnings("error")
def test_a_closed_event_loop_refuses_the_attempt() -> None:
    async def make() -> Callable[[], bool]:
        return vertex_permit(limited_to(30))

    permit = asyncio.run(make())

    assert permit() is False
