from fastapi import APIRouter

# Feature routers (auth, ...) are included here as their endpoint modules are added.
api_router = APIRouter(prefix="/api/v1")
