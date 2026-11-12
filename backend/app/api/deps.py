from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.exceptions import AuthError
from app.core.security import TokenExpiredError, TokenInvalidError, decode_access_token
from app.models import User
from app.schemas.auth import ErrorCode
from app.services.storage_service import StorageProvider, get_storage_provider
from app.services.task_dispatcher import TaskDispatcher, get_task_dispatcher

# auto_error=False so a missing header becomes our ErrorResponse, not FastAPI's default 403.
bearer_scheme = HTTPBearer(auto_error=False, bearerFormat="JWT", scheme_name="BearerAuth")

_WWW_AUTHENTICATE = {"WWW-Authenticate": "Bearer"}


def _unauthorized(error_code: ErrorCode, detail: str) -> AuthError:
    return AuthError(error_code, detail, headers=_WWW_AUTHENTICATE)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> User:
    if credentials is None:
        raise _unauthorized(ErrorCode.AUTH_TOKEN_INVALID, "Missing or malformed bearer token.")
    try:
        claims = decode_access_token(credentials.credentials)
    except TokenExpiredError as exc:
        raise _unauthorized(ErrorCode.AUTH_TOKEN_EXPIRED, "Access token has expired.") from exc
    except TokenInvalidError as exc:
        raise _unauthorized(ErrorCode.AUTH_TOKEN_INVALID, "Invalid access token.") from exc

    user = await session.get(User, claims.sub)
    if user is None:
        raise _unauthorized(ErrorCode.AUTH_TOKEN_INVALID, "Invalid access token.")

    # The database flag is authoritative; the token's is_demo claim is only a hint.
    demo_ttl = timedelta(minutes=get_settings().DEMO_SESSION_TTL_MINUTES)
    if user.is_demo and datetime.now(UTC) >= user.created_at + demo_ttl:
        raise _unauthorized(ErrorCode.AUTH_DEMO_SESSION_EXPIRED, "Demo session has expired.")
    return user


def get_upload_storage() -> StorageProvider:
    """Where validated uploads wait for the audit worker (LOCAL_UPLOAD_DIR when ENV=local)."""
    return get_storage_provider(get_settings())


def get_audit_task_dispatcher() -> TaskDispatcher:
    """How uploads reach the audit worker: background tasks locally, Cloud Tasks when deployed."""
    return get_task_dispatcher(get_settings())


def get_batch_task_dispatcher() -> TaskDispatcher:
    """How queued transaction batches (`sync=false`) reach their worker; same queue as audits."""
    return get_task_dispatcher(get_settings())
