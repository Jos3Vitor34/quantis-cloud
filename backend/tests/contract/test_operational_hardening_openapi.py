"""Contract tests for feature 005 (T019) against the canonical `specs/openapi.yaml`.

The feature 005 contract copy must be byte-identical to the canonical spec, which now holds 19
operations and 17 error codes. The generated `/openapi.json` must match it as a whole: exactly
the canonical operations, each structurally equal to the spec (operationId, tags, security,
request body, parameters, response codes, content and headers), exactly the canonical component
schemas (plus the app's named `ErrorCode` enum) and the same security schemes. Feature 005's own
surface is also checked live: `POST /api/v1/internal/maintenance/sweep` (`runMaintenanceSweep`,
OIDC-guarded) and the JSON signed-URL `200` of `GET /api/v1/audits/{job_id}/export`, which
supersedes feature 003's `307` redirect.

Structural constraints must match exactly; prose, `servers`, the top-level `tags` list and
`info.contact` are not compared (see test_audits_openapi.py).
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
    error_code_enum,
    generated_spec,
    normalize_schema,
    operations,
)

SPECS_DIR = Path(__file__).resolve().parents[3] / "specs"
CANONICAL = SPECS_DIR / "openapi.yaml"
CONTRACT_COPY = SPECS_DIR / "005-operational-hardening-and-lifecycle" / "contracts" / "openapi.yaml"
SPEC: dict[str, Any] = yaml.safe_load(CANONICAL.read_text(encoding="utf-8"))
SPEC_OPERATIONS = sorted(operations(SPEC))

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


def test_the_feature_005_contract_copy_is_byte_identical_to_the_canonical_spec() -> None:
    assert CONTRACT_COPY.read_bytes() == CANONICAL.read_bytes()


def test_the_canonical_spec_declares_19_operations_and_17_error_codes() -> None:
    assert len(SPEC_OPERATIONS) == 19
    assert len(error_code_enum(SPEC)) == 17
    assert len(set(error_code_enum(SPEC))) == 17


def test_backend_error_codes_are_the_canonical_ones_in_order() -> None:
    from app.core.exceptions import ErrorCode

    assert [code.value for code in ErrorCode] == error_code_enum(SPEC)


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


# --- Whole-API parity of the generated /openapi.json ---------------------------------------------


@pytest.fixture(scope="module")
def generated() -> dict[str, Any]:
    return generated_spec()


def test_generated_openapi_declares_exactly_the_canonical_operations(
    generated: dict[str, Any],
) -> None:
    assert generated["openapi"] == SPEC["openapi"]
    assert (generated["info"]["title"], generated["info"]["version"]) == (
        SPEC["info"]["title"],
        SPEC["info"]["version"],
    )
    assert sorted(operations(generated)) == SPEC_OPERATIONS


@pytest.mark.parametrize(("path", "method"), SPEC_OPERATIONS)
def test_every_generated_operation_matches_the_canonical_spec(
    path: str, method: str, generated: dict[str, Any]
) -> None:
    assert (path, method) in operations(generated), f"{method.upper()} {path} is not served"
    actual = operations(generated)[(path, method)]
    documented = SPEC["paths"][path][method]
    actual_schemas = generated["components"]["schemas"]
    spec_schemas = SPEC["components"]["schemas"]

    for key in ("operationId", "tags", "security"):
        assert actual.get(key) == documented.get(key), key
    assert normalize_schema(actual.get("requestBody"), actual_schemas) == normalize_schema(
        documented.get("requestBody"), spec_schemas
    )
    assert normalize_schema(actual.get("parameters", []), actual_schemas) == normalize_schema(
        documented.get("parameters", []), spec_schemas
    )
    assert set(actual["responses"]) == set(documented["responses"])
    for status_code, response in documented["responses"].items():
        produced = actual["responses"][status_code]
        assert normalize_schema(produced.get("content"), actual_schemas) == normalize_schema(
            response.get("content"), spec_schemas
        ), status_code
        assert normalize_schema(produced.get("headers"), actual_schemas) == normalize_schema(
            response.get("headers"), spec_schemas
        ), status_code


def test_generated_component_schemas_are_exactly_the_canonical_ones(
    generated: dict[str, Any],
) -> None:
    # ErrorCode is the app's named enum, which the spec inlines in ErrorResponse.
    actual = generated["components"]["schemas"]
    canonical = SPEC["components"]["schemas"]

    assert set(actual) - {"ErrorCode"} == set(canonical)
    for name in canonical:
        assert normalize_schema(actual[name], actual) == normalize_schema(
            canonical[name], canonical
        ), name


def test_generated_security_schemes_match_the_canonical_spec(generated: dict[str, Any]) -> None:
    assert normalize_schema(generated["components"]["securitySchemes"], {}) == normalize_schema(
        SPEC["components"]["securitySchemes"], {}
    )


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
