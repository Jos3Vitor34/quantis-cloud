import asyncio
import secrets
import uuid
import weakref
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AuthError
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
)
from app.models import RefreshToken, User
from app.schemas.auth import ErrorCode, TokenResponse
from app.schemas.user import UserResponse

DEMO_EMAIL_DOMAIN = "demo.quantis.local"
# Each Argon2id hash allocates 64 MiB; two at a time keeps a 512 MiB Cloud Run instance safe.
MAX_CONCURRENT_LOCKED_HASHES = 2

# asyncio primitives bind to one event loop, so keep one semaphore per running loop.
_hash_slots: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)


def generate_locked_password_hash() -> str:
    """Argon2id hash of a random secret that is never stored, so nobody can log in with it."""
    return hash_password(secrets.token_urlsafe(32))


async def create_locked_password_hash() -> str:
    """`generate_locked_password_hash` off the event loop, at most two hashes in flight."""
    loop = asyncio.get_running_loop()
    slots = _hash_slots.setdefault(loop, asyncio.Semaphore(MAX_CONCURRENT_LOCKED_HASHES))
    async with slots:
        return await asyncio.to_thread(generate_locked_password_hash)


def new_demo_user(*, hashed_password: str, now: datetime) -> User:
    # id and timestamps are set up front: the refresh-token expiry derives from created_at
    # before anything is flushed.
    user_id = uuid.uuid4()
    return User(
        id=user_id,
        email=f"demo-{user_id}@{DEMO_EMAIL_DOMAIN}",
        hashed_password=hashed_password,
        is_demo=True,
        created_at=now,
        updated_at=now,
    )


def _remaining_demo_time(user: User, *, now: datetime) -> timedelta:
    """Time left until the hard `created_at + DEMO_SESSION_TTL_MINUTES` cutoff."""
    ttl = timedelta(minutes=get_settings().DEMO_SESSION_TTL_MINUTES)
    remaining = user.created_at + ttl - now
    if remaining <= timedelta(0):
        raise AuthError(ErrorCode.AUTH_DEMO_SESSION_EXPIRED, "Demo session has expired.")
    return remaining


def demo_access_lifetime(user: User, *, now: datetime) -> timedelta:
    """`min(access TTL, time left in the demo session)`; refuses once the session is over."""
    access_ttl = timedelta(minutes=get_settings().ACCESS_TOKEN_EXPIRE_MINUTES)
    return min(access_ttl, _remaining_demo_time(user, now=now))


def new_demo_refresh_token(user: User, *, now: datetime) -> tuple[str, RefreshToken]:
    """Returns the raw token (sent to the client once) and the row holding only its digest."""
    remaining = _remaining_demo_time(user, now=now)
    raw = generate_refresh_token()
    row = RefreshToken(
        user_id=user.id, token_hash=hash_refresh_token(raw), expires_at=now + remaining
    )
    return raw, row


async def create_demo_session(
    session: AsyncSession, *, now: datetime | None = None
) -> TokenResponse:
    issued_at = now or datetime.now(UTC)
    locked_hash = await create_locked_password_hash()
    user = new_demo_user(hashed_password=locked_hash, now=issued_at)

    lifetime = demo_access_lifetime(user, now=issued_at)
    access_token = create_access_token(
        user_id=user.id,
        email=user.email,
        is_demo=True,
        expires_in=lifetime,
        now=issued_at,
    )
    refresh_token, refresh_row = new_demo_refresh_token(user, now=issued_at)
    response = TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=int(lifetime.total_seconds()),
        user=UserResponse.model_validate(user),
    )

    # The models declare no relationship(), so the unit of work cannot infer the FK order:
    # flush the user explicitly before its refresh token.
    session.add(user)
    await session.flush()
    session.add(refresh_row)
    await session.commit()
    return response
