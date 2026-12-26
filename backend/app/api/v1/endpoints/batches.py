"""Transaction batch anomaly evaluation (feature 004, US3): submit, list and read batches."""

import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_batch_task_dispatcher, get_current_user, get_upload_storage
from app.api.v1.responses import body_too_large_response, rate_limited_response
from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.rate_limit import enforce_batch_evaluation_rate_limit
from app.models import User
from app.schemas.auth import ErrorResponse
from app.schemas.batch import (
    TransactionBatchCreateRequest,
    TransactionBatchEvaluationListResponse,
    TransactionBatchEvaluationResponse,
    TransactionBatchEvaluationSummaryResponse,
)
from app.services import batch_anomaly_service
from app.services.storage_service import StorageProvider
from app.services.task_dispatcher import TaskDispatcher

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/batches", tags=["batches"])

UNAUTHORIZED_RESPONSE: dict[int | str, dict[str, Any]] = {
    401: {
        "model": ErrorResponse,
        "description": "Missing, malformed, or expired access token, or demo session TTL expired.",
    }
}


@router.post(
    "",
    operation_id="createTransactionBatchEvaluation",
    summary="Submit a financial transaction batch for automated risk scoring and anomaly detection",
    status_code=status.HTTP_201_CREATED,
    response_model=TransactionBatchEvaluationResponse,
    # Runs before authentication, the DB session and body validation (see rate_limit.py), so
    # every attempt counts.
    dependencies=[Depends(enforce_batch_evaluation_rate_limit)],
    responses={
        201: {"description": "Transaction batch evaluated synchronously and persisted."},
        202: {
            "model": TransactionBatchEvaluationResponse,
            "description": "Transaction batch accepted and queued for asynchronous evaluation "
            "(`sync=false`).",
        },
        **UNAUTHORIZED_RESPONSE,
        **body_too_large_response("5 MB"),
        422: {
            "model": ErrorResponse,
            "description": "Request validation error (empty batch, >1,000 transactions, or "
            "malformed transaction fields).",
        },
        429: rate_limited_response(
            "Batch evaluation rate limit exceeded (maximum 10 submissions per hour per client IP), "
            "or another large batch in progress."
        ),
        503: {
            "model": ErrorResponse,
            "description": "File storage is temporarily unavailable; no batch was created "
            "(`STORAGE_UNAVAILABLE`, `sync=false` only).",
        },
    },
)
async def create_transaction_batch_evaluation(
    payload: TransactionBatchCreateRequest,
    response: Response,
    background_tasks: BackgroundTasks,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[StorageProvider, Depends(get_upload_storage)],
    dispatcher: Annotated[TaskDispatcher, Depends(get_batch_task_dispatcher)],
) -> TransactionBatchEvaluationResponse:
    batch = await batch_anomaly_service.create_batch_evaluation(
        session, user=user, request=payload, storage=storage, settings=get_settings()
    )
    if not payload.sync:
        response.status_code = status.HTTP_202_ACCEPTED
        # A background task after the 202 (ENV=local) or a Cloud Tasks delivery to the internal
        # worker route; the batch id is the whole task payload.
        try:
            await dispatcher.dispatch_batch_evaluation(batch.id, background_tasks)
        except Exception:
            # Committed, but nothing would run it: report it FAILED rather than QUEUED.
            logger.exception("Could not dispatch transaction batch %s", batch.id)
            batch = await batch_anomaly_service.fail_undispatched_batch(session, batch, storage)
    return TransactionBatchEvaluationResponse.model_validate(batch)


@router.get(
    "",
    operation_id="listTransactionBatchEvaluations",
    summary="List financial transaction batch evaluations visible to the current user",
    response_model=TransactionBatchEvaluationListResponse,
    responses=UNAUTHORIZED_RESPONSE,
)
async def list_transaction_batch_evaluations(
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TransactionBatchEvaluationListResponse:
    batches = await batch_anomaly_service.list_batch_evaluations_for_user(session, user)
    return TransactionBatchEvaluationListResponse(
        items=[TransactionBatchEvaluationSummaryResponse.model_validate(b) for b in batches],
        total=len(batches),
    )


@router.get(
    "/{batch_id}",
    operation_id="getTransactionBatchEvaluation",
    summary="Retrieve a specific financial transaction batch evaluation and its flagged anomalies",
    response_model=TransactionBatchEvaluationResponse,
    responses={
        **UNAUTHORIZED_RESPONSE,
        404: {
            "model": ErrorResponse,
            "description": "Transaction batch evaluation not found or belongs to another tenant.",
        },
        # Declaring 422 replaces FastAPI's default HTTPValidationError entry (see app.main).
        422: {"model": ErrorResponse, "description": "Path parameter validation error."},
    },
)
async def get_transaction_batch_evaluation(
    batch_id: uuid.UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> TransactionBatchEvaluationResponse:
    batch = await batch_anomaly_service.get_batch_evaluation_for_user(session, user, batch_id)
    return TransactionBatchEvaluationResponse.model_validate(batch)
