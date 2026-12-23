import asyncio
import secrets
import uuid
import weakref
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    unauthorized,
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
    # id, version and timestamps are set up front: both tokens derive from them before anything
    # is flushed.
    user_id = uuid.uuid4()
    return User(
        id=user_id,
        email=f"demo-{user_id}@{DEMO_EMAIL_DOMAIN}",
        hashed_password=hashed_password,
        is_demo=True,
        token_version=0,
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


def new_demo_refresh_token(
    user: User, *, now: datetime, family_id: uuid.UUID | None = None
) -> tuple[str, RefreshToken]:
    """Returns the raw token (sent to the client once) and the row holding only its digest."""
    session_end = now + _remaining_demo_time(user, now=now)
    raw = generate_refresh_token()
    row = RefreshToken(
        user_id=user.id,
        token_hash=hash_refresh_token(raw),
        family_id=family_id or uuid.uuid4(),
        session_expires_at=session_end,
        expires_at=session_end,
    )
    return raw, row


def _session_end(started_at: datetime) -> datetime:
    """When a standard session that began at `started_at` ends, however often it is renewed."""
    return started_at + timedelta(days=get_settings().MAX_SESSION_LIFETIME_DAYS)


def _remaining_session_time(user: User, *, now: datetime, session_end: datetime) -> timedelta:
    """Time left until a standard session ends; refuses once it is over."""
    remaining = session_end - now
    if remaining <= timedelta(0):
        raise AppError(
            ErrorCode.AUTH_TOKEN_EXPIRED,
            "Session maximum lifetime has expired. Please sign in again.",
            log_user_id=user.id,
        )
    return remaining


def new_refresh_token(
    user: User,
    *,
    now: datetime,
    family_id: uuid.UUID | None = None,
    session_expires_at: datetime | None = None,
) -> tuple[str, RefreshToken]:
    """Demo users are capped at their 1h session; standard users get `REFRESH_TOKEN_EXPIRE_DAYS`.

    A renewal passes the family and the session end of the token it replaces. Without them the
    token starts a new session.
    """
    if user.is_demo:
        return new_demo_refresh_token(user, now=now, family_id=family_id)
    session_end = session_expires_at or _session_end(now)
    remaining = _remaining_session_time(user, now=now, session_end=session_end)
    lifetime = min(timedelta(days=get_settings().REFRESH_TOKEN_EXPIRE_DAYS), remaining)
    raw = generate_refresh_token()
    row = RefreshToken(
        user_id=user.id,
        token_hash=hash_refresh_token(raw),
        family_id=family_id or uuid.uuid4(),
        session_expires_at=session_end,
        expires_at=now + lifetime,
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
        token_version=user.token_version,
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


def _invalid_credentials() -> AppError:
    return AppError(ErrorCode.AUTH_INVALID_CREDENTIALS, "Invalid email or password.")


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
        raise _invalid_credentials()
    return user


async def authenticate_user(
    session: AsyncSession, payload: UserLoginRequest, *, now: datetime | None = None
) -> TokenResponse:
    found = await session.scalar(select(User).where(User.email == payload.email))
    verified_hash = (await verify_credentials(found, payload.password)).hashed_password
    user = None if found is None else await _lock_user(session, found.id)
    if user is None or user.hashed_password != verified_hash:
        # The password was changed while this request was checking the old one.
        raise _invalid_credentials()

    response, refresh_row = issue_token_pair(user, now=now or datetime.now(UTC))
    session.add(refresh_row)
    await session.commit()
    return response


# --- session renewal (refresh / logout) --------------------------------------------------------


def issue_token_pair(
    user: User,
    *,
    now: datetime,
    family_id: uuid.UUID | None = None,
    session_expires_at: datetime | None = None,
) -> tuple[TokenResponse, RefreshToken]:
    """A new access JWT plus refresh token for `user`; the caller persists the returned row.

    Both are clamped to the end of the session (the demo hour, or `session_expires_at`) and
    refused once it is over. See `new_refresh_token` for what a renewal passes.
    """
    if user.is_demo:
        lifetime = demo_access_lifetime(user, now=now)
    else:
        session_expires_at = session_expires_at or _session_end(now)
        lifetime = min(
            timedelta(minutes=get_settings().ACCESS_TOKEN_EXPIRE_MINUTES),
            _remaining_session_time(user, now=now, session_end=session_expires_at),
        )
    access_token = create_access_token(
        user_id=user.id,
        email=user.email,
        is_demo=user.is_demo,
        token_version=user.token_version,
        expires_in=lifetime,
        now=now,
    )
    raw_refresh_token, refresh_row = new_refresh_token(
        user, now=now, family_id=family_id, session_expires_at=session_expires_at
    )
    response = TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh_token,
        expires_in=int(lifetime.total_seconds()),
        user=UserResponse.model_validate(user),
    )
    return response, refresh_row


class RefreshTokenReplayError(AppError):
    """A spent refresh token was presented again.

    `family_revoked` says whether that ended a session that was still live, which only the
    security log reports.
    """

    def __init__(self, *, user_id: uuid.UUID, family_revoked: bool) -> None:
        super().__init__(
            ErrorCode.AUTH_TOKEN_REVOKED, "Refresh token has been revoked.", log_user_id=user_id
        )
        self.family_revoked = family_revoked


def _refresh_token_invalid() -> AppError:
    return AppError(ErrorCode.AUTH_TOKEN_INVALID, "Refresh token is invalid.")


async def _lock_user(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    """Load the user under `SELECT ... FOR UPDATE`, re-reading a row this session already holds.

    Whatever issues or revokes the tokens of an account takes this lock, and takes it before any
    lock on a token: a revocation then sees every token issued before it, and the two can never
    wait for each other.
    """
    result = await session.execute(
        select(User).where(User.id == user_id).with_for_update(),
        execution_options={"populate_existing": True},
    )
    return result.scalar_one_or_none()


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


async def _revoke_family(
    session: AsyncSession, family_id: uuid.UUID | None, *, now: datetime
) -> bool:
    """Revoke and commit what is still live in the family; whether there was anything.

    Rows from before migration 0006 have no family, so there is nothing to follow.
    """
    if family_id is None:
        return False
    revoked = await session.scalars(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
        .returning(RefreshToken.id)
    )
    family_revoked = bool(revoked.all())
    # Before the caller raises: an error must not roll the revocation back.
    await session.commit()
    return family_revoked


async def refresh_session(
    session: AsyncSession, payload: RefreshRequest, *, now: datetime | None = None
) -> TokenResponse:
    """Rotate: revoke the presented refresh token and issue a new pair, in one transaction.

    The new token stays in the family and the session of the old one. A token that was already
    spent has leaked or been copied, so presenting it ends every token of its family.
    """
    issued_at = now or datetime.now(UTC)
    owner_id = await session.scalar(
        select(RefreshToken.user_id).where(
            RefreshToken.token_hash == hash_refresh_token(payload.refresh_token)
        )
    )
    user = None if owner_id is None else await _lock_user(session, owner_id)
    row = None if user is None else await _lock_refresh_token(session, payload.refresh_token)
    if user is None or row is None:
        raise _refresh_token_invalid()
    if row.revoked_at is not None:
        family_revoked = await _revoke_family(session, row.family_id, now=issued_at)
        raise RefreshTokenReplayError(user_id=user.id, family_revoked=family_revoked)

    if user.is_demo:
        # Checked before the row's own expiry so a finished demo reports its specific error
        # (raises AUTH_DEMO_SESSION_EXPIRED once `created_at + 1h` has passed).
        _remaining_demo_time(user, now=issued_at)
    # Rows from before migration 0006 have no session end: theirs counts from the row itself.
    session_end = row.session_expires_at or _session_end(row.created_at)
    if not user.is_demo:
        _remaining_session_time(user, now=issued_at, session_end=session_end)
    if issued_at >= row.expires_at:
        raise AppError(
            ErrorCode.AUTH_TOKEN_EXPIRED, "Refresh token has expired.", log_user_id=user.id
        )

    # Everything that can fail has run: mutate only now, so an error never leaves a
    # half-applied revocation in a session that is reused.
    response, new_row = issue_token_pair(
        user, now=issued_at, family_id=row.family_id, session_expires_at=session_end
    )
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


# --- account security (sign out everywhere / change password) -----------------------------------


async def _end_every_session(session: AsyncSession, locked_user: User, *, now: datetime) -> None:
    """Revoke every access and refresh token of a user locked by `_lock_user`; does not commit."""
    locked_user.token_version += 1
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == locked_user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )


async def logout_all_sessions(
    session: AsyncSession, user_id: uuid.UUID, *, now: datetime | None = None
) -> None:
    """Sign the user out of every device, the calling one included."""
    user = await _lock_user(session, user_id)
    if user is None:
        # Deleted since the request was authenticated (the sweep removes finished demo users).
        raise unauthorized(ErrorCode.AUTH_TOKEN_INVALID, "Invalid access token.")
    await _end_every_session(session, user, now=now or datetime.now(UTC))
    await session.commit()


def _wrong_current_password(user_id: uuid.UUID) -> AppError:
    # 403, not 401: the caller's token is fine, and a 401 makes the page renew it and repeat.
    return AppError(
        ErrorCode.AUTH_INVALID_CREDENTIALS,
        "Current password is incorrect.",
        status_code=403,
        log_user_id=user_id,
    )


async def change_password(
    session: AsyncSession,
    user: User,
    payload: ChangePasswordRequest,
    *,
    now: datetime | None = None,
) -> TokenResponse:
    """Replace the password, end every session of the user and start a new one for the caller."""
    if user.is_demo:
        raise AppError(
            ErrorCode.AUTH_DEMO_FORBIDDEN,
            "Demo accounts cannot change passwords.",
            status_code=403,
            log_user_id=user.id,
        )
    # Kept apart from `user`, which the lock below re-reads in place.
    verified_hash = user.hashed_password
    if not await _run_password_op(verify_password, payload.current_password, verified_hash):
        raise _wrong_current_password(user.id)
    if payload.new_password == payload.current_password:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "New password must differ from the current password.",
            status_code=422,
        )
    new_hash = await _run_password_op(hash_password, payload.new_password)

    # Locked only now, so that no Argon2id work is done with the row held.
    locked_user = await _lock_user(session, user.id)
    if locked_user is None or locked_user.hashed_password != verified_hash:
        # Another change won the race: what this one verified is no longer the password.
        raise _wrong_current_password(user.id)
    issued_at = now or datetime.now(UTC)
    locked_user.hashed_password = new_hash
    # Flushes the user too, so the answer carries the new `updated_at`.
    await _end_every_session(session, locked_user, now=issued_at)
    response, refresh_row = issue_token_pair(locked_user, now=issued_at)
    session.add(refresh_row)
    await session.commit()
    return response
