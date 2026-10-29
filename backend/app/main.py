from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.exceptions import AuthError
from app.schemas.auth import ErrorResponse


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Quantis Cloud API", version="0.1.0")

    # Tokens travel in the Authorization header / JSON bodies, never cookies,
    # so credentialed CORS is intentionally off.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
        # Retry-After is not CORS-safelisted; the SPA needs it to read the demo 429.
        expose_headers=["Retry-After"],
        allow_credentials=False,
    )

    # Domain/auth errors use ErrorResponse. RequestValidationError deliberately keeps
    # FastAPI's native 422 body (ValidationErrorResponse in openapi.yaml).
    @app.exception_handler(AuthError)
    async def handle_auth_error(_: Request, exc: AuthError) -> JSONResponse:
        body = ErrorResponse(detail=exc.detail, error_code=exc.error_code)
        return JSONResponse(
            status_code=exc.status_code,
            content=body.model_dump(mode="json"),
            headers=exc.headers,
        )

    app.include_router(api_router)
    return app


app = create_app()
