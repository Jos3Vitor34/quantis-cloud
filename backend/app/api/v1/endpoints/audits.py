import logging
import uuid
from datetime import UTC
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_audit_task_dispatcher, get_current_user, get_upload_storage
from app.api.v1.responses import rate_limited_response
from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.rate_limit import check_audit_export_rate_limit, enforce_audit_upload_rate_limit
from app.models import AuditJob, User
from app.models.anomaly import AnomalySeverity, AnomalyType
from app.models.base import ProseLanguage
from app.schemas.audit import (
    AuditExportSignedUrlResponse,
    AuditJobListResponse,
    AuditJobResponse,
    AuditReportResponse,
    ExecutiveReportResponse,
)
from app.schemas.auth import ErrorResponse
from app.schemas.text import STORABLE
from app.services import audit_service, excel_exporter, executive_report_service
from app.services.storage_service import StorageProvider
from app.services.task_dispatcher import TaskDispatcher

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/audits", tags=["audits"])

# GET /audits/{job_id}/report paging (openapi.yaml: limit 1..1000, default 100).
DEFAULT_REPORT_PAGE_SIZE = 100
MAX_REPORT_PAGE_SIZE = 1000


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
        429: rate_limited_response(
            "Upload rate limit exceeded, or too many large uploads in progress."
        ),
        503: {
            "model": ErrorResponse,
            "description": "File storage is temporarily unavailable; no audit job was created "
            "(`STORAGE_UNAVAILABLE`).",
        },
    },
)
async def create_audit_job(
    file: Annotated[UploadFile, File(description="Spreadsheet file (.csv or .xlsx).")],
    background_tasks: BackgroundTasks,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[StorageProvider, Depends(get_upload_storage)],
    dispatcher: Annotated[TaskDispatcher, Depends(get_audit_task_dispatcher)],
    # Comma-separated; stored on the job for the partial-duplicate detector (US2).
    key_columns: Annotated[str | None, Form(max_length=1000), STORABLE] = None,
) -> AuditJob:
    job = await audit_service.create_audit_job(
        session,
        user=user,
        upload=file,
        storage=storage,
        settings=get_settings(),
        key_columns=key_columns,
    )
    # A background task after the 202 (ENV=local) or a Cloud Tasks delivery to the internal
    # worker endpoint; either way the job id is the whole payload.
    try:
        await dispatcher.dispatch_audit_job(job.id, background_tasks)
    except Exception:
        # The job is committed but nothing will run it: report it FAILED rather than PENDING.
        logger.exception("Could not dispatch audit job %s", job.id)
        return await audit_service.fail_undispatched_job(session, job, storage)
    return job


# Shared by the read routes. Another tenant's job is a 404 too, so its existence never leaks.
UNAUTHORIZED_RESPONSE: dict[int | str, dict[str, Any]] = {
    401: {
        "model": ErrorResponse,
        "description": "Missing, malformed, or expired access token, or demo session expired.",
    }
}
NOT_FOUND_RESPONSE: dict[int | str, dict[str, Any]] = {
    404: {
        "model": ErrorResponse,
        "description": "Audit job not found or belongs to another tenant.",
    }
}


def _validation_error_response(description: str) -> dict[int | str, dict[str, Any]]:
    # Declaring 422 replaces FastAPI's default HTTPValidationError entry (see app.main).
    return {422: {"model": ErrorResponse, "description": description}}


@router.get(
    "",
    operation_id="listAuditJobs",
    summary="List audit jobs visible to the current authenticated user",
    response_model=AuditJobListResponse,
    responses=UNAUTHORIZED_RESPONSE,
)
async def list_audit_jobs(
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AuditJobListResponse:
    jobs = await audit_service.list_user_audit_jobs(session, user)
    return AuditJobListResponse(
        items=[AuditJobResponse.model_validate(job) for job in jobs], total=len(jobs)
    )


@router.get(
    "/{job_id}",
    operation_id="getAuditJobStatus",
    summary="Poll the status and summary of a specific audit job",
    response_model=AuditJobResponse,
    responses={
        **UNAUTHORIZED_RESPONSE,
        **NOT_FOUND_RESPONSE,
        **_validation_error_response("Path parameter validation error."),
    },
)
async def get_audit_job_status(
    job_id: uuid.UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AuditJob:
    return await audit_service.get_audit_job_for_user(session, user, job_id)


@router.get(
    "/{job_id}/report",
    operation_id="getAuditJobReport",
    summary="Retrieve the full deterministic statistical report and anomalies for an audit job",
    response_model=AuditReportResponse,
    responses={
        **UNAUTHORIZED_RESPONSE,
        **NOT_FOUND_RESPONSE,
        **_validation_error_response("Query or path parameter validation error."),
    },
)
async def get_audit_job_report(
    job_id: uuid.UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    anomaly_type: Annotated[AnomalyType | None, Query()] = None,
    severity: Annotated[AnomalySeverity | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_REPORT_PAGE_SIZE)] = DEFAULT_REPORT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AuditReportResponse:
    return await audit_service.get_audit_report_for_user(
        session,
        user,
        job_id,
        anomaly_type=anomaly_type,
        severity=severity,
        limit=limit,
        offset=offset,
    )


NOT_COMPLETED_RESPONSE: dict[int | str, dict[str, Any]] = {
    409: {
        "model": ErrorResponse,
        "description": "Audit job has not completed processing yet "
        "(`PENDING`, `PROCESSING`, or `FAILED`).",
    }
}


@router.get(
    "/{job_id}/executive-report",
    operation_id="getExecutiveReport",
    summary="Retrieve or synthesize the Vertex AI executive financial report for a completed "
    "audit job",
    response_model=ExecutiveReportResponse,
    responses={
        **UNAUTHORIZED_RESPONSE,
        **NOT_FOUND_RESPONSE,
        **NOT_COMPLETED_RESPONSE,
        **_validation_error_response("Query or path parameter validation error."),
        # The generation limit, not a route dependency: cached reads must not spend it.
        429: rate_limited_response(
            "Executive report generation rate limit exceeded (maximum 10 uncached or forced "
            "generations per hour per client IP)."
        ),
    },
)
async def get_executive_report(
    job_id: uuid.UUID,
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    force: Annotated[bool, Query()] = False,
    language: Annotated[ProseLanguage, Query()] = "en",
) -> ExecutiveReportResponse:
    return await executive_report_service.get_or_generate_executive_report(
        session, request, user, job_id, force=force, language=language
    )


@router.get(
    "/{job_id}/export",
    operation_id="exportAuditWorkbook",
    summary="Download the multi-sheet highlighted Excel audit workbook (.xlsx)",
    response_class=Response,
    response_model=None,
    responses={
        # The workbook itself (ENV=local), or, when storage signs download URLs (GCS,
        # ENV=staging/production), JSON naming a signed URL that the browser downloads directly.
        200: {
            "description": "Streamed Excel workbook (`ENV=local`) or JSON signed download URL "
            "(`ENV=production` / `ENV=staging`).",
            "model": AuditExportSignedUrlResponse,
            "headers": {
                "Content-Disposition": {
                    "description": "Attachment filename for the streamed `.xlsx` workbook "
                    "(`ENV=local` only).",
                    "schema": {"type": "string"},
                }
            },
            "content": {
                excel_exporter.XLSX_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}
            },
        },
        **UNAUTHORIZED_RESPONSE,
        **NOT_FOUND_RESPONSE,
        **NOT_COMPLETED_RESPONSE,
        **_validation_error_response("Path parameter validation error."),
        429: rate_limited_response(
            "Export rate limit exceeded (maximum 10 workbook downloads per hour per client IP)."
        ),
        503: {
            "model": ErrorResponse,
            "description": "File storage is temporarily unavailable (`STORAGE_UNAVAILABLE`).",
        },
    },
)
async def export_audit_workbook(
    job_id: uuid.UUID,
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[StorageProvider, Depends(get_upload_storage)],
) -> Response:
    check_audit_export_rate_limit(request)
    workbook = await excel_exporter.export_audit_workbook_for_user(session, user, job_id, storage)
    if isinstance(workbook, excel_exporter.SignedWorkbookUrl):
        # JSON rather than a 307: a cross-origin redirect from fetch() would need bucket CORS,
        # send `Origin: null`, and may forward the Authorization header to GCS.
        signed = AuditExportSignedUrlResponse(
            download_url=workbook.url,
            expires_at=workbook.expires_at.astimezone(UTC),
            filename=workbook.filename,
        )
        return JSONResponse(content=signed.model_dump(mode="json"))
    return Response(
        content=workbook.content,
        media_type=excel_exporter.XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{workbook.filename}"'},
    )
