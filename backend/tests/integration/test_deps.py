import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.exceptions import AuthError
from app.core.security import create_access_token
from app.models import User
from app.schemas.auth import ErrorCode


async def _make_user(
    session: AsyncSession, *, is_demo: bool = False, age: timedelta = timedelta(0)
) -> User:
    user = User(
        email=f"{uuid.uuid4().hex}@quantis.io",
        hashed_password="$argon2id$placeholder",
        is_demo=is_demo,
        created_at=datetime.now(UTC) - age,
    )
    session.add(user)
    await session.commit()
    return user


def _bearer(token: str) -> HTTPAuthorizationCredentials:
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


def _token_for(user: User, *, claim_is_demo: bool | None = None, **kwargs: object) -> str:
    return create_access_token(
        user_id=user.id,
        email=user.email,
        is_demo=user.is_demo if claim_is_demo is None else claim_is_demo,
        **kwargs,  # type: ignore[arg-type]
    )


async def _assert_rejected(
    session: AsyncSession, credentials: HTTPAuthorizationCredentials | None, code: ErrorCode
) -> AuthError:
    with pytest.raises(AuthError) as excinfo:
        await get_current_user(credentials, session)
    assert excinfo.value.status_code == 401
    assert excinfo.value.error_code is code
    assert excinfo.value.headers == {"WWW-Authenticate": "Bearer"}
    return excinfo.value


async def test_valid_token_returns_the_user(db_session: AsyncSession) -> None:
    user = await _make_user(db_session)

    current = await get_current_user(_bearer(_token_for(user)), db_session)

    assert current.id == user.id


async def test_missing_credentials_are_rejected(db_session: AsyncSession) -> None:
    await _assert_rejected(db_session, None, ErrorCode.AUTH_TOKEN_INVALID)


async def test_malformed_token_is_rejected(db_session: AsyncSession) -> None:
    await _assert_rejected(db_session, _bearer("not-a-jwt"), ErrorCode.AUTH_TOKEN_INVALID)


async def test_expired_token_is_rejected_as_expired(db_session: AsyncSession) -> None:
    user = await _make_user(db_session)
    expired = _token_for(user, now=datetime.now(UTC) - timedelta(hours=2))

    await _assert_rejected(db_session, _bearer(expired), ErrorCode.AUTH_TOKEN_EXPIRED)


async def test_token_for_a_deleted_user_is_rejected(db_session: AsyncSession) -> None:
    user = await _make_user(db_session)
    token = _token_for(user)
    await db_session.delete(user)
    await db_session.commit()

    await _assert_rejected(db_session, _bearer(token), ErrorCode.AUTH_TOKEN_INVALID)


async def test_demo_user_inside_the_one_hour_window_is_accepted(db_session: AsyncSession) -> None:
    user = await _make_user(db_session, is_demo=True, age=timedelta(minutes=59))

    current = await get_current_user(_bearer(_token_for(user)), db_session)

    assert current.id == user.id


async def test_demo_user_past_the_one_hour_window_is_rejected(db_session: AsyncSession) -> None:
    user = await _make_user(db_session, is_demo=True, age=timedelta(minutes=61))

    await _assert_rejected(
        db_session, _bearer(_token_for(user)), ErrorCode.AUTH_DEMO_SESSION_EXPIRED
    )


async def test_demo_ttl_trusts_the_database_flag_not_the_token_claim(
    db_session: AsyncSession,
) -> None:
    user = await _make_user(db_session, is_demo=True, age=timedelta(minutes=61))

    await _assert_rejected(
        db_session,
        _bearer(_token_for(user, claim_is_demo=False)),
        ErrorCode.AUTH_DEMO_SESSION_EXPIRED,
    )


async def test_standard_user_is_not_subject_to_the_demo_window(db_session: AsyncSession) -> None:
    user = await _make_user(db_session, is_demo=False, age=timedelta(days=30))

    current = await get_current_user(_bearer(_token_for(user)), db_session)

    assert current.id == user.id
