import logging
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.database import get_engine
from app.core.exceptions import AppError, ErrorCode
from app.core.rate_limit import (
    AUDIT_UPLOAD_RATE_LIMIT_WINDOW_SECONDS,
    BATCH_EVALUATION_RATE_LIMIT_WINDOW_SECONDS,
    DEMO_RATE_LIMIT_WINDOW_SECONDS,
    EXECUTIVE_REPORT_RATE_LIMIT_WINDOW_SECONDS,
    LOGIN_RATE_LIMIT_WINDOW_SECONDS,
    REGISTER_RATE_LIMIT_WINDOW_SECONDS,
    SlidingWindowRateLimiter,
)
from app.core.upload_guard import UploadBodySizeGuard
from app.schemas.auth import ErrorResponse

# Pydantic error types whose `msg` is fixed text. Anything else (UUID, e-mail, URL, custom
# validators, ...) can quote fragments of the submitted value, so it gets a generic message.
# `string_pattern_mismatch` is deliberately absent: its `msg` embeds the raw regex.
REFLECTION_SAFE_ERROR_TYPES = frozenset(
    {
        "missing",
        "extra_forbidden",
        "json_invalid",
        "string_type",
        "string_too_short",
        "string_too_long",
        "int_type",
        "int_parsing",
        "float_type",
        "float_parsing",
        "bool_type",
        "bool_parsing",
        "list_type",
        "dict_type",
        "greater_than",
        "greater_than_equal",
        "less_than",
        "less_than_equal",
        "too_short",
        "too_long",
        "literal_error",
        "enum",
    }
)
AUDIT_UPLOAD_PATH = "/api/v1/audits"
GENERIC_INVALID_MESSAGE = "Invalid value."
# What a failed `pattern` means to a person, by field name (the last `loc` segment).
PATTERN_MISMATCH_MESSAGES = {
    "password": "Must contain at least one letter and one number.",
    "email": "Enter a valid email address.",
}
GENERIC_PATTERN_MISMATCH_MESSAGE = "Invalid format."
MAX_VALIDATION_DETAIL_LENGTH = 500


def _safe_message(error: Mapping[str, Any]) -> str:
    if error["type"] == "string_pattern_mismatch":
        field = str(error["loc"][-1]) if error["loc"] else ""
        return PATTERN_MISMATCH_MESSAGES.get(field, GENERIC_PATTERN_MISMATCH_MESSAGE)
    if error["type"] in REFLECTION_SAFE_ERROR_TYPES and error["msg"]:
        return str(error["msg"])
    return GENERIC_INVALID_MESSAGE


def summarize_validation_errors(errors: Sequence[Mapping[str, Any]]) -> str:
    """Flatten FastAPI validation errors into a bounded `"<loc>: <msg>; ..."` string."""
    entries = []
    for error in errors:
        location = ".".join(str(part) for part in error["loc"])
        entries.append(f"{location}: {_safe_message(error)}")
    detail = "; ".join(entries)
    if len(detail) > MAX_VALIDATION_DETAIL_LENGTH:
        return detail[: MAX_VALIDATION_DETAIL_LENGTH - 1] + "…"
    return detail


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    # Return pooled connections on shutdown (the engine is created lazily on first use).
    await get_engine().dispose()


def _configure_app_logging() -> None:
    """INFO and above from the `app.*` loggers to stderr, which Cloud Run ships to Logging.

    uvicorn configures only its own loggers, so without this the root's WARNING level drops
    every INFO record (the maintenance sweep's counters among them). Idempotent.
    """
    logger = logging.getLogger("app")
    logger.setLevel(logging.INFO)
    if not any(isinstance(handler, logging.StreamHandler) for handler in logger.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)


def create_app() -> FastAPI:
    _configure_app_logging()
    settings = get_settings()
    app = FastAPI(title="Quantis Cloud API", version="0.1.0", lifespan=_lifespan)
    # Per-app (not module-level) state, so every app instance and every test owns its budget.
    app.state.demo_rate_limiter = SlidingWindowRateLimiter(
        limit=settings.DEMO_RATE_LIMIT_PER_HOUR,
        window_seconds=DEMO_RATE_LIMIT_WINDOW_SECONDS,
    )
    app.state.register_rate_limiter = SlidingWindowRateLimiter(
        limit=settings.REGISTER_RATE_LIMIT_PER_HOUR,
        window_seconds=REGISTER_RATE_LIMIT_WINDOW_SECONDS,
    )
    app.state.login_rate_limiter = SlidingWindowRateLimiter(
        limit=settings.LOGIN_RATE_LIMIT_PER_MINUTE,
        window_seconds=LOGIN_RATE_LIMIT_WINDOW_SECONDS,
    )
    app.state.audit_upload_rate_limiter = SlidingWindowRateLimiter(
        limit=settings.AUDIT_UPLOAD_RATE_LIMIT_PER_HOUR,
        window_seconds=AUDIT_UPLOAD_RATE_LIMIT_WINDOW_SECONDS,
    )
    # Feature 003: Vertex AI generations (cache misses and force=true), not cached reads.
    app.state.executive_report_rate_limiter = SlidingWindowRateLimiter(
        limit=settings.AUDIT_REPORT_RATE_LIMIT_PER_HOUR,
        window_seconds=EXECUTIVE_REPORT_RATE_LIMIT_WINDOW_SECONDS,
    )
    # Feature 004: transaction batch submissions (POST /batches), 10/hour/IP by default.
    app.state.batch_evaluation_rate_limiter = SlidingWindowRateLimiter(
        limit=settings.BATCH_EVALUATION_RATE_LIMIT_PER_HOUR,
        window_seconds=BATCH_EVALUATION_RATE_LIMIT_WINDOW_SECONDS,
    )

    # Added before CORS so CORS stays outermost and its headers reach the guard's 413 too.
    app.add_middleware(
        UploadBodySizeGuard,
        path=AUDIT_UPLOAD_PATH,
        max_file_bytes=settings.MAX_UPLOAD_BYTES_STANDARD,
    )

    # Tokens travel in the Authorization header / JSON bodies, never cookies,
    # so credentialed CORS is intentionally off.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
        # Neither is CORS-safelisted: the SPA reads Retry-After on a 429 and names the
        # downloaded Excel export from Content-Disposition.
        expose_headers=["Retry-After", "Content-Disposition"],
        allow_credentials=False,
    )

    # Every error body is ErrorResponse (`{detail, error_code}`), including 422s.
    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        body = ErrorResponse(detail=exc.detail, error_code=exc.error_code)
        return JSONResponse(
            status_code=exc.status_code,
            content=body.model_dump(mode="json"),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # `detail` is a string in openapi.yaml, so FastAPI's error list is flattened.
        # `input`/`ctx` are dropped and risky messages replaced: they can echo submitted
        # values (e.g. passwords) and are not JSON-safe.
        detail = summarize_validation_errors(exc.errors())
        body = ErrorResponse(detail=detail, error_code=ErrorCode.VALIDATION_ERROR)
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=body.model_dump(mode="json"),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        # Framework errors (malformed multipart 400, unknown route 404, wrong method 405) get
        # the same envelope; `exc.headers` keeps e.g. the 405's `Allow`.
        body = ErrorResponse(detail=str(exc.detail), error_code=ErrorCode.VALIDATION_ERROR)
        return JSONResponse(
            status_code=exc.status_code,
            content=body.model_dump(mode="json"),
            headers=exc.headers,
        )

    app.include_router(api_router)
    return app


app = create_app()
