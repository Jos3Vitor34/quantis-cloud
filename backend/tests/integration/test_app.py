import subprocess
import sys
import uuid
from collections.abc import Iterator
from typing import Annotated

import httpx
import pytest
from fastapi import Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.security import create_access_token
from app.main import app as module_level_app
from app.models import User
from app.schemas.auth import ErrorCode
from app.schemas.user import UserResponse
from tests.utils import build_app


class _Payload(BaseModel):
    count: int


class _Identified(BaseModel):
    id: uuid.UUID


class _TwoFields(BaseModel):
    first: int
    second: int


def _add_probe_routes(app: FastAPI) -> FastAPI:
    """Probe routes exercise the real handlers and dependencies through the ASGI stack."""

    @app.get("/_probe/denied")
    async def denied() -> None:
        raise AppError(
            ErrorCode.AUTH_DEMO_RATE_LIMITED,
            "Too many demo sessions.",
            status_code=429,
            headers={"Retry-After": "3600"},
        )

    @app.get("/_probe/me", response_model=UserResponse)
    async def me(user: Annotated[User, Depends(get_current_user)]) -> User:
        return user

    @app.post("/_probe/validate")
    async def validate(payload: _Payload) -> dict[str, int]:
        return {"count": payload.count}

    @app.post("/_probe/validate-id")
    async def validate_id(payload: _Identified) -> dict[str, str]:
        return {"id": str(payload.id)}

    @app.post("/_probe/validate-list")
    async def validate_list(payload: list[int]) -> dict[str, int]:
        return {"count": len(payload)}

    @app.post("/_probe/validate-many")
    async def validate_many(payload: _TwoFields) -> dict[str, int]:
        return {"first": payload.first, "second": payload.second}

    return app


@pytest.fixture
def probe_app(app: FastAPI) -> FastAPI:
    return _add_probe_routes(app)


def test_module_level_app_is_a_fastapi_instance() -> None:
    assert isinstance(module_level_app, FastAPI)
    assert module_level_app.title == "Quantis Cloud API"


def test_v1_router_is_prefixed() -> None:
    assert api_router.prefix == "/api/v1"


async def test_auth_error_is_rendered_as_error_response(
    probe_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/_probe/denied")

    assert response.status_code == 429
    assert response.json() == {
        "detail": "Too many demo sessions.",
        "error_code": "AUTH_DEMO_RATE_LIMITED",
    }
    assert response.headers["Retry-After"] == "3600"


async def test_missing_bearer_token_yields_401_error_response(
    probe_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/_probe/me")

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"
    assert set(response.json()) == {"detail", "error_code"}
    assert response.headers["WWW-Authenticate"] == "Bearer"


async def test_valid_bearer_token_reaches_the_endpoint(
    probe_app: FastAPI, client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    user = User(email="http@quantis.io", hashed_password="$argon2id$placeholder")
    db_session.add(user)
    await db_session.commit()
    token = create_access_token(user_id=user.id, email=user.email, is_demo=False)

    response = await client.get("/_probe/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert response.json()["email"] == "http@quantis.io"
    assert "hashed_password" not in response.json()


async def test_request_validation_is_rendered_as_error_response(
    probe_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    response = await client.post("/_probe/validate", json={"count": "many"})

    assert response.status_code == 422
    body = response.json()
    assert set(body) == {"detail", "error_code"}
    assert body["error_code"] == "VALIDATION_ERROR"
    assert isinstance(body["detail"], str)
    assert "body.count" in body["detail"]


async def test_request_validation_detail_lists_every_invalid_field(
    probe_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    response = await client.post("/_probe/validate-many", json={"first": "x", "second": "y"})

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "body.first" in detail
    assert "body.second" in detail


async def test_request_validation_detail_never_reflects_submitted_input(
    probe_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    # Pydantic's UUID error quotes the offending characters ("found `s` at 1").
    response = await client.post("/_probe/validate-id", json={"id": "secret-token-xyz"})

    assert response.status_code == 422
    assert response.json()["detail"] == "body.id: Invalid value."


async def test_request_validation_detail_is_length_bounded(
    probe_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    response = await client.post("/_probe/validate-list", json=["x"] * 200)

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert len(detail) <= 500
    assert detail.endswith("…")
    assert detail.startswith("body.0:")


async def test_cors_allows_the_default_frontend_origin(
    probe_app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    response = await client.options(
        "/_probe/me",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "authorization" in response.headers["access-control-allow-headers"].lower()


async def test_cors_rejects_unlisted_origins(probe_app: FastAPI, client: httpx.AsyncClient) -> None:
    response = await client.options(
        "/_probe/me",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )

    assert "access-control-allow-origin" not in response.headers


async def test_cors_origins_come_from_settings(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CORS_ORIGINS", '["https://app.quantis.example"]')
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=_add_probe_routes(build_app(db_session)))

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        allowed = await client.options(
            "/_probe/me",
            headers={
                "Origin": "https://app.quantis.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        default_now_blocked = await client.options(
            "/_probe/me",
            headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
        )

    assert allowed.headers["access-control-allow-origin"] == "https://app.quantis.example"
    assert "access-control-allow-origin" not in default_now_blocked.headers


async def test_cors_exposes_retry_after_to_browsers(
    probe_app: FastAPI, client: httpx.AsyncClient
) -> None:
    response = await client.get("/_probe/denied", headers={"Origin": "http://localhost:5173"})

    assert response.status_code == 429
    exposed = response.headers["access-control-expose-headers"].lower()
    assert "retry-after" in exposed


async def test_cors_exposes_the_export_filename_to_browsers(
    probe_app: FastAPI, client: httpx.AsyncClient
) -> None:
    # The SPA names the downloaded workbook from Content-Disposition (feature 003, T023).
    response = await client.get("/_probe/denied", headers={"Origin": "http://localhost:5173"})

    exposed = response.headers["access-control-expose-headers"].lower()
    assert "content-disposition" in exposed


@pytest.fixture
def switch_interval() -> Iterator[float]:
    """The interpreter's own thread switch interval, put back after the app has started."""
    before = sys.getswitchinterval()
    yield before
    sys.setswitchinterval(before)


async def test_a_running_api_hands_the_interpreter_lock_over_sooner(
    switch_interval: float,
) -> None:
    # With Python's 5 ms, status polls waited for seconds while a large export was written.
    from app.main import create_app

    app = create_app()
    assert sys.getswitchinterval() == switch_interval  # importing or building it changes nothing

    async with app.router.lifespan_context(app):
        assert sys.getswitchinterval() == pytest.approx(0.0005)


@pytest.mark.usefixtures("switch_interval")
async def test_shutdown_disposes_the_database_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.main import create_app

    disposed: list[bool] = []

    class _FakeEngine:
        async def dispose(self) -> None:
            disposed.append(True)

    monkeypatch.setattr("app.main.get_engine", _FakeEngine)
    app = create_app()

    async with app.router.lifespan_context(app):
        assert disposed == []

    assert disposed == [True]


def test_error_code_lives_in_core_without_importing_schemas() -> None:
    # `core` must not depend on `schemas` (Clean Architecture): check in a clean interpreter.
    program = (
        "import sys; import app.core.exceptions, app.core.rate_limit; "
        "sys.exit(1 if 'app.schemas.auth' in sys.modules else 0)"
    )

    result = subprocess.run([sys.executable, "-c", program], check=False)  # noqa: S603 - fixed argv
    assert result.returncode == 0


def test_error_code_is_still_re_exported_from_schemas() -> None:
    from app.core import exceptions
    from app.schemas import auth

    assert auth.ErrorCode is exceptions.ErrorCode


def test_openapi_documents_422_as_error_response() -> None:
    schema = module_level_app.openapi()

    assert "HTTPValidationError" not in schema["components"]["schemas"]
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            # Bodyless operations (/demo, /me) declare no 422 in openapi.yaml.
            if "422" not in operation["responses"]:
                continue
            reference = operation["responses"]["422"]["content"]["application/json"]["schema"]
            assert reference == {"$ref": "#/components/schemas/ErrorResponse"}, (path, method)
