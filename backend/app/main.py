from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.exceptions import AuthError
from app.core.rate_limit import DEMO_RATE_LIMIT_WINDOW_SECONDS, SlidingWindowRateLimiter
from app.schemas.auth import ErrorCode, ErrorResponse


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Quantis Cloud API", version="0.1.0")
    # Per-app (not module-level) state, so every app instance and every test owns its budget.
    app.state.demo_rate_limiter = SlidingWindowRateLimiter(
        limit=settings.DEMO_RATE_LIMIT_PER_HOUR,
        window_seconds=DEMO_RATE_LIMIT_WINDOW_SECONDS,
    )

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

    # Every error body is ErrorResponse (`{detail, error_code}`), including 422s.
    @app.exception_handler(AuthError)
    async def handle_auth_error(_: Request, exc: AuthError) -> JSONResponse:
        body = ErrorResponse(detail=exc.detail, error_code=exc.error_code)
        return JSONResponse(
            status_code=exc.status_code,
            content=body.model_dump(mode="json"),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # `detail` is a string in openapi.yaml, so flatten FastAPI's error list into
        # "<loc>: <msg>" entries. `input`/`ctx` are dropped: they can echo submitted
        # values (e.g. passwords) and are not JSON-safe.
        detail = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        body = ErrorResponse(detail=detail, error_code=ErrorCode.VALIDATION_ERROR)
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=body.model_dump(mode="json"),
        )

    app.include_router(api_router)
    return app


app = create_app()
