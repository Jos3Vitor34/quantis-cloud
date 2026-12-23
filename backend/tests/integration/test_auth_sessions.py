"""Service-level tests for refresh rotation, logout (T041) and session security (feature 008).

They exercise `auth_service` directly, below the endpoints.

They run against PostgreSQL because rotation is a database concern: single use is enforced by a
row lock, not by Python state. Most tests use the rollback-isolated `db_session`; the concurrency
tests need several real connections, so they commit and clean up after themselves.
"""

import asyncio
import hashlib
import threading
import uuid
from collections.abc import Awaitable
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.security import (
    JWT_ALGORITHM,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models import RefreshToken, User
from app.schemas.auth import (
    ChangePasswordRequest,
    ErrorCode,
    LogoutRequest,
    RefreshRequest,
    TokenResponse,
    UserLoginRequest,
)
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


async def failure_of(call: Awaitable[object]) -> AppError:
    with pytest.raises(AppError) as exc_info:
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


# --- feature 008: the end of a session ----------------------------------------------------------

SESSION_END = NOW + timedelta(days=30)


async def forget_the_session(session: AsyncSession, token: str) -> None:
    """Make the row look like one from before migration 0006."""
    row = await stored_row(session, token)
    row.family_id = None
    row.session_expires_at = None
    row.created_at = NOW
    await session.commit()


async def test_every_renewal_keeps_the_family_and_the_end_of_the_session(
    db_session: AsyncSession,
) -> None:
    token = await persist_session(db_session, standard_user())
    family = (await stored_row(db_session, token)).family_id
    assert family is not None

    for day in (6, 12, 18):
        token = (await refresh(db_session, token, now=NOW + timedelta(days=day))).refresh_token
        row = await stored_row(db_session, token)
        assert (row.family_id, row.session_expires_at) == (family, SESSION_END)
        assert row.expires_at == NOW + timedelta(days=day + 7)


async def test_a_session_renewed_all_the_time_still_ends_after_thirty_days(
    db_session: AsyncSession,
) -> None:
    token = await persist_session(db_session, standard_user())
    for day in (6, 12, 18, 24):
        token = (await refresh(db_session, token, now=NOW + timedelta(days=day))).refresh_token

    last = await refresh(db_session, token, now=SESSION_END - timedelta(minutes=5))
    error = await failure_of(refresh(db_session, last.refresh_token, now=SESSION_END))

    assert last.expires_in == 300
    assert (await stored_row(db_session, last.refresh_token)).expires_at == SESSION_END
    assert error.error_code == ErrorCode.AUTH_TOKEN_EXPIRED
    assert error.status_code == 401


@pytest.mark.parametrize("legacy", [False, True], ids=["stored", "legacy"])
async def test_a_session_past_its_end_is_refused_and_left_untouched(
    legacy: bool, db_session: AsyncSession
) -> None:
    user = standard_user()
    token = await persist_session(db_session, user)
    if legacy:
        await forget_the_session(db_session, token)
    # The token itself would still be valid: the session is what is over.
    (await stored_row(db_session, token)).expires_at = SESSION_END + timedelta(days=7)
    await db_session.commit()

    just_before = SESSION_END - timedelta(seconds=1)
    error = await failure_of(refresh(db_session, token, now=SESSION_END))

    assert error.error_code == ErrorCode.AUTH_TOKEN_EXPIRED
    assert error.log_user_id == user.id
    assert (await stored_row(db_session, token)).revoked_at is None
    assert await count_tokens(db_session) == 1
    assert (await refresh(db_session, token, now=just_before)).expires_in == 1


async def test_a_token_from_before_the_migration_gets_a_family_and_an_end_when_renewed(
    db_session: AsyncSession,
) -> None:
    token = await persist_session(db_session, standard_user())
    await forget_the_session(db_session, token)

    renewed = await refresh(db_session, token, now=NOW + timedelta(days=3))

    row = await stored_row(db_session, renewed.refresh_token)
    assert row.family_id is not None
    assert row.session_expires_at == SESSION_END  # counted from the old row, not from today


async def test_a_new_sign_in_after_the_session_ended_starts_another(
    db_session: AsyncSession,
) -> None:
    user = standard_user()
    token = await persist_session(db_session, user)
    _, row = auth_service.new_refresh_token(user, now=SESSION_END)

    assert row.session_expires_at == SESSION_END + timedelta(days=30)
    assert row.family_id != (await stored_row(db_session, token)).family_id


# --- feature 008: replaying a spent token -------------------------------------------------------


async def test_a_replay_ends_the_session_the_token_belonged_to(db_session: AsyncSession) -> None:
    stolen = await persist_session(db_session, standard_user())
    second = await refresh(db_session, stolen)
    third = await refresh(db_session, second.refresh_token, now=NOW + timedelta(minutes=1))
    replayed_at = NOW + timedelta(minutes=2)

    error = await failure_of(refresh(db_session, stolen, now=replayed_at))
    # What a request does after an error. The revocation must already be committed.
    await db_session.rollback()

    assert isinstance(error, auth_service.RefreshTokenReplayError)
    assert error.error_code == ErrorCode.AUTH_TOKEN_REVOKED
    assert error.family_revoked is True
    assert (await stored_row(db_session, third.refresh_token)).revoked_at == replayed_at
    # Earlier revocations keep their time.
    assert (await stored_row(db_session, stolen)).revoked_at == NOW
    refused = await failure_of(refresh(db_session, third.refresh_token, now=replayed_at))
    assert refused.error_code == ErrorCode.AUTH_TOKEN_REVOKED


async def test_a_replay_leaves_the_other_sessions_of_the_user_alone(
    db_session: AsyncSession,
) -> None:
    user = standard_user()
    stolen = await persist_session(db_session, user)
    await refresh(db_session, stolen)
    phone, phone_row = auth_service.new_refresh_token(user, now=NOW)
    db_session.add(phone_row)
    await db_session.commit()
    stranger = await persist_session(db_session, standard_user())

    await failure_of(refresh(db_session, stolen))

    for token in (phone, stranger):
        assert (await stored_row(db_session, token)).revoked_at is None
        await refresh(db_session, token)


async def test_a_replay_with_nothing_left_to_revoke_says_so(db_session: AsyncSession) -> None:
    token = await persist_session(db_session, standard_user())
    await logout(db_session, token)

    error = await failure_of(refresh(db_session, token))

    assert isinstance(error, auth_service.RefreshTokenReplayError)
    assert error.family_revoked is False


async def test_replaying_a_token_without_a_family_touches_no_other_token(
    db_session: AsyncSession,
) -> None:
    old = await persist_session(db_session, standard_user())
    unrelated = await persist_session(db_session, standard_user())
    for token in (old, unrelated):
        await forget_the_session(db_session, token)
    await logout(db_session, old)

    error = await failure_of(refresh(db_session, old))

    assert error.error_code == ErrorCode.AUTH_TOKEN_REVOKED
    assert (await stored_row(db_session, unrelated)).revoked_at is None


async def test_a_replay_ends_a_demo_session_too(db_session: AsyncSession) -> None:
    stolen = await persist_session(db_session, demo_user(created_at=NOW))
    renewed = await refresh(db_session, stolen)

    await failure_of(refresh(db_session, stolen))

    assert (await stored_row(db_session, renewed.refresh_token)).revoked_at == NOW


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


CommittedDb = async_sessionmaker[AsyncSession]


async def add_user_with_token(db: CommittedDb, user: User) -> str:
    # Issued on the real clock, which the races also use: a token issued at the fixed `NOW`
    # expired 7 days later (2026-11-06 12:00 UTC), so every racer would see it as expired.
    async with db() as session:
        return await persist_session(session, user, issued_at=datetime.now(UTC))


async def tokens_of(db: CommittedDb, user: User) -> list[RefreshToken]:
    async with db() as session:
        rows = await session.scalars(select(RefreshToken).where(RefreshToken.user_id == user.id))
        return list(rows)


async def attempt(
    db: CommittedDb,
    token: str,
    operation: str,
    *,
    now: datetime,
) -> TokenResponse | AppError | None:
    """One request: its own session, as the endpoint dependency would give it."""
    async with db() as session:
        try:
            if operation == "refresh":
                return await refresh(session, token, now=now)
            await logout(session, token, now=now)
        except AppError as exc:
            return exc
    return None


@pytest.mark.parametrize("racers", [2, 8])
async def test_concurrent_refreshes_of_one_token_succeed_exactly_once(
    racers: int, committed_db: CommittedDb
) -> None:
    user = standard_user()
    token = await add_user_with_token(committed_db, user)
    now = datetime.now(UTC)

    outcomes = await asyncio.gather(
        *(attempt(committed_db, token, "refresh", now=now) for _ in range(racers))
    )

    winners = [o for o in outcomes if isinstance(o, TokenResponse)]
    losers = [o for o in outcomes if isinstance(o, AppError)]
    assert len(winners) == 1
    assert [e.error_code for e in losers] == [ErrorCode.AUTH_TOKEN_REVOKED] * (racers - 1)
    rows = await tokens_of(committed_db, user)
    assert len(rows) == 2  # the original and exactly one successor
    # To the server a second use is a replay, however close to the first, so it ends the session.
    assert [row for row in rows if row.revoked_at is None] == []


@pytest.mark.parametrize("racers", [2, 8])
async def test_simultaneous_logouts_of_one_token_all_succeed_and_revoke_it_once(
    racers: int, committed_db: CommittedDb
) -> None:
    user = standard_user()
    token = await add_user_with_token(committed_db, user)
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
    token = await add_user_with_token(committed_db, user)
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
        assert isinstance(refreshed, AppError)
        assert refreshed.error_code == ErrorCode.AUTH_TOKEN_REVOKED


# --- feature 008: revocations racing a request that issues tokens -------------------------------


class HeldCommit:
    """Stops a request right before its commit, with its locks held, until `release()`."""

    def __init__(self, session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
        self._commit = session.commit
        self._reached = asyncio.Event()
        self._released = asyncio.Event()
        monkeypatch.setattr(session, "commit", self)

    async def __call__(self) -> None:
        self._reached.set()
        await asyncio.wait_for(self._released.wait(), 10)
        await self._commit()

    async def reached(self) -> None:
        await asyncio.wait_for(self._reached.wait(), 10)

    def release(self) -> None:
        self._released.set()


async def a_query_waits_for_a_lock(db: CommittedDb) -> None:
    """Returns once another connection is queued behind a row lock."""
    waiting = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    async with asyncio.timeout(10), db() as session:
        while not await session.scalar(waiting):
            await session.rollback()  # the view is frozen within a transaction
            await asyncio.sleep(0.01)


async def test_a_replay_also_ends_the_token_a_renewal_in_flight_is_issuing(
    committed_db: CommittedDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = standard_user()
    stolen = await add_user_with_token(committed_db, user)
    now = datetime.now(UTC)
    async with committed_db() as session:
        second = await refresh(session, stolen, now=now)

    async with committed_db() as renewing:
        held = HeldCommit(renewing, monkeypatch)
        renewal = asyncio.create_task(refresh(renewing, second.refresh_token, now=now))
        await held.reached()
        replay = asyncio.create_task(attempt(committed_db, stolen, "refresh", now=now))
        await a_query_waits_for_a_lock(committed_db)
        held.release()
        await renewal
        outcome = await replay

    assert isinstance(outcome, auth_service.RefreshTokenReplayError)
    assert outcome.family_revoked is True
    rows = await tokens_of(committed_db, user)
    assert len(rows) == 3
    assert [row for row in rows if row.revoked_at is None] == []


async def test_signing_out_everywhere_also_ends_the_token_a_renewal_in_flight_is_issuing(
    committed_db: CommittedDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Without a common lock order this is a deadlock: the renewal holds its token and needs the
    # user for the new row, the sign-out holds the user and needs the token.
    user = standard_user()
    token = await add_user_with_token(committed_db, user)

    async with committed_db() as renewing, committed_db() as leaving:
        held = HeldCommit(renewing, monkeypatch)
        renewal = asyncio.create_task(refresh(renewing, token, now=datetime.now(UTC)))
        await held.reached()
        sign_out = asyncio.create_task(auth_service.logout_all_sessions(leaving, user.id))
        await a_query_waits_for_a_lock(committed_db)
        held.release()
        response = await renewal
        await sign_out

    rows = await tokens_of(committed_db, user)
    assert len(rows) == 2
    assert [row for row in rows if row.revoked_at is None] == []
    assert claims_of(response.access_token)["ver"] == 0  # the version that has just ended
    async with committed_db() as session:
        stored = await session.get(User, user.id)
    assert stored is not None
    assert stored.token_version == 1


async def test_a_renewal_that_waited_for_a_sign_out_everywhere_is_refused(
    committed_db: CommittedDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = standard_user()
    token = await add_user_with_token(committed_db, user)

    async with committed_db() as leaving:
        held = HeldCommit(leaving, monkeypatch)
        sign_out = asyncio.create_task(auth_service.logout_all_sessions(leaving, user.id))
        await held.reached()
        renewal = asyncio.create_task(
            attempt(committed_db, token, "refresh", now=datetime.now(UTC))
        )
        await a_query_waits_for_a_lock(committed_db)
        held.release()
        await sign_out
        outcome = await renewal

    assert isinstance(outcome, AppError)
    assert outcome.error_code == ErrorCode.AUTH_TOKEN_REVOKED
    assert len(await tokens_of(committed_db, user)) == 1


async def test_simultaneous_sign_outs_everywhere_each_raise_the_version(
    committed_db: CommittedDb,
) -> None:
    user = standard_user()
    await add_user_with_token(committed_db, user)

    async def sign_out() -> None:
        async with committed_db() as session:
            await auth_service.logout_all_sessions(session, user.id)

    await asyncio.gather(*(sign_out() for _ in range(5)))

    async with committed_db() as session:
        stored = await session.get(User, user.id)
    assert stored is not None
    assert stored.token_version == 5


# --- feature 008: password changes racing other requests ----------------------------------------

OLD_PASSWORD = "Passw0rd1"
NEW_PASSWORD = "R0tatedPassword"


async def add_registered_user(db: CommittedDb) -> User:
    user = standard_user()
    user.hashed_password = hash_password(OLD_PASSWORD)
    async with db() as session:
        session.add(user)
        await session.commit()
    return user


async def sign_in(session: AsyncSession, user: User) -> TokenResponse:
    credentials = UserLoginRequest(email=user.email, password=OLD_PASSWORD)
    return await auth_service.authenticate_user(session, credentials)


async def change_password(
    session: AsyncSession, user_id: uuid.UUID, *, new: str = NEW_PASSWORD
) -> TokenResponse:
    """One request: the user is loaded first, as `get_current_user` does."""
    user = await session.get(User, user_id)
    assert user is not None
    body = ChangePasswordRequest(current_password=OLD_PASSWORD, new_password=new)
    return await auth_service.change_password(session, user, body)


async def live_tokens_of(db: CommittedDb, user: User) -> list[str]:
    return [row.token_hash for row in await tokens_of(db, user) if row.revoked_at is None]


async def test_a_password_change_also_ends_a_sign_in_that_is_about_to_commit(
    committed_db: CommittedDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = await add_registered_user(committed_db)

    async with committed_db() as signing_in, committed_db() as changing:
        held = HeldCommit(signing_in, monkeypatch)
        intruder = asyncio.create_task(sign_in(signing_in, user))
        await held.reached()
        change = asyncio.create_task(change_password(changing, user.id))
        await a_query_waits_for_a_lock(committed_db)
        held.release()
        await intruder
        fresh = await change

    assert await live_tokens_of(committed_db, user) == [hash_refresh_token(fresh.refresh_token)]


async def test_a_sign_in_that_checked_the_old_password_before_the_change_is_refused(
    committed_db: CommittedDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = await add_registered_user(committed_db)
    checked, resume = threading.Event(), threading.Event()

    def held_verification(password: str, hashed_password: str) -> bool:
        verified = verify_password(password, hashed_password)
        checked.set()
        assert resume.wait(10)
        return verified

    async with committed_db() as signing_in, committed_db() as changing:
        with monkeypatch.context() as patched:
            patched.setattr(auth_service, "verify_password", held_verification)
            intruder = asyncio.create_task(sign_in(signing_in, user))
            assert await asyncio.to_thread(checked.wait, 10)
        try:
            fresh = await change_password(changing, user.id)
        finally:
            resume.set()
        error = await failure_of(intruder)

    assert error.error_code == ErrorCode.AUTH_INVALID_CREDENTIALS
    assert (error.status_code, error.detail) == (401, "Invalid email or password.")
    assert await live_tokens_of(committed_db, user) == [hash_refresh_token(fresh.refresh_token)]


async def test_of_two_simultaneous_password_changes_only_one_succeeds(
    committed_db: CommittedDb,
) -> None:
    user = await add_registered_user(committed_db)

    async def change(session: AsyncSession, new: str) -> TokenResponse | AppError:
        try:
            return await change_password(session, user.id, new=new)
        except AppError as exc:
            return exc

    async with committed_db() as first, committed_db() as second:
        outcomes = await asyncio.gather(
            change(first, "FirstPassw0rd"), change(second, "SecondPassw0rd")
        )

    (winner,) = (o for o in outcomes if isinstance(o, TokenResponse))
    (loser,) = (o for o in outcomes if isinstance(o, AppError))
    assert loser.error_code == ErrorCode.AUTH_INVALID_CREDENTIALS
    assert (loser.status_code, loser.detail) == (403, "Current password is incorrect.")
    assert await live_tokens_of(committed_db, user) == [hash_refresh_token(winner.refresh_token)]
    async with committed_db() as session:
        stored = await session.get(User, user.id)
    assert stored is not None
    assert stored.token_version == 1
