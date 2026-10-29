"""Guards the isolation guarantees that every other DB-backed test relies on.

The two `test_*_isolation_*` tests are order-dependent by design: the first commits a row,
the second (collected right after it) proves the row did not survive.
"""

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RefreshToken, User


def _user(email: str) -> User:
    return User(email=email, hashed_password="$argon2id$placeholder")


async def _count(session: AsyncSession, model: type[User] | type[RefreshToken]) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


async def test_session_persists_and_loads_a_user(db_session: AsyncSession) -> None:
    user = _user("fixture@quantis.io")
    db_session.add(user)
    await db_session.commit()

    loaded = (await db_session.execute(select(User).where(User.id == user.id))).scalar_one()

    assert loaded.email == "fixture@quantis.io"
    assert loaded.is_demo is False
    assert loaded.created_at.tzinfo is not None


async def test_commit_inside_a_test_still_rolls_back_isolation_part_1(
    db_session: AsyncSession,
) -> None:
    db_session.add(_user("leaky@quantis.io"))
    await db_session.commit()

    assert await _count(db_session, User) == 1


async def test_commit_inside_a_test_still_rolls_back_isolation_part_2(
    db_session: AsyncSession,
) -> None:
    assert await _count(db_session, User) == 0


async def test_session_survives_an_integrity_error_after_rollback(
    db_session: AsyncSession,
) -> None:
    db_session.add(_user("dupe@quantis.io"))
    await db_session.commit()
    db_session.add(_user("dupe@quantis.io"))

    try:
        await db_session.commit()
    except IntegrityError:
        await db_session.rollback()

    assert await _count(db_session, User) == 1


async def test_deleting_a_user_cascades_to_refresh_tokens(db_session: AsyncSession) -> None:
    user = _user("cascade@quantis.io")
    db_session.add(user)
    await db_session.flush()
    db_session.add(
        RefreshToken(
            user_id=user.id,
            token_hash="a" * 64,
            expires_at=user.created_at,
        )
    )
    await db_session.commit()

    await db_session.delete(user)
    await db_session.commit()

    assert await _count(db_session, RefreshToken) == 0
