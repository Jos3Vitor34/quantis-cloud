"""The project's daily ceiling on Vertex AI attempts (specs/domain.md section 2.10).

Per-IP limits bound one visitor; this bounds the bill. The count lives in PostgreSQL because it
must hold across Cloud Run instances and survive them scaling to zero. Everything here fails
closed: an attempt that cannot be counted is not made.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime

from sqlalchemy.dialects.postgresql import insert

from app.core.config import Settings
from app.core.database import get_sessionmaker
from app.models import VertexDailyUsage
from app.models.base import utcnow

logger = logging.getLogger(__name__)

RESERVATION_TIMEOUT_SECONDS = 5.0


async def reserve_vertex_attempt(limit: int, *, now: Callable[[], datetime] = utcnow) -> bool:
    """Count one attempt against today's `limit`; False if the ceiling is already reached.

    One statement decides, so two instances cannot both take the last attempt. It commits on its
    own session, so the day's row is not locked while the model answers.
    """
    moment = now()
    today = moment.date()
    # Checked here because the statement's WHERE guards only its UPDATE branch: the first attempt
    # of a day is a plain INSERT, which a limit of 0 would not stop.
    attempts: int | None = None
    if limit > 0:
        statement = insert(VertexDailyUsage).values(
            usage_date=today, attempts=1, created_at=moment, updated_at=moment
        )
        async with get_sessionmaker()() as session:
            attempts = await session.scalar(
                statement.on_conflict_do_update(
                    index_elements=[VertexDailyUsage.usage_date],
                    set_={"attempts": VertexDailyUsage.attempts + 1, "updated_at": moment},
                    where=VertexDailyUsage.attempts < limit,
                ).returning(VertexDailyUsage.attempts)
            )
            await session.commit()
    if attempts is None:
        logger.warning("Vertex AI daily ceiling reached: limit %d on %s (UTC)", limit, today)
        return False
    return True


def vertex_permit(
    settings: Settings, *, timeout: float = RESERVATION_TIMEOUT_SECONDS
) -> Callable[[], bool]:
    """A blocking `permit()` for an advisor in a worker thread. Call this on the event loop.

    The advisors are synchronous and the database is not, so `permit` runs the reservation on the
    loop that created it and waits. Never call `permit` on that loop: it would wait for itself.
    """
    loop = asyncio.get_running_loop()

    def permit() -> bool:
        reservation = reserve_vertex_attempt(settings.VERTEX_DAILY_ATTEMPT_LIMIT)
        try:
            future = asyncio.run_coroutine_threadsafe(reservation, loop)
        except RuntimeError as exc:  # the loop is closed: the instance is shutting down
            reservation.close()
            logger.warning("A Vertex AI attempt could not be reserved: %r", exc)
            return False
        try:
            return future.result(timeout=timeout)
        except Exception as exc:
            future.cancel()
            logger.warning("A Vertex AI attempt could not be reserved: %r", exc)
            return False

    return permit
