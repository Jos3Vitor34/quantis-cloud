"""Service-level tests for refresh rotation and logout (T041).

They exercise `auth_service.refresh_session` and `auth_service.logout_session` directly.

They run against PostgreSQL because rotation is a database concern: single use is enforced by a
row lock, not by Python state. Most tests use the rollback-isolated `db_session`; the concurrency
tests need several real connections, so they commit and clean up after themselves.
"""

import asyncio
import hashlib
import uuid
from collections.abc import AsyncIterator, Awaitable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.core.exceptions import AuthError
from app.core.security import JWT_ALGORITHM, hash_refresh_token
from app.models import RefreshToken, User
from app.schemas.auth import ErrorCode, LogoutRequest, RefreshRequest, TokenResponse
from app.services import auth_service

NOW = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)
LOCKED_HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA"


def claims_of(access_token: str) -> dict[str, Any]:
    """Verified claims of a token minted at the fixed `NOW`, which the real clock has passed."""
    return jwt.decode(
        access_token,
        get_settings().JWT_SECRET_KEY,
        algorithms=[JWT_ALGORITHM],
        options={"verify_exp": False, "verify_iat": False},
    )


def standard_user() -> User:
    return User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@quantis.io",
        hashed_password=LOCKED_HASH,
        is_demo=False,
        created_at=NOW - timedelta(days=1),
        updated_at=NOW - timedelta(days=1),
    )


def demo_user(*, created_at: datetime = NOW) -> User:
    return auth_service.new_demo_user(hashed_password=LOCKED_HASH, now=created_at)


async def persist_session(session: AsyncSession, user: User, *, issued_at: datetime = NOW) -> str:
    """Store `user` with one live refresh token and return the raw token."""
    session.add(user)
    await session.flush()
    raw, row = auth_service.new_refresh_token(user, now=issued_at)
    session.add(row)
    await session.commit()
    return raw


async def refresh(session: AsyncSession, token: str, *, now: datetime = NOW) -> TokenResponse:
    return await auth_service.refresh_session(session, RefreshRequest(refresh_token=token), now=now)


async def logout(session: AsyncSession, token: str, *, now: datetime = NOW) -> None:
    await auth_service.logout_session(session, LogoutRequest(refresh_token=token), now=now)


async def stored_row(session: AsyncSession, token: str) -> RefreshToken:
    row = await session.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == hash_refresh_token(token))
        .execution_options(populate_existing=True)
    )
    assert row is not None
    return row


async def count_tokens(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(RefreshToken)) or 0


async def failure_of(call: Awaitable[object]) -> AuthError:
    with pytest.raises(AuthError) as exc_info:
        await call
    return exc_info.value


# --- rotation ---------------------------------------------------------------------------------


async def test_refresh_issues_a_new_token_pair_for_the_same_user(db_session: AsyncSession) -> None:
    user = standard_user()
    token = await persist_session(db_session, user)

    response = await refresh(db_session, token)

    assert response.token_type == "bearer"
    assert response.expires_in == 900
    assert response.user.id == user.id
    assert response.user.is_demo is False
    assert response.refresh_token != token
    claims = claims_of(response.access_token)
    assert claims["sub"] == str(user.id)
    assert claims["email"] == user.email
    assert claims["is_demo"] is False
    assert claims["exp"] - claims["iat"] == 15 * 60


async def test_refresh_revokes_the_used_token_and_stores_only_the_new_digest(
    db_session: AsyncSession,
) -> None:
    token = await persist_session(db_session, standard_user())

    response = await refresh(db_session, token)

    old = await stored_row(db_session, token)
    new = await stored_row(db_session, response.refresh_token)
    assert old.revoked_at == NOW
    assert new.revoked_at is None
    assert new.user_id == old.user_id
    assert new.token_hash == hashlib.sha256(response.refresh_token.encode()).hexdigest()
    assert new.expires_at == NOW + timedelta(days=7)
    assert await count_tokens(db_session) == 2


async def test_a_rotated_token_cannot_be_replayed(db_session: AsyncSession) -> None:
    token = await persist_session(db_session, standard_user())
    await refresh(db_session, token)

    error = await failure_of(refresh(db_session, token, now=NOW + timedelta(seconds=1)))

    assert error.error_code == ErrorCode.AUTH_TOKEN_REVOKED
    assert error.status_code == 401
    assert await count_tokens(db_session) == 2  # the replay issued nothing


async def test_the_rotated_token_can_be_refreshed_again(db_session: AsyncSession) -> None:
    token = await persist_session(db_session, standard_user())
    first = await refresh(db_session, token)

    second = await refresh(db_session, first.refresh_token, now=NOW + timedelta(minutes=10))

    assert second.refresh_token not in {token, first.refresh_token}


async def test_an_unknown_token_is_invalid(db_session: AsyncSession) -> None:
    await persist_session(db_session, standard_user())

    error = await failure_of(refresh(db_session, "u" * 64))

    assert error.error_code == ErrorCode.AUTH_TOKEN_INVALID
    assert error.status_code == 401


async def test_a_token_is_valid_until_the_instant_it_expires(db_session: AsyncSession) -> None:
    token = await persist_session(db_session, standard_user())
    expires_at = (await stored_row(db_session, token)).expires_at

    just_before = await refresh(db_session, token, now=expires_at - timedelta(seconds=1))

    assert just_before.refresh_token != token


async def test_an_expired_token_is_rejected_and_left_untouched(db_session: AsyncSession) -> None:
    token = await persist_session(db_session, standard_user())
    expires_at = (await stored_row(db_session, token)).expires_at

    error = await failure_of(refresh(db_session, token, now=expires_at))

    assert error.error_code == ErrorCode.AUTH_TOKEN_EXPIRED
    assert error.status_code == 401
    assert (await stored_row(db_session, token)).revoked_at is None
    assert await count_tokens(db_session) == 1


async def test_a_failed_refresh_leaves_the_session_usable(db_session: AsyncSession) -> None:
    token = await persist_session(db_session, standard_user())
    await failure_of(refresh(db_session, "u" * 64))

    response = await refresh(db_session, token)

    assert response.refresh_token != token


# --- demo sessions ----------------------------------------------------------------------------


async def test_a_demo_refresh_stays_inside_the_one_hour_session(db_session: AsyncSession) -> None:
    user = demo_user(created_at=NOW)
    token = await persist_session(db_session, user)
    later = NOW + timedelta(minutes=50)

    response = await refresh(db_session, token, now=later)

    assert response.user.is_demo is True
    assert response.expires_in == 600  # clamped to the 10 minutes left
    assert claims_of(response.access_token)["is_demo"] is True
    new = await stored_row(db_session, response.refresh_token)
    assert new.expires_at == user.created_at + timedelta(hours=1)


async def test_a_demo_session_cannot_be_refreshed_after_one_hour(db_session: AsyncSession) -> None:
    user = demo_user(created_at=NOW)
    token = await persist_session(db_session, user)
    # The row itself would still be valid: the user's clock is what ends the session.
    (await stored_row(db_session, token)).expires_at = NOW + timedelta(days=7)
    await db_session.commit()

    error = await failure_of(refresh(db_session, token, now=NOW + timedelta(hours=1)))

    assert error.error_code == ErrorCode.AUTH_DEMO_SESSION_EXPIRED
    assert error.status_code == 401
    assert (await stored_row(db_session, token)).revoked_at is None
    assert await count_tokens(db_session) == 1


async def test_a_demo_refresh_is_still_allowed_one_second_before_the_cutoff(
    db_session: AsyncSession,
) -> None:
    token = await persist_session(db_session, demo_user(created_at=NOW))

    response = await refresh(db_session, token, now=NOW + timedelta(hours=1, seconds=-1))

    assert response.expires_in == 1


# --- logout -----------------------------------------------------------------------------------


async def test_logout_revokes_the_refresh_token(db_session: AsyncSession) -> None:
    token = await persist_session(db_session, standard_user())

    await logout(db_session, token)

    assert (await stored_row(db_session, token)).revoked_at == NOW


async def test_a_logged_out_token_cannot_be_refreshed(db_session: AsyncSession) -> None:
    token = await persist_session(db_session, standard_user())
    await logout(db_session, token)

    error = await failure_of(refresh(db_session, token, now=NOW + timedelta(seconds=1)))

    assert error.error_code == ErrorCode.AUTH_TOKEN_REVOKED
    assert await count_tokens(db_session) == 1


async def test_logout_with_an_unknown_token_is_invalid(db_session: AsyncSession) -> None:
    error = await failure_of(logout(db_session, "u" * 64))

    assert error.error_code == ErrorCode.AUTH_TOKEN_INVALID
    assert error.status_code == 401


async def test_logging_out_twice_succeeds_and_keeps_the_first_revocation_time(
    db_session: AsyncSession,
) -> None:
    token = await persist_session(db_session, standard_user())
    await logout(db_session, token)

    await logout(db_session, token, now=NOW + timedelta(minutes=5))

    assert (await stored_row(db_session, token)).revoked_at == NOW


async def test_logout_ends_only_the_session_it_names(db_session: AsyncSession) -> None:
    user = standard_user()
    first = await persist_session(db_session, user)
    other_token, other_row = auth_service.new_refresh_token(user, now=NOW)
    db_session.add(other_row)
    await db_session.commit()

    await logout(db_session, first)

    assert (await stored_row(db_session, other_token)).revoked_at is None
    assert (await refresh(db_session, other_token)).user.id == user.id


async def test_a_demo_session_can_log_out(db_session: AsyncSession) -> None:
    token = await persist_session(db_session, demo_user(created_at=NOW))

    await logout(db_session, token)

    assert (await stored_row(db_session, token)).revoked_at == NOW


# --- concurrent replay (single use under race) ------------------------------------------------


@dataclass
class CommittedDb:
    """Real, independently committing connections to the test database."""

    factory: async_sessionmaker[AsyncSession]
    user_ids: list[uuid.UUID] = field(default_factory=list)

    async def add_user_with_token(self, user: User) -> str:
        # Issued on the real clock, which the races also use: a token issued at the fixed `NOW`
        # expired 7 days later (2026-11-06 12:00 UTC), so every racer would see it as expired.
        async with self.factory() as session:
            token = await persist_session(session, user, issued_at=datetime.now(UTC))
        self.user_ids.append(user.id)
        return token


@pytest.fixture
async def committed_db(test_database: str) -> AsyncIterator[CommittedDb]:
    engine = create_async_engine(test_database, poolclass=NullPool)
    db = CommittedDb(async_sessionmaker(engine, expire_on_commit=False))
    try:
        yield db
    finally:
        async with db.factory() as cleanup:
            # refresh_tokens rows go with their user (ON DELETE CASCADE).
            await cleanup.execute(delete(User).where(User.id.in_(db.user_ids)))
            await cleanup.commit()
        await engine.dispose()


async def tokens_of(db: CommittedDb, user: User) -> list[RefreshToken]:
    async with db.factory() as session:
        rows = await session.scalars(select(RefreshToken).where(RefreshToken.user_id == user.id))
        return list(rows)


async def attempt(
    db: CommittedDb,
    token: str,
    operation: str,
    *,
    now: datetime,
) -> TokenResponse | AuthError | None:
    """One request: its own session, as the endpoint dependency would give it."""
    async with db.factory() as session:
        try:
            if operation == "refresh":
                return await refresh(session, token, now=now)
            await logout(session, token, now=now)
        except AuthError as exc:
            return exc
    return None


@pytest.mark.parametrize("racers", [2, 8])
async def test_concurrent_refreshes_of_one_token_succeed_exactly_once(
    racers: int, committed_db: CommittedDb
) -> None:
    user = standard_user()
    token = await committed_db.add_user_with_token(user)
    now = datetime.now(UTC)

    outcomes = await asyncio.gather(
        *(attempt(committed_db, token, "refresh", now=now) for _ in range(racers))
    )

    winners = [o for o in outcomes if isinstance(o, TokenResponse)]
    losers = [o for o in outcomes if isinstance(o, AuthError)]
    assert len(winners) == 1
    assert [e.error_code for e in losers] == [ErrorCode.AUTH_TOKEN_REVOKED] * (racers - 1)
    rows = await tokens_of(committed_db, user)
    assert len(rows) == 2  # the original, now revoked, and exactly one successor
    assert sum(row.revoked_at is None for row in rows) == 1


@pytest.mark.parametrize("racers", [2, 8])
async def test_simultaneous_logouts_of_one_token_all_succeed_and_revoke_it_once(
    racers: int, committed_db: CommittedDb
) -> None:
    user = standard_user()
    token = await committed_db.add_user_with_token(user)
    start = datetime.now(UTC)
    times = [start + timedelta(seconds=n) for n in range(racers)]

    outcomes = await asyncio.gather(
        *(attempt(committed_db, token, "logout", now=at) for at in times)
    )

    assert outcomes == [None] * racers  # idempotent: no racer sees an error
    (row,) = await tokens_of(committed_db, user)
    assert row.revoked_at in times  # exactly one racer's timestamp won and was kept


async def test_a_refresh_racing_a_logout_of_the_same_token_is_serialized(
    committed_db: CommittedDb,
) -> None:
    user = standard_user()
    token = await committed_db.add_user_with_token(user)
    now = datetime.now(UTC)

    refreshed, _ = await asyncio.gather(
        attempt(committed_db, token, "refresh", now=now),
        attempt(committed_db, token, "logout", now=now),
    )

    rows = {row.token_hash: row for row in await tokens_of(committed_db, user)}
    original = rows[hash_refresh_token(token)]
    assert original.revoked_at is not None  # whichever ran first, the token is spent
    if isinstance(refreshed, TokenResponse):
        assert len(rows) == 2  # refresh won the lock; logout then saw an already-revoked token
    else:
        assert len(rows) == 1  # logout won the lock; refresh was refused
        assert isinstance(refreshed, AuthError)
        assert refreshed.error_code == ErrorCode.AUTH_TOKEN_REVOKED
