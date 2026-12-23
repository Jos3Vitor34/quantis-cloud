"""Contract tests for feature 005 (T019) against the canonical `specs/openapi.yaml`.

The feature 005 contract copy is the canonical spec before feature 008: 19 operations and 18 error
codes. Feature 005's own surface is also checked live: `POST /api/v1/internal/maintenance/sweep`
(`runMaintenanceSweep`, OIDC-guarded) and the JSON signed-URL `200` of
`GET /api/v1/audits/{job_id}/export`, which supersedes feature 003's `307` redirect.

Whole-API parity of the generated document, and byte-identity with the canonical spec, live in
`test_session_security_openapi.py`.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from fastapi import FastAPI
from google.oauth2 import id_token
from jsonschema import Draft202012Validator, FormatChecker

from app.api.deps import get_upload_storage
from app.core.config import get_settings
from app.services import demo_seed, storage_service
from tests.contract.openapi_helpers import (
    FEATURE_008_ERROR_CODES,
    FEATURE_008_OPERATIONS,
    FEATURE_008_SCHEMAS,
    error_code_enum,
    operations,
    without_error_code_enum,
)

SPECS_DIR = Path(__file__).resolve().parents[3] / "specs"
CANONICAL = SPECS_DIR / "openapi.yaml"
CONTRACT_COPY = SPECS_DIR / "005-operational-hardening-and-lifecycle" / "contracts" / "openapi.yaml"
SPEC: dict[str, Any] = yaml.safe_load(CANONICAL.read_text(encoding="utf-8"))
CONTRACT_005: dict[str, Any] = yaml.safe_load(CONTRACT_COPY.read_text(encoding="utf-8"))

SWEEP_PATH = "/api/v1/internal/maintenance/sweep"
EXPORT_PATH = "/api/v1/audits/{job_id}/export"
DEMO_PATH = "/api/v1/auth/demo"
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FEATURE_005_SCHEMAS = ["AuditExportSignedUrlResponse", "MaintenanceSweepResponse"]
OIDC_AUDIENCE = "https://quantis-api-test-uc.a.run.app"
SCHEDULER_SERVICE_ACCOUNT = "quantis-tasks-invoker@quantis-test.iam.gserviceaccount.com"
VALID_OIDC_TOKEN = "valid.cloud-scheduler.oidc-token"
OIDC_HEADERS = {"Authorization": f"Bearer {VALID_OIDC_TOKEN}"}


def assert_conforms(
    response: httpx.Response, path: str, method: str, *, check_headers: bool = True
) -> None:
    """The status code, documented headers and JSON body must all match the canonical spec."""
    documented = SPEC["paths"][path][method]["responses"]
    assert str(response.status_code) in documented, (
        f"{method.upper()} {path} returned undocumented status {response.status_code}"
    )
    operation_response = documented[str(response.status_code)]
    for header in operation_response.get("headers", {}) if check_headers else ():
        assert header in response.headers, f"documented header {header} is missing"
    assert response.headers["content-type"].split(";")[0] == "application/json"
    schema = operation_response["content"]["application/json"]["schema"]
    Draft202012Validator(
        {**schema, "components": SPEC["components"]}, format_checker=FormatChecker()
    ).validate(response.json())


# --- The canonical spec and the feature 005 copy -------------------------------------------------


def test_the_feature_005_contract_declares_19_operations_and_18_error_codes() -> None:
    codes = error_code_enum(CONTRACT_005)

    assert len(operations(CONTRACT_005)) == 19
    assert len(codes) == len(set(codes)) == 18


def test_the_feature_005_contract_is_the_canonical_spec_before_feature_008() -> None:
    assert set(operations(CONTRACT_005)) == set(operations(SPEC)) - FEATURE_008_OPERATIONS
    for path, item in CONTRACT_005["paths"].items():
        assert item == SPEC["paths"][path], path
    for key in ("openapi", "servers", "tags"):
        assert CONTRACT_005[key] == SPEC[key], key


def test_the_feature_005_schemas_equal_the_canonical_ones_before_feature_008() -> None:
    schemas, canonical = CONTRACT_005["components"]["schemas"], SPEC["components"]["schemas"]

    assert set(schemas) == set(canonical) - FEATURE_008_SCHEMAS
    for name, schema in schemas.items():
        if name == "ErrorResponse":
            assert without_error_code_enum(schema) == without_error_code_enum(canonical[name])
        else:
            assert schema == canonical[name], name
    assert error_code_enum(CONTRACT_005) == [
        code for code in error_code_enum(SPEC) if code not in FEATURE_008_ERROR_CODES
    ]
    assert CONTRACT_005["components"]["securitySchemes"] == SPEC["components"]["securitySchemes"]


def test_the_spec_declares_the_maintenance_sweep_as_an_oidc_guarded_operation() -> None:
    operation = SPEC["paths"][SWEEP_PATH]["post"]

    assert operation["operationId"] == "runMaintenanceSweep"
    assert operation["tags"] == ["maintenance"]
    assert operation["security"] == [{"BearerAuth": []}]
    assert set(operation["responses"]) == {"200", "401"}
    assert "requestBody" not in operation


def test_the_spec_declares_the_export_200_as_json_or_a_workbook_and_no_redirect() -> None:
    responses = SPEC["paths"][EXPORT_PATH]["get"]["responses"]

    assert "307" not in responses
    assert set(responses["200"]["content"]) == {"application/json", XLSX_MEDIA_TYPE}
    assert responses["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/AuditExportSignedUrlResponse"
    }


def test_the_spec_declares_the_feature_005_schemas() -> None:
    assert set(FEATURE_005_SCHEMAS) <= set(SPEC["components"]["schemas"])


# --- Live: POST /api/v1/internal/maintenance/sweep -----------------------------------------------
# Google's ID token check is monkeypatched (no network): it accepts only VALID_OIDC_TOKEN, issued
# for the configured audience to the configured service account.


@pytest.fixture(autouse=True)
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "uploads"
    monkeypatch.setenv("LOCAL_UPLOAD_DIR", str(directory))
    get_settings.cache_clear()
    return directory


@pytest.fixture
def cloud_scheduler_oidc(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLOUD_TASKS_OIDC_AUDIENCE", OIDC_AUDIENCE)
    monkeypatch.setenv("CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL", SCHEDULER_SERVICE_ACCOUNT)
    get_settings.cache_clear()

    def verify(token: str, request: object, audience: str | None = None) -> dict[str, Any]:
        if token != VALID_OIDC_TOKEN or audience != OIDC_AUDIENCE:
            raise ValueError("Could not verify token signature.")
        return {
            "iss": "https://accounts.google.com",
            "aud": audience,
            "email": SCHEDULER_SERVICE_ACCOUNT,
            "email_verified": True,
        }

    monkeypatch.setattr(id_token, "verify_oauth2_token", verify)


@pytest.mark.usefixtures("cloud_scheduler_oidc")
async def test_a_verified_sweep_conforms_to_maintenance_sweep_response(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(SWEEP_PATH, headers=OIDC_HEADERS)

    assert response.status_code == 200
    assert_conforms(response, SWEEP_PATH, "post")


@pytest.mark.usefixtures("cloud_scheduler_oidc")
@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer forged.oidc-token"}, {"Authorization": "Basic dXNlcjpwdw=="}],
    ids=["no-token", "forged-token", "basic-scheme"],
)
async def test_an_unverified_sweep_conforms_to_error_response(
    client: httpx.AsyncClient, headers: dict[str, str]
) -> None:
    response = await client.post(SWEEP_PATH, headers=headers)

    assert response.status_code == 401
    assert_conforms(response, SWEEP_PATH, "post")
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"


@pytest.mark.usefixtures("cloud_scheduler_oidc")
async def test_a_quantis_access_token_is_not_a_scheduler_token(
    client: httpx.AsyncClient,
) -> None:
    token = (await client.post(DEMO_PATH)).json()["access_token"]

    response = await client.post(SWEEP_PATH, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert_conforms(response, SWEEP_PATH, "post")


# --- Live: the JSON signed-URL export (ENV=staging/production storage) ---------------------------


class SigningStorage(storage_service.LocalStorageProvider):
    """Local files that sign download URLs, as the GCS provider does in deployed envs."""

    async def signed_download_url(
        self, key: str, *, download_filename: str, expires_seconds: int = 900
    ) -> tuple[str, datetime] | None:
        url = (
            f"https://storage.googleapis.com/quantis-uploads/{key}"
            f"?X-Goog-Algorithm=GOOG4-RSA-SHA256&X-Goog-Expires={expires_seconds}"
            "&X-Goog-Signature=0f1e2d"
        )
        return url, datetime.now(UTC) + timedelta(seconds=expires_seconds)


async def test_a_signed_export_conforms_to_audit_export_signed_url_response(
    app: FastAPI, client: httpx.AsyncClient, upload_dir: Path
) -> None:
    app.dependency_overrides[get_upload_storage] = lambda: SigningStorage(upload_dir)
    token = (await client.post(DEMO_PATH)).json()["access_token"]
    sample_id = demo_seed.SAMPLE_JOB_IDS[0]

    response = await client.get(
        f"/api/v1/audits/{sample_id}/export", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 200
    # The 200's Content-Disposition is documented for the streamed workbook (`ENV=local` only).
    assert_conforms(response, EXPORT_PATH, "get", check_headers=False)
    assert "content-disposition" not in response.headers
    assert "location" not in response.headers


async def test_a_streamed_export_is_the_documented_workbook_media_type(
    client: httpx.AsyncClient,
) -> None:
    token = (await client.post(DEMO_PATH)).json()["access_token"]
    sample_id = demo_seed.SAMPLE_JOB_IDS[0]

    response = await client.get(
        f"/api/v1/audits/{sample_id}/export", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE
    assert XLSX_MEDIA_TYPE in SPEC["paths"][EXPORT_PATH]["get"]["responses"]["200"]["content"]
    assert response.headers["content-disposition"].startswith('attachment; filename="')
    assert response.content.startswith(b"PK\x03\x04")
