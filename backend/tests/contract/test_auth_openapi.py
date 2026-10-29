"""Contract tests: live responses must conform to `specs/openapi.yaml` (the canonical spec)."""

from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from fastapi import FastAPI
from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from tests.utils import build_app

SPEC_PATH = Path(__file__).resolve().parents[3] / "specs" / "openapi.yaml"
SPEC: dict[str, Any] = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))

DEMO_PATH = "/api/v1/auth/demo"
ME_PATH = "/api/v1/auth/me"


def assert_conforms(response: httpx.Response, path: str, method: str) -> None:
    """The status code, documented headers and JSON body must all match the spec."""
    documented = SPEC["paths"][path][method]["responses"]
    assert str(response.status_code) in documented, (
        f"{method.upper()} {path} returned undocumented status {response.status_code}"
    )
    operation_response = documented[str(response.status_code)]

    for header in operation_response.get("headers", {}):
        assert header in response.headers, f"documented header {header} is missing"

    schema = operation_response["content"]["application/json"]["schema"]
    # Resolve `#/components/...` refs against the spec by embedding it beside the schema.
    validator = Draft202012Validator(
        {**schema, "components": SPEC["components"]}, format_checker=FormatChecker()
    )
    validator.validate(response.json())


async def test_demo_session_conforms_to_token_response(client: httpx.AsyncClient) -> None:
    response = await client.post(DEMO_PATH)

    assert response.status_code == 200
    assert_conforms(response, DEMO_PATH, "post")


async def test_me_conforms_to_user_response(client: httpx.AsyncClient) -> None:
    session = (await client.post(DEMO_PATH)).json()

    response = await client.get(
        ME_PATH, headers={"Authorization": f"Bearer {session['access_token']}"}
    )

    assert response.status_code == 200
    assert_conforms(response, ME_PATH, "get")


async def test_me_without_a_token_conforms_to_error_response(client: httpx.AsyncClient) -> None:
    response = await client.get(ME_PATH)

    assert response.status_code == 401
    assert_conforms(response, ME_PATH, "get")


async def test_demo_rate_limit_conforms_to_error_response_with_retry_after(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEMO_RATE_LIMIT_PER_HOUR", "1")
    get_settings.cache_clear()
    app: FastAPI = build_app(db_session)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.post(DEMO_PATH)).status_code == 200
        response = await client.post(DEMO_PATH)

    assert response.status_code == 429
    assert_conforms(response, DEMO_PATH, "post")
    assert response.json()["error_code"] == "AUTH_DEMO_RATE_LIMITED"
