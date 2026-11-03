from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_upload_storage
from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.rate_limit import enforce_audit_upload_rate_limit
from app.models import AuditJob, User
from app.schemas.audit import AuditJobResponse
from app.schemas.auth import ErrorResponse
from app.services import audit_service
from app.services.storage_service import StorageProvider

router = APIRouter(prefix="/audits", tags=["audits"])


@router.post(
    "",
    operation_id="createAuditJob",
    summary="Upload a spreadsheet and initiate an asynchronous statistical audit",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AuditJobResponse,
    # Runs before authentication and the DB session (see rate_limit.py); the multipart body
    # itself has already been received by then.
    dependencies=[Depends(enforce_audit_upload_rate_limit)],
    responses={
        401: {
            "model": ErrorResponse,
            "description": "Missing, malformed, or expired access token, or demo session expired.",
        },
        413: {
            "model": ErrorResponse,
            "description": "The spreadsheet exceeds the size limit for the user's tier.",
        },
        422: {
            "model": ErrorResponse,
            "description": "Invalid file, magic-byte mismatch, empty file, decompression bomb, "
            "or request validation error.",
        },
        429: {"model": ErrorResponse, "description": "Upload rate limit exceeded."},
    },
)
async def create_audit_job(
    file: Annotated[UploadFile, File(description="Spreadsheet file (.csv or .xlsx).")],
    background_tasks: BackgroundTasks,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[StorageProvider, Depends(get_upload_storage)],
    # Comma-separated; stored on the job for the partial-duplicate detector (US2).
    key_columns: Annotated[str | None, Form(max_length=1000)] = None,
) -> AuditJob:
    job = await audit_service.create_audit_job(
        session,
        user=user,
        upload=file,
        storage=storage,
        settings=get_settings(),
        key_columns=key_columns,
    )
    # Runs after the 202 is sent, with its own DB session; the job id is its whole payload.
    background_tasks.add_task(audit_service.process_audit_job, job.id)
    return job
