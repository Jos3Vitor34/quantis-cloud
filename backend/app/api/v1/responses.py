"""OpenAPI response declarations shared by the v1 routers."""

from typing import Any

from app.schemas.auth import ErrorResponse

# Every 429 the API returns carries `Retry-After` (seconds), as openapi.yaml documents.
RETRY_AFTER_HEADER: dict[str, Any] = {
    "Retry-After": {
        "description": "Seconds remaining until the client may retry.",
        "schema": {"type": "integer"},
    }
}


def body_too_large_response(limit: str) -> dict[int | str, dict[str, Any]]:
    """The 413 of `core/body_guard.py`, which answers before the route runs."""
    return {
        413: {
            "model": ErrorResponse,
            "description": f"Request body exceeds the maximum size of {limit}.",
        }
    }


def storage_unavailable_response(consequence: str = "") -> dict[int | str, dict[str, Any]]:
    """The 503 of `storage_service.storage_unavailable`; no `Retry-After`, as nobody knows it."""
    return {
        503: {
            "model": ErrorResponse,
            "description": f"File storage is temporarily unavailable{consequence} "
            "(`STORAGE_UNAVAILABLE`).",
        }
    }


def rate_limited_response(description: str) -> dict[str, Any]:
    """A 429 `ErrorResponse` entry for a route's `responses=` mapping."""
    return {"model": ErrorResponse, "description": description, "headers": RETRY_AFTER_HEADER}
