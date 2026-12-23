from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.api.v1.responses import body_too_large_response, rate_limited_response
from app.core.database import get_db_session
from app.core.exceptions import AppError, ErrorCode
from app.core.rate_limit import (
    check_login_account_rate_limit,
    enforce_demo_rate_limit,
    enforce_login_rate_limit,
    enforce_refresh_rate_limit,
    enforce_register_rate_limit,
    record_failed_login_attempt,
    reset_failed_login_attempts,
)
from app.models import User
from app.schemas.auth import (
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
    payload: UserRegisterRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> User:
    return await auth_service.register_user(session, payload)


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
        raise
    reset_failed_login_attempts(request, payload.email)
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
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TokenResponse:
    return await auth_service.create_demo_session(session)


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
    payload: RefreshRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TokenResponse:
    return await auth_service.refresh_session(session, payload)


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
    payload: LogoutRequest,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> MessageResponse:
    await auth_service.logout_session(session, payload)
    return MessageResponse(message="Session terminated successfully.")


@router.get(
    "/me",
    operation_id="getCurrentUserProfile",
    summary="Retrieve the current authenticated user's profile",
    response_model=UserResponse,
    responses={401: {"model": ErrorResponse, "description": "Missing, invalid or expired token."}},
)
async def read_current_user(user: Annotated[User, Depends(get_current_user)]) -> User:
    return user
