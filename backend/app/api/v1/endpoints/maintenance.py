from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_upload_storage
from app.core.config import get_settings
from app.core.database import get_db_session
from app.schemas.auth import ErrorResponse
from app.schemas.maintenance import MaintenanceSweepResponse
from app.services import maintenance_service
from app.services.storage_service import StorageProvider
from app.services.task_dispatcher import verify_cloud_tasks_oidc_token

router = APIRouter(prefix="/internal/maintenance", tags=["maintenance"])


@router.post(
    "/sweep",
    operation_id="runMaintenanceSweep",
    summary="Run an idempotent serverless lifecycle maintenance sweep",
    response_model=MaintenanceSweepResponse,
    responses={
        401: {
            "model": ErrorResponse,
            "description": "Missing, malformed, expired, or unauthorized OIDC Bearer token.",
        },
    },
)
async def run_maintenance_sweep(
    # First, so a refused caller never reaches the database or storage.
    _claims: Annotated[dict[str, Any], Depends(verify_cloud_tasks_oidc_token)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    storage: Annotated[StorageProvider, Depends(get_upload_storage)],
) -> MaintenanceSweepResponse:
    # Cloud Scheduler calls this with the Cloud Tasks service account's OIDC token (no new IAM).
    return await maintenance_service.run_maintenance_sweep(session, storage, get_settings())
