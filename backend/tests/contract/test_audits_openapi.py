"""Contract tests for the feature 002 slice of the API (`/api/v1/audits*`).

Live responses are validated against the canonical `specs/openapi.yaml`, whose `ErrorResponse`
carries every feature's error codes. Phase 3 (US1) covers `POST /api/v1/audits`; the polling and
report operations are added with US3 (T030).
"""

from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from fastapi import FastAPI
from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from tests.contract.openapi_helpers import generated_spec, normalize_schema, operations
from tests.utils import build_app

SPECS_DIR = Path(__file__).resolve().parents[3] / "specs"
SPEC: dict[str, Any] = yaml.safe_load((SPECS_DIR / "openapi.yaml").read_text(encoding="utf-8"))

AUDITS_PATH = "/api/v1/audits"
DEMO_PATH = "/api/v1/auth/demo"
VALID_CSV = b"invoice_id,vendor,amount\nINV-001,Acme,125.50\nINV-002,Globex,-80.00\n"


def schema_validator(schema: dict[str, Any]) -> Draft202012Validator:
    return Draft202012Validator(
        {**schema, "components": SPEC["components"]}, format_checker=FormatChecker()
    )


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
    schema_validator(schema).validate(response.json())


@pytest.fixture(autouse=True)
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "uploads"
    monkeypatch.setenv("LOCAL_UPLOAD_DIR", str(directory))
    get_settings.cache_clear()
    return directory


async def demo_headers(client: httpx.AsyncClient) -> dict[str, str]:
    token = (await client.post(DEMO_PATH)).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def upload(filename: str, content: bytes, **form: str) -> dict[str, Any]:
    return {"files": {"file": (filename, content, "application/octet-stream")}, "data": form}


async def test_accepted_upload_conforms_to_audit_job_response(client: httpx.AsyncClient) -> None:
    headers = await demo_headers(client)

    response = await client.post(
        AUDITS_PATH, headers=headers, **upload("ledger.csv", VALID_CSV, key_columns="invoice_id")
    )

    assert response.status_code == 202
    assert_conforms(response, AUDITS_PATH, "post")


async def test_upload_without_a_token_conforms_to_error_response(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(AUDITS_PATH, **upload("ledger.csv", VALID_CSV))

    assert response.status_code == 401
    assert_conforms(response, AUDITS_PATH, "post")


async def test_oversized_upload_conforms_to_error_response(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MAX_UPLOAD_BYTES_DEMO", str(len(VALID_CSV) - 1))
    get_settings.cache_clear()
    app: FastAPI = build_app(db_session)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            AUDITS_PATH, headers=await demo_headers(client), **upload("ledger.csv", VALID_CSV)
        )

    assert response.status_code == 413
    assert_conforms(response, AUDITS_PATH, "post")
    assert response.json()["error_code"] == "AUDIT_FILE_TOO_LARGE"


async def test_spoofed_upload_conforms_to_error_response(client: httpx.AsyncClient) -> None:
    headers = await demo_headers(client)

    response = await client.post(
        AUDITS_PATH, headers=headers, **upload("payload.csv", b"MZ\x90\x00\x03\x00\x00\x00")
    )

    assert response.status_code == 422
    assert_conforms(response, AUDITS_PATH, "post")
    assert response.json()["error_code"] == "AUDIT_FILE_INVALID"


@pytest.mark.parametrize(
    "request_kwargs",
    [
        pytest.param({"data": {"key_columns": "invoice_id"}}, id="missing-file"),
        pytest.param(upload("ledger.csv", VALID_CSV, key_columns="k" * 1001), id="long-keys"),
    ],
)
async def test_malformed_upload_requests_conform_to_error_response(
    request_kwargs: dict[str, Any], client: httpx.AsyncClient
) -> None:
    headers = await demo_headers(client)

    response = await client.post(AUDITS_PATH, headers=headers, **request_kwargs)

    assert response.status_code == 422
    assert_conforms(response, AUDITS_PATH, "post")
    assert response.json()["error_code"] == "VALIDATION_ERROR"


async def test_key_columns_at_the_spec_maximum_are_accepted(client: httpx.AsyncClient) -> None:
    headers = await demo_headers(client)

    response = await client.post(
        AUDITS_PATH, headers=headers, **upload("ledger.csv", VALID_CSV, key_columns="k" * 1000)
    )

    assert response.status_code == 202


async def test_upload_rate_limit_conforms_to_error_response_with_retry_after(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUDIT_UPLOAD_RATE_LIMIT_PER_HOUR", "1")
    get_settings.cache_clear()
    app: FastAPI = build_app(db_session)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = await demo_headers(client)
        first = await client.post(AUDITS_PATH, headers=headers, **upload("a.csv", VALID_CSV))
        response = await client.post(AUDITS_PATH, headers=headers, **upload("b.csv", VALID_CSV))

    assert first.status_code == 202
    assert response.status_code == 429
    assert_conforms(response, AUDITS_PATH, "post")
    assert response.json()["error_code"] == "AUDIT_RATE_LIMITED"


# --- The generated /openapi.json vs the canonical POST /api/v1/audits ---------------------------


@pytest.fixture(scope="module")
def generated() -> dict[str, Any]:
    return generated_spec()


def test_generated_openapi_declares_the_create_audit_job_operation(
    generated: dict[str, Any],
) -> None:
    operation = operations(generated)[(AUDITS_PATH, "post")]

    assert operation["operationId"] == SPEC["paths"][AUDITS_PATH]["post"]["operationId"]


def test_generated_create_audit_job_documents_the_spec_status_codes(
    generated: dict[str, Any],
) -> None:
    operation = operations(generated)[(AUDITS_PATH, "post")]

    assert set(operation["responses"]) == set(SPEC["paths"][AUDITS_PATH]["post"]["responses"])


def test_generated_create_audit_job_uses_the_spec_schemas(generated: dict[str, Any]) -> None:
    operation = operations(generated)[(AUDITS_PATH, "post")]
    documented = SPEC["paths"][AUDITS_PATH]["post"]

    for status_code, response in documented["responses"].items():
        actual = operation["responses"][status_code]["content"]["application/json"]["schema"]
        assert actual == response["content"]["application/json"]["schema"], status_code
    assert operation["requestBody"]["required"] is True
    assert operation["requestBody"]["content"] == documented["requestBody"]["content"]


def test_generated_upload_body_matches_the_spec_structurally(generated: dict[str, Any]) -> None:
    schemas = generated["components"]["schemas"]
    canonical = SPEC["components"]["schemas"]

    assert normalize_schema(schemas["Body_createAuditJob"], schemas) == normalize_schema(
        canonical["Body_createAuditJob"], canonical
    )


def test_generated_create_audit_job_requires_bearer_auth(generated: dict[str, Any]) -> None:
    operation = operations(generated)[(AUDITS_PATH, "post")]

    assert operation.get("security") == SPEC["paths"][AUDITS_PATH]["post"]["security"]


def test_generated_component_schemas_are_all_declared_by_the_spec(
    generated: dict[str, Any],
) -> None:
    # ErrorCode is the app's named enum, which the spec inlines in ErrorResponse.
    assert set(generated["components"]["schemas"]) <= set(SPEC["components"]["schemas"]) | {
        "ErrorCode"
    }
