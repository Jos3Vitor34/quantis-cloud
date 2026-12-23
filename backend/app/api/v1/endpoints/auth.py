from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.api.v1.responses import body_too_large_response, rate_limited_response
from app.core.audit_log import emit_security_event
from app.core.database import get_db_session
from app.core.exceptions import AppError, ErrorCode
from app.core.rate_limit import (
    account_key,
    check_login_account_rate_limit,
    client_key,
    enforce_demo_rate_limit,
    enforce_login_rate_limit,
    enforce_password_change_rate_limit,
    enforce_refresh_rate_limit,
    enforce_register_rate_limit,
    record_failed_login_attempt,
    reset_failed_login_attempts,
)
from app.models import User
from app.schemas.auth import (
    ChangePasswordRequest,
    ErrorResponse,
    LogoutRequest,
    MessageResponse,
    RefreshRequest,
    TokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
)
from app.schemas.user import UserResponse
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])

# Validation failures are rendered as ErrorResponse (see the handler in app.main). Only routes
# that take a request body declare it: openapi.yaml lists no 422 for /demo and /me.
VALIDATION_ERROR_RESPONSE: dict[int | str, dict[str, Any]] = {
    422: {"model": ErrorResponse, "description": "Request validation error."}
}
BODY_TOO_LARGE_RESPONSE = body_too_large_response("16 KB")

# Why a renewal was refused, as the security log words it.
REFRESH_FAILURE_REASONS = {
    ErrorCode.AUTH_TOKEN_INVALID: "token_invalid",
    ErrorCode.AUTH_TOKEN_REVOKED: "token_revoked",
    ErrorCode.AUTH_TOKEN_EXPIRED: "token_expired",
    ErrorCode.AUTH_DEMO_SESSION_EXPIRED: "demo_session_expired",
}
# The refusals of a password change that say something about the caller.
PASSWORD_CHANGE_FAILURE_REASONS = {
    ErrorCode.AUTH_INVALID_CREDENTIALS: "invalid_credentials",
    ErrorCode.AUTH_DEMO_FORBIDDEN: "demo_account",
}


@router.post(
    "/register",
    operation_id="registerUser",
    summary="Register a standard user account",
    status_code=status.HTTP_201_CREATED,
    response_model=UserResponse,
    # Route dependencies run before the DB session and body validation (see rate_limit.py).
    dependencies=[Depends(enforce_register_rate_limit)],
    responses={
        **BODY_TOO_LARGE_RESPONSE,
        **VALIDATION_ERROR_RESPONSE,
        409: {"model": ErrorResponse, "description": "Email address is already registered."},
        429: rate_limited_response(
            "Registration rate limit exceeded, or password hashing is saturated."
        ),
    },
)
async def register_user(
    request: Request,
    payload: UserRegisterRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> User:
    try:
        user = await auth_service.register_user(session, payload)
    except AppError as exc:
        if exc.error_code == ErrorCode.AUTH_EMAIL_ALREADY_EXISTS:
            emit_security_event(
                event="auth.register.failed",
                severity="WARNING",
                reason="email_already_exists",
                ip_hash=client_key(request),
                account_hash=account_key(payload.email),
            )
        raise
    emit_security_event(
        event="auth.register.succeeded",
        severity="INFO",
        ip_hash=client_key(request),
        user_id=user.id,
    )
    return user


@router.post(
    "/login",
    operation_id="loginUser",
    summary="Authenticate a standard user with email and password",
    response_model=TokenResponse,
    dependencies=[Depends(enforce_login_rate_limit)],
    responses={
        **BODY_TOO_LARGE_RESPONSE,
        **VALIDATION_ERROR_RESPONSE,
        401: {"model": ErrorResponse, "description": "Invalid credentials."},
        429: rate_limited_response("Login rate limit exceeded, or password hashing is saturated."),
    },
)
async def login_user(
    request: Request,
    payload: UserLoginRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TokenResponse:
    # The session opens no connection until its first query, so a refusal here costs neither a
    # query nor a password verification.
    check_login_account_rate_limit(request, payload.email)
    try:
        response = await auth_service.authenticate_user(session, payload)
    except AppError as exc:
        # A busy server (429) says nothing about the password, so it does not count.
        if exc.error_code == ErrorCode.AUTH_INVALID_CREDENTIALS:
            record_failed_login_attempt(request, payload.email)
            emit_security_event(
                event="auth.login.failed",
                severity="WARNING",
                reason="invalid_credentials",
                ip_hash=client_key(request),
                account_hash=account_key(payload.email),
            )
        raise
    reset_failed_login_attempts(request, payload.email)
    emit_security_event(
        event="auth.login.succeeded",
        severity="INFO",
        ip_hash=client_key(request),
        user_id=response.user.id,
    )
    return response


@router.post(
    "/demo",
    operation_id="createDemoSession",
    summary="Provision a 1-Click Recruiter Demo session",
    response_model=TokenResponse,
    # Declared as a decorator dependency so it runs before the DB session is opened.
    dependencies=[Depends(enforce_demo_rate_limit)],
    responses={
        **BODY_TOO_LARGE_RESPONSE,
        429: rate_limited_response("Demo rate limit exceeded."),
    },
)
async def create_demo_session(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TokenResponse:
    response = await auth_service.create_demo_session(session)
    emit_security_event(
        event="auth.demo.succeeded",
        severity="INFO",
        ip_hash=client_key(request),
        user_id=response.user.id,
    )
    return response


@router.post(
    "/refresh",
    operation_id="refreshSession",
    summary="Rotate session credentials using a valid refresh token",
    response_model=TokenResponse,
    dependencies=[Depends(enforce_refresh_rate_limit)],
    responses={
        **BODY_TOO_LARGE_RESPONSE,
        **VALIDATION_ERROR_RESPONSE,
        401: {
            "model": ErrorResponse,
            "description": "Refresh token is invalid, expired, revoked, or the demo hour is over.",
        },
        429: rate_limited_response("Session renewal rate limit exceeded."),
    },
)
async def refresh_session(
    request: Request,
    payload: RefreshRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TokenResponse:
    try:
        response = await auth_service.refresh_session(session, payload)
    except AppError as exc:
        if isinstance(exc, auth_service.RefreshTokenReplayError) and exc.family_revoked:
            emit_security_event(
                event="auth.refresh.family_revoked",
                severity="WARNING",
                ip_hash=client_key(request),
                user_id=exc.log_user_id,
            )
        emit_security_event(
            event="auth.refresh.failed",
            severity="WARNING",
            reason=REFRESH_FAILURE_REASONS.get(exc.error_code),
            ip_hash=client_key(request),
            user_id=exc.log_user_id,
        )
        raise
    emit_security_event(
        event="auth.refresh.succeeded",
        severity="INFO",
        ip_hash=client_key(request),
        user_id=response.user.id,
    )
    return response


@router.post(
    "/logout",
    operation_id="logoutSession",
    summary="Revoke an active refresh token to terminate the session",
    response_model=MessageResponse,
    responses={
        **BODY_TOO_LARGE_RESPONSE,
        **VALIDATION_ERROR_RESPONSE,
        401: {"model": ErrorResponse, "description": "Refresh token is unrecognized."},
    },
)
async def logout_session(
    request: Request,
    payload: LogoutRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> MessageResponse:
    try:
        user_id = await auth_service.logout_session(session, payload)
    except AppError:
        # The only refusal: nobody was ever given this token.
        emit_security_event(
            event="auth.logout.failed",
            severity="WARNING",
            reason="token_invalid",
            ip_hash=client_key(request),
        )
        raise
    emit_security_event(
        event="auth.logout.succeeded",
        severity="INFO",
        ip_hash=client_key(request),
        user_id=user_id,
    )
    return MessageResponse(message="Session terminated successfully.")


@router.post(
    "/logout-all",
    operation_id="logoutAllSessions",
    summary="Terminate every active session for the authenticated user across all devices",
    response_model=MessageResponse,
    # No rate limit, for the reason `/logout` has none: a refusal would leave a stolen session
    # working.
    responses={
        **BODY_TOO_LARGE_RESPONSE,
        401: {"model": ErrorResponse, "description": "Missing, invalid, expired or revoked token."},
    },
)
async def logout_all_sessions(
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> MessageResponse:
    await auth_service.logout_all_sessions(session, user.id)
    emit_security_event(
        event="auth.logout_all.succeeded",
        severity="INFO",
        ip_hash=client_key(request),
        user_id=user.id,
    )
    return MessageResponse(message="All sessions terminated successfully.")


@router.post(
    "/change-password",
    operation_id="changePassword",
    summary="Change the authenticated standard user's password and revoke all other sessions",
    response_model=TokenResponse,
    # In this order: only a signed-in caller spends the budget (see rate_limit.py).
    dependencies=[Depends(get_current_user), Depends(enforce_password_change_rate_limit)],
    responses={
        **BODY_TOO_LARGE_RESPONSE,
        **VALIDATION_ERROR_RESPONSE,
        401: {"model": ErrorResponse, "description": "Missing, invalid, expired or revoked token."},
        403: {
            "model": ErrorResponse,
            "description": "The current password is wrong, or the account is a demo.",
        },
        429: rate_limited_response(
            "Password change rate limit exceeded, or password hashing is saturated."
        ),
    },
)
async def change_password(
    request: Request,
    payload: ChangePasswordRequest,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TokenResponse:
    try:
        response = await auth_service.change_password(session, user, payload)
    except AppError as exc:
        reason = PASSWORD_CHANGE_FAILURE_REASONS.get(exc.error_code)
        if reason is not None:
            emit_security_event(
                event="auth.password_change.failed",
                severity="WARNING",
                reason=reason,
                ip_hash=client_key(request),
                user_id=exc.log_user_id,
            )
        raise
    reset_failed_login_attempts(request, user.email)
    emit_security_event(
        event="auth.password_change.succeeded",
        severity="INFO",
        ip_hash=client_key(request),
        user_id=user.id,
    )
    return response


@router.get(
    "/me",
    operation_id="getCurrentUserProfile",
    summary="Retrieve the current authenticated user's profile",
    response_model=UserResponse,
    responses={401: {"model": ErrorResponse, "description": "Missing, invalid or expired token."}},
)
async def read_current_user(user: Annotated[User, Depends(get_current_user)]) -> User:
    return user
