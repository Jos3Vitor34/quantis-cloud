from fastapi import APIRouter

from app.core.config import get_settings
from app.schemas.batch import HealthResponse

router = APIRouter(tags=["system"])


@router.get(
    "/health",
    operation_id="getServiceHealth",
    summary="Verify service readiness and deployment health",
    response_model=HealthResponse,
)
async def get_service_health() -> HealthResponse:
    # No database access: Cloud Run probes and the CD smoke check call this often, and a query
    # here would keep Neon's compute from scaling to zero.
    return HealthResponse(
        status="ok",
        service="quantis-api",
        environment=get_settings().ENV,
        version="0.1.0",
    )
