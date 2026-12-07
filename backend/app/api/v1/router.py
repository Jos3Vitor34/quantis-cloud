from fastapi import APIRouter

from app.api.v1.endpoints import audits, auth, batches, health, maintenance, tasks

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(audits.router)
api_router.include_router(batches.router)
api_router.include_router(tasks.router)
api_router.include_router(maintenance.router)
