import logging
import sys
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.router import api_router
from app.core.audit_log import SECURITY_LOGGER_NAME
from app.core.body_guard import BodyRule, LargeBodies, RequestBodyGuard, SizeLimit
from app.core.config import Settings, get_settings
from app.core.database import get_engine
from app.core.exceptions import AppError, ErrorCode
from app.core.openapi_docs import describe_api
from app.core.rate_limit import (
    AUDIT_EXPORT_RATE_LIMIT_WINDOW_SECONDS,
    AUDIT_UPLOAD_RATE_LIMIT_WINDOW_SECONDS,
    BATCH_EVALUATION_RATE_LIMIT_WINDOW_SECONDS,
    DEMO_RATE_LIMIT_WINDOW_SECONDS,
    EXECUTIVE_REPORT_RATE_LIMIT_WINDOW_SECONDS,
    LOGIN_RATE_LIMIT_WINDOW_SECONDS,
    PASSWORD_CHANGE_RATE_LIMIT_WINDOW_SECONDS,
    REFRESH_RATE_LIMIT_WINDOW_SECONDS,
    REGISTER_RATE_LIMIT_WINDOW_SECONDS,
    SlidingWindowRateLimiter,
)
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
BATCH_SUBMIT_PATH = "/api/v1/batches"
_KB = 1024
_MB = 1024 * _KB
# Every other body is a few short fields (credentials, a refresh token) or empty.
MAX_BODY_BYTES = 16 * _KB
# 1,000 transactions with every field at its maximum length, in 4-byte UTF-8, take about 4.4 MB.
MAX_BATCH_BODY_BYTES = 5 * _MB
# Room for the multipart boundaries, part headers and the `key_columns` field (<= 1000 chars).
MULTIPART_OVERHEAD_BYTES = 64 * _KB
LARGE_BODY_RETRY_AFTER_SECONDS = 5
GENERIC_INVALID_MESSAGE = "Invalid value."
# What a failed `pattern` means to a person, by field name (the last `loc` segment).
PATTERN_MISMATCH_MESSAGES = {
    "password": "Must contain at least one letter and one number.",
    "new_password": "Must contain at least one letter and one number.",
    "email": "Enter a valid email address.",
}
GENERIC_PATTERN_MISMATCH_MESSAGE = "Invalid format."
MAX_VALIDATION_DETAIL_LENGTH = 500
# How long the event loop waits for a worker thread to give up the interpreter lock. With Python's
# 5 ms, status polls waited for seconds while a large export was being written.
THREAD_SWITCH_INTERVAL_SECONDS = 0.0005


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


def _large_bodies(
    *,
    from_bytes: int,
    slots: int,
    error_code: ErrorCode,
    detail: str,
    demo: SizeLimit | None = None,
) -> LargeBodies:
    busy = AppError(
        error_code,
        detail,
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        headers={"Retry-After": str(LARGE_BODY_RETRY_AFTER_SECONDS)},
    )
    return LargeBodies(from_bytes=from_bytes, slots=slots, busy=busy, demo=demo)


def _body_too_large(error_code: ErrorCode, detail: str) -> AppError:
    return AppError(error_code, detail, status_code=status.HTTP_413_CONTENT_TOO_LARGE)


def _upload_limit(max_file_bytes: int) -> SizeLimit:
    return SizeLimit(
        max_bytes=max_file_bytes + MULTIPART_OVERHEAD_BYTES,
        too_large=_body_too_large(
            ErrorCode.AUDIT_FILE_TOO_LARGE,
            f"The file exceeds the maximum upload size of {max_file_bytes / _MB:g} MB.",
        ),
    )


def _body_rules(settings: Settings) -> dict[tuple[str, str], BodyRule]:
    """The routes that take more than `MAX_BODY_BYTES`.

    The slots keep the largest bodies an instance holds within its 1 GiB. Next to a dense audit
    at the row and column caps (about 770 MiB) there is room for one 5 MB batch, whose JSON can
    take 130 MiB as Python objects, or for a few 25 MB uploads (`/tmp` is memory on Cloud Run).
    """
    upload = _upload_limit(settings.MAX_UPLOAD_BYTES_STANDARD)
    return {
        ("POST", AUDIT_UPLOAD_PATH): BodyRule(
            max_bytes=upload.max_bytes,
            too_large=upload.too_large,
            large=_large_bodies(
                from_bytes=1 * _MB,
                slots=3,
                error_code=ErrorCode.AUDIT_RATE_LIMITED,
                detail="Too many large uploads are in progress. Try again shortly.",
                demo=_upload_limit(settings.MAX_UPLOAD_BYTES_DEMO),
            ),
        ),
        ("POST", BATCH_SUBMIT_PATH): BodyRule(
            max_bytes=MAX_BATCH_BODY_BYTES,
            too_large=_body_too_large(
                ErrorCode.VALIDATION_ERROR,
                "The transaction batch exceeds the maximum size of "
                f"{MAX_BATCH_BODY_BYTES // _MB} MB.",
            ),
            large=_large_bodies(
                # An ordinary batch of 1,000 transactions takes about 165 KB.
                from_bytes=256 * _KB,
                slots=1,
                error_code=ErrorCode.BATCH_EVALUATION_RATE_LIMITED,
                detail="Too many large transaction batches are in progress. Try again shortly.",
            ),
        ),
    }


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    sys.setswitchinterval(THREAD_SWITCH_INTERVAL_SECONDS)
    yield
    # Return pooled connections on shutdown (the engine is created lazily on first use).
    await get_engine().dispose()


def _log_to_stderr(name: str, line_format: str) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    if not any(isinstance(handler, logging.StreamHandler) for handler in logger.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(line_format))
        logger.addHandler(handler)
    return logger


def _configure_app_logging() -> None:
    """INFO and above from the `app.*` loggers to stderr, which Cloud Run ships to Logging.

    uvicorn configures only its own loggers, so without this the root's WARNING level drops
    every INFO record (the maintenance sweep's counters among them). Idempotent.
    """
    _log_to_stderr("app", "%(levelname)s %(name)s: %(message)s")
    # Cloud Logging reads a line as JSON only when nothing stands before it, so these events skip
    # the format above.
    _log_to_stderr(SECURITY_LOGGER_NAME, "%(message)s").propagate = False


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
    # Feature 007: failed sign-ins per account, from any network.
    app.state.login_account_rate_limiter = SlidingWindowRateLimiter(
        limit=settings.LOGIN_ACCOUNT_RATE_LIMIT_PER_WINDOW,
        window_seconds=settings.LOGIN_ACCOUNT_RATE_LIMIT_WINDOW_SECONDS,
    )
    app.state.refresh_rate_limiter = SlidingWindowRateLimiter(
        limit=settings.REFRESH_RATE_LIMIT_PER_HOUR,
        window_seconds=REFRESH_RATE_LIMIT_WINDOW_SECONDS,
    )
    app.state.password_change_rate_limiter = SlidingWindowRateLimiter(
        limit=settings.PASSWORD_CHANGE_RATE_LIMIT_PER_HOUR,
        window_seconds=PASSWORD_CHANGE_RATE_LIMIT_WINDOW_SECONDS,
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
    app.state.audit_export_rate_limiter = SlidingWindowRateLimiter(
        limit=settings.AUDIT_EXPORT_RATE_LIMIT_PER_HOUR,
        window_seconds=AUDIT_EXPORT_RATE_LIMIT_WINDOW_SECONDS,
    )
    # Feature 004: transaction batch submissions (POST /batches), 10/hour/IP by default.
    app.state.batch_evaluation_rate_limiter = SlidingWindowRateLimiter(
        limit=settings.BATCH_EVALUATION_RATE_LIMIT_PER_HOUR,
        window_seconds=BATCH_EVALUATION_RATE_LIMIT_WINDOW_SECONDS,
    )

    # Added before CORS so CORS stays outermost and its headers reach the guard's refusals too.
    app.add_middleware(
        RequestBodyGuard,
        rules=_body_rules(settings),
        default=BodyRule(
            max_bytes=MAX_BODY_BYTES,
            too_large=_body_too_large(
                ErrorCode.VALIDATION_ERROR,
                f"The request body exceeds the maximum size of {MAX_BODY_BYTES // _KB} KB.",
            ),
        ),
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
    describe_api(app)
    return app


app = create_app()
