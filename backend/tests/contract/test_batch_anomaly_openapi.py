"""Contract tests for feature 004 against the canonical `specs/openapi.yaml`.

Phase 3 (US1, T009) covers the readiness probe `GET /api/v1/health`: the live response is
validated against the spec, and the generated `/openapi.json` must declare the operation exactly
as the spec does. The batch operations and whole-API parity arrive with T018.
"""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from fastapi import FastAPI
from jsonschema import Draft202012Validator, FormatChecker

from app.core import database
from app.core.config import get_settings
from app.core.database import get_db_session
from tests.contract.openapi_helpers import generated_spec, normalize_schema

SPECS_DIR = Path(__file__).resolve().parents[3] / "specs"
SPEC: dict[str, Any] = yaml.safe_load((SPECS_DIR / "openapi.yaml").read_text(encoding="utf-8"))

HEALTH_PATH = "/api/v1/health"
HEALTH_OPERATION: dict[str, Any] = SPEC["paths"][HEALTH_PATH]["get"]
STRONG_SECRET = "contract-004-health-probe-secret-0123456789abcdef"


def _database_must_not_be_used(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("the health probe must not touch the database")


@pytest.fixture
def probe_app(monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    """An app in which any attempt to reach the database fails the test."""
    from app.main import create_app

    monkeypatch.setattr(database, "get_engine", _database_must_not_be_used)
    monkeypatch.setattr(database, "get_sessionmaker", _database_must_not_be_used)
    app = create_app()

    async def _no_session() -> AsyncIterator[None]:
        _database_must_not_be_used()
        yield

    app.dependency_overrides[get_db_session] = _no_session
    return app


@pytest.fixture
async def probe_client(probe_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=probe_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


def assert_conforms(response: httpx.Response) -> None:
    documented = HEALTH_OPERATION["responses"]
    assert str(response.status_code) in documented, (
        f"GET {HEALTH_PATH} returned undocumented status {response.status_code}"
    )
    schema = documented[str(response.status_code)]["content"]["application/json"]["schema"]
    Draft202012Validator(
        {**schema, "components": SPEC["components"]}, format_checker=FormatChecker()
    ).validate(response.json())


def test_spec_declares_the_health_probe_as_a_public_system_operation() -> None:
    assert HEALTH_OPERATION["operationId"] == "getServiceHealth"
    assert HEALTH_OPERATION["tags"] == ["system"]
    assert "security" not in HEALTH_OPERATION
    assert set(HEALTH_OPERATION["responses"]) == {"200"}


async def test_health_returns_200_conforming_to_health_response(
    probe_client: httpx.AsyncClient,
) -> None:
    response = await probe_client.get(HEALTH_PATH)

    assert response.status_code == 200
    assert_conforms(response)
    assert response.json() == {
        "status": "ok",
        "service": "quantis-api",
        "environment": "local",
        "version": "0.1.0",
    }


async def test_health_needs_no_credentials_and_ignores_a_bad_token(
    probe_client: httpx.AsyncClient,
) -> None:
    response = await probe_client.get(HEALTH_PATH, headers={"Authorization": "Bearer not-a-jwt"})

    assert response.status_code == 200
    assert_conforms(response)


@pytest.mark.parametrize("environment", ["staging", "production"])
async def test_health_reports_the_active_environment(
    probe_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("ENV", environment)
    monkeypatch.setenv("JWT_SECRET_KEY", STRONG_SECRET)
    get_settings.cache_clear()
    try:
        response = await probe_client.get(HEALTH_PATH)
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()

    assert response.status_code == 200
    assert_conforms(response)
    assert response.json()["environment"] == environment


def test_generated_openapi_declares_the_health_operation_as_the_spec_does() -> None:
    generated = generated_spec()
    assert HEALTH_PATH in generated["paths"], f"{HEALTH_PATH} is not served"
    operation = generated["paths"][HEALTH_PATH]["get"]

    assert operation["operationId"] == HEALTH_OPERATION["operationId"]
    assert operation["tags"] == HEALTH_OPERATION["tags"]
    assert not operation.get("security")
    assert "parameters" not in operation
    assert "requestBody" not in operation
    assert set(operation["responses"]) == set(HEALTH_OPERATION["responses"])
    assert set(generated["paths"][HEALTH_PATH]) == {"get"}

    generated_schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    spec_schema = HEALTH_OPERATION["responses"]["200"]["content"]["application/json"]["schema"]
    assert generated_schema == spec_schema == {"$ref": "#/components/schemas/HealthResponse"}


def test_generated_health_response_schema_matches_the_spec() -> None:
    generated = generated_spec()
    assert "HealthResponse" in generated["components"]["schemas"]

    assert normalize_schema(
        generated["components"]["schemas"]["HealthResponse"], generated["components"]["schemas"]
    ) == normalize_schema(
        SPEC["components"]["schemas"]["HealthResponse"], SPEC["components"]["schemas"]
    )
