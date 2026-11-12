import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.schemas.auth import ErrorResponse, MessageResponse
from app.services import audit_service, batch_anomaly_service
from app.services.task_dispatcher import verify_cloud_tasks_oidc_token

router = APIRouter(prefix="/internal/tasks", tags=["tasks"])


@router.post(
    "/audit-jobs/{job_id}",
    operation_id="executeAuditJobTask",
    summary="Execute an asynchronous audit job dispatched by Google Cloud Tasks",
    response_model=MessageResponse,
    responses={
        401: {
            "model": ErrorResponse,
            "description": "Missing, malformed, expired, or unauthorized OIDC Bearer token.",
        },
        # Declaring 422 replaces FastAPI's default HTTPValidationError entry (see app.main).
        422: {"model": ErrorResponse, "description": "Path parameter validation error."},
    },
)
async def execute_audit_job_task(
    job_id: uuid.UUID,
    _claims: Annotated[dict[str, Any], Depends(verify_cloud_tasks_oidc_token)],
) -> MessageResponse:
    # Idempotent: only a PENDING job is claimed, so a redelivery (Cloud Tasks retries) or an
    # unknown id does nothing and still answers 200, which stops the retries. A failed audit is
    # recorded on the job, not raised. A claim that could not run (database unreachable) raises:
    # the 500 makes Cloud Tasks retry the delivery later.
    await audit_service.process_audit_job(job_id, raise_on_claim_error=True)
    return MessageResponse(message="Audit job task processed.")


@router.post(
    "/batch-evaluations/{batch_id}",
    operation_id="executeBatchEvaluationTask",
    summary=(
        "Execute an asynchronous transaction batch evaluation dispatched by Google Cloud Tasks"
    ),
    response_model=MessageResponse,
    responses={
        401: {
            "model": ErrorResponse,
            "description": "Missing, malformed, expired, or unauthorized OIDC Bearer token.",
        },
        422: {"model": ErrorResponse, "description": "Path parameter validation error."},
    },
)
async def execute_batch_evaluation_task(
    batch_id: uuid.UUID,
    _claims: Annotated[dict[str, Any], Depends(verify_cloud_tasks_oidc_token)],
) -> MessageResponse:
    # Same delivery semantics as the audit worker above: a redelivery or an unknown id answers
    # 200 (the retries stop), and a claim that could not run raises so Cloud Tasks retries.
    await batch_anomaly_service.process_batch_evaluation(batch_id, raise_on_claim_error=True)
    return MessageResponse(message="Batch evaluation task processed.")
