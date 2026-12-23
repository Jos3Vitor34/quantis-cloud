import asyncio
import secrets
import uuid
import weakref
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models import RefreshToken, User
from app.schemas.auth import (
    ErrorCode,
    LogoutRequest,
    RefreshRequest,
    TokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
)
from app.schemas.user import UserResponse

DEMO_EMAIL_DOMAIN = "demo.quantis.local"
# Each Argon2id hash or verification allocates 64 MiB; two at a time keeps a 512 MiB Cloud Run
# instance safe. Hashing (demo, register) and verifying (login) share the same slots.
MAX_CONCURRENT_PASSWORD_OPS = 2
PASSWORD_BUSY_RETRY_AFTER_SECONDS = 5
# Argon2id hash of a random, discarded secret with the same parameters as `hash_password`.
# Login verifies against it for unknown e-mails and demo accounts so every attempt costs the
# same. A guard test pins its parameters to the real hasher's.
DUMMY_PASSWORD_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$"  # noqa: S105 - hash of a discarded random value
    "V3PWZ0lF17tp5JatCSakyw$S7XC5C6BZFQ+0yVUlCSCV0E+afKHQCkb4+KGwBejraU"
)

# asyncio primitives bind to one event loop, so keep one semaphore per running loop.
_password_slots: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)


async def _run_password_op[**P, R](func: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
    """Run a CPU-heavy Argon2id call off the event loop, at most two in flight.

    Waiting for a slot is bounded by `PASSWORD_OP_TIMEOUT_SECONDS`: when a flood keeps both
    slots busy the request fails fast with a 429 instead of queueing without limit. The timeout
    covers the wait only, never the hash itself.
    """
    loop = asyncio.get_running_loop()
    slots = _password_slots.setdefault(loop, asyncio.Semaphore(MAX_CONCURRENT_PASSWORD_OPS))
    try:
        async with asyncio.timeout(get_settings().PASSWORD_OP_TIMEOUT_SECONDS):
            await slots.acquire()
    except TimeoutError as exc:
        raise AppError(
            ErrorCode.AUTH_RATE_LIMITED,
            "The server is busy. Try again later.",
            status_code=429,
            headers={"Retry-After": str(PASSWORD_BUSY_RETRY_AFTER_SECONDS)},
        ) from exc
    try:
        return await asyncio.to_thread(func, *args, **kwargs)
    finally:
        slots.release()


def generate_locked_password_hash() -> str:
    """Argon2id hash of a random secret that is never stored, so nobody can log in with it."""
    return hash_password(secrets.token_urlsafe(32))


async def create_locked_password_hash() -> str:
    """`generate_locked_password_hash` off the event loop, at most two hashes in flight."""
    return await _run_password_op(generate_locked_password_hash)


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
        raise AppError(
            ErrorCode.AUTH_DEMO_SESSION_EXPIRED, "Demo session has expired.", log_user_id=user.id
        )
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


def new_refresh_token(user: User, *, now: datetime) -> tuple[str, RefreshToken]:
    """Demo users are capped at their 1h session; standard users get `REFRESH_TOKEN_EXPIRE_DAYS`."""
    if user.is_demo:
        return new_demo_refresh_token(user, now=now)
    raw = generate_refresh_token()
    lifetime = timedelta(days=get_settings().REFRESH_TOKEN_EXPIRE_DAYS)
    row = RefreshToken(
        user_id=user.id, token_hash=hash_refresh_token(raw), expires_at=now + lifetime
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


# --- standard users (register / login) ---------------------------------------------------------


def _email_already_exists() -> AppError:
    return AppError(
        ErrorCode.AUTH_EMAIL_ALREADY_EXISTS,
        "An account with this email already exists.",
        status_code=409,
    )


async def register_user(session: AsyncSession, payload: UserRegisterRequest) -> User:
    """Create a standard user. `payload.email` is already `strip().lower()`-normalized."""
    existing = await session.scalar(select(User.id).where(User.email == payload.email))
    if existing is not None:
        raise _email_already_exists()

    hashed_password = await _run_password_op(hash_password, payload.password)
    user = User(email=payload.email, hashed_password=hashed_password, is_demo=False)
    session.add(user)
    try:
        await session.commit()
    except IntegrityError as exc:
        # A concurrent registration won the race for the unique e-mail index.
        await session.rollback()
        raise _email_already_exists() from exc
    return user


async def verify_credentials(user: User | None, password: str) -> User:
    """Check `password` against `user`, with one Argon2id verification on every path.

    Unknown e-mails and demo accounts are verified against a constant dummy hash and fail with
    the same error as a wrong password, so neither the response nor its timing says which case
    occurred.
    """
    is_candidate = user is not None and not user.is_demo
    target = user.hashed_password if user is not None and is_candidate else DUMMY_PASSWORD_HASH
    verified = await _run_password_op(verify_password, password, target)
    if user is None or not is_candidate or not verified:
        raise AppError(ErrorCode.AUTH_INVALID_CREDENTIALS, "Invalid email or password.")
    return user


async def authenticate_user(
    session: AsyncSession, payload: UserLoginRequest, *, now: datetime | None = None
) -> TokenResponse:
    user = await session.scalar(select(User).where(User.email == payload.email))
    user = await verify_credentials(user, payload.password)

    response, refresh_row = issue_token_pair(user, now=now or datetime.now(UTC))
    session.add(refresh_row)
    await session.commit()
    return response


# --- session renewal (refresh / logout) --------------------------------------------------------


def issue_token_pair(user: User, *, now: datetime) -> tuple[TokenResponse, RefreshToken]:
    """A new access JWT plus refresh token for `user`; the caller persists the returned row.

    Demo users get both clamped to their 1h session and are refused once it is over.
    """
    if user.is_demo:
        lifetime = demo_access_lifetime(user, now=now)
    else:
        lifetime = timedelta(minutes=get_settings().ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        user_id=user.id, email=user.email, is_demo=user.is_demo, expires_in=lifetime, now=now
    )
    raw_refresh_token, refresh_row = new_refresh_token(user, now=now)
    response = TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh_token,
        expires_in=int(lifetime.total_seconds()),
        user=UserResponse.model_validate(user),
    )
    return response, refresh_row


def _refresh_token_invalid() -> AppError:
    return AppError(ErrorCode.AUTH_TOKEN_INVALID, "Refresh token is invalid.")


async def _lock_refresh_token(session: AsyncSession, raw_token: str) -> RefreshToken | None:
    """Load the row for `raw_token` under `SELECT ... FOR UPDATE`.

    Concurrent requests presenting the same token queue on the row lock. The loser then reads
    the winner's committed `revoked_at`, so a token is spent exactly once even under a race.
    `populate_existing` makes sure a row already held by this session is re-read, not reused.
    """
    result = await session.execute(
        select(RefreshToken)
        .where(RefreshToken.token_hash == hash_refresh_token(raw_token))
        .with_for_update(),
        execution_options={"populate_existing": True},
    )
    return result.scalar_one_or_none()


async def refresh_session(
    session: AsyncSession, payload: RefreshRequest, *, now: datetime | None = None
) -> TokenResponse:
    """Rotate: revoke the presented refresh token and issue a new pair, in one transaction."""
    issued_at = now or datetime.now(UTC)
    row = await _lock_refresh_token(session, payload.refresh_token)
    if row is None:
        raise _refresh_token_invalid()
    if row.revoked_at is not None:
        raise AppError(
            ErrorCode.AUTH_TOKEN_REVOKED,
            "Refresh token has been revoked.",
            log_user_id=row.user_id,
        )

    user = await session.get(User, row.user_id)
    if user is None:
        raise _refresh_token_invalid()
    if user.is_demo:
        # Checked before the row's own expiry so a finished demo reports its specific error
        # (raises AUTH_DEMO_SESSION_EXPIRED once `created_at + 1h` has passed).
        _remaining_demo_time(user, now=issued_at)
    if issued_at >= row.expires_at:
        raise AppError(
            ErrorCode.AUTH_TOKEN_EXPIRED, "Refresh token has expired.", log_user_id=user.id
        )

    # Everything that can fail has run: mutate only now, so an error never leaves a
    # half-applied revocation in a session that is reused.
    response, new_row = issue_token_pair(user, now=issued_at)
    row.revoked_at = issued_at
    session.add(new_row)
    await session.commit()
    return response


async def logout_session(
    session: AsyncSession, payload: LogoutRequest, *, now: datetime | None = None
) -> uuid.UUID:
    """Revoke the presented refresh token. Idempotent: a token revoked earlier keeps its time.

    Returns the id of the account it belongs to.
    """
    row = await _lock_refresh_token(session, payload.refresh_token)
    if row is None:
        raise _refresh_token_invalid()
    if row.revoked_at is None:
        row.revoked_at = now or datetime.now(UTC)
        await session.commit()
    return row.user_id
