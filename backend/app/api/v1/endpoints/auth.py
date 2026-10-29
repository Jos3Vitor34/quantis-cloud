from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db_session
from app.core.rate_limit import enforce_demo_rate_limit
from app.models import User
from app.schemas.auth import ErrorResponse, TokenResponse
from app.schemas.user import UserResponse
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/demo",
    operation_id="createDemoSession",
    summary="Provision a 1-Click Recruiter Demo session",
    response_model=TokenResponse,
    # Declared as a decorator dependency so it runs before the DB session is opened.
    dependencies=[Depends(enforce_demo_rate_limit)],
    responses={429: {"model": ErrorResponse, "description": "Demo rate limit exceeded."}},
)
async def create_demo_session(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TokenResponse:
    return await auth_service.create_demo_session(session)


@router.get(
    "/me",
    operation_id="getCurrentUserProfile",
    summary="Retrieve the current authenticated user's profile",
    response_model=UserResponse,
    responses={401: {"model": ErrorResponse, "description": "Missing, invalid or expired token."}},
)
async def read_current_user(user: Annotated[User, Depends(get_current_user)]) -> User:
    return user
