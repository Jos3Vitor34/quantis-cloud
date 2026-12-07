"""Contract tests for feature 003 (`specs/003-executive-reporting-engine/contracts/openapi.yaml`).

The feature 003 contract copy (`SPEC`) must be the exact feature 001 + 002 + 003 subset of the
canonical `specs/openapi.yaml` (`CANONICAL_SPEC`), which has since grown feature 004's
operations and schemas; those are checked in `test_batch_anomaly_openapi.py`. Phase 3 (US1, T010)
covers `GET /api/v1/audits/{job_id}/executive-report`: live responses are validated against the
spec, and the generated `/openapi.json` must declare the operation and its schemas exactly as the
spec does. Phase 4 (US2, T018) adds `GET /api/v1/audits/{job_id}/export`. Phase 5 (US3, T026)
adds the internal Cloud Tasks operation `POST /api/v1/internal/tasks/audit-jobs/{job_id}` and
parity of the generated `/openapi.json` with this slice: every contract operation and component
schema is declared, structurally equal to the spec, and nothing outside the canonical spec is.

Feature 005 (T019) superseded the export's `307` redirect with a JSON `200`
(`AuditExportSignedUrlResponse`). The feature 003 copy keeps the old operation, so for the export
the generated document is compared with the canonical spec instead (see
`SUPERSEDED_BY_FEATURE_005`).
"""

import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from fastapi import FastAPI
from google.oauth2 import id_token
from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import decode_access_token
from app.models import AuditJob
from app.models.audit_job import AuditJobStatus
from app.services import audit_service
from tests.contract.openapi_helpers import (
    error_code_enum,
    generated_spec,
    normalize_schema,
    operations,
    referenced_schemas,
)
from tests.utils import build_app

SPECS_DIR = Path(__file__).resolve().parents[3] / "specs"
CANONICAL_SPEC: dict[str, Any] = yaml.safe_load(
    (SPECS_DIR / "openapi.yaml").read_text(encoding="utf-8")
)
FEATURE_002_CONTRACT = SPECS_DIR / "002-spreadsheet-audit-engine" / "contracts" / "openapi.yaml"
FEATURE_003_CONTRACT = SPECS_DIR / "003-executive-reporting-engine" / "contracts" / "openapi.yaml"
# The feature 003 contract; the live-response and operation checks below are scoped to it.
SPEC: dict[str, Any] = yaml.safe_load(FEATURE_003_CONTRACT.read_text(encoding="utf-8"))
SAMPLE_LEDGER = Path(__file__).resolve().parents[3] / "sample_data" / "demo_ledger_anomalies.csv"

AUDITS_PATH = "/api/v1/audits"
EXECUTIVE_REPORT_PATH = "/api/v1/audits/{job_id}/executive-report"
DEMO_PATH = "/api/v1/auth/demo"
REGISTER_PATH = "/api/v1/auth/register"
LOGIN_PATH = "/api/v1/auth/login"
UNKNOWN_JOB_ID = "00000000-0000-4000-8000-000000000000"
EXECUTIVE_SCHEMAS = [
    "ExecutiveSeverityBreakdown",
    "ExecutiveKeyPattern",
    "ExecutiveRemediationAction",
    "ExecutiveReportResponse",
]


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


def executive_report_url(job_id: str | uuid.UUID) -> str:
    return f"{AUDITS_PATH}/{job_id}/executive-report"


@pytest.fixture(autouse=True)
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "uploads"
    monkeypatch.setenv("LOCAL_UPLOAD_DIR", str(directory))
    get_settings.cache_clear()
    return directory


async def demo_headers(client: httpx.AsyncClient) -> dict[str, str]:
    token = (await client.post(DEMO_PATH)).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def standard_headers(client: httpx.AsyncClient) -> dict[str, str]:
    credentials = {
        "email": f"contract-003-{uuid.uuid4().hex[:8]}@quantis.io",
        "password": "Audit2026!",
    }
    assert (await client.post(REGISTER_PATH, json=credentials)).status_code == 201
    token = (await client.post(LOGIN_PATH, json=credentials)).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def completed_job(client: httpx.AsyncClient) -> tuple[dict[str, str], str]:
    """A standard user's job for the reference ledger, audited before the upload returns."""
    headers = await standard_headers(client)
    response = await client.post(
        AUDITS_PATH,
        headers=headers,
        files={"file": ("ledger.csv", SAMPLE_LEDGER.read_bytes(), "text/csv")},
    )
    assert response.status_code == 202
    assert response.json()["status"] == "PENDING"
    return headers, response.json()["id"]


async def job_in_status(
    client: httpx.AsyncClient, db_session: AsyncSession, status: AuditJobStatus
) -> tuple[dict[str, str], uuid.UUID]:
    """A job of a standard user, written straight to the database in `status`."""
    headers = await standard_headers(client)
    owner_id = decode_access_token(headers["Authorization"].removeprefix("Bearer ")).sub
    job = AuditJob(
        user_id=owner_id,
        is_sample=False,
        filename="ledger.csv",
        file_format="CSV",
        file_size_bytes=100,
        status=status,
        anomaly_count=0,
        error_message="The spreadsheet has no data rows." if status == "FAILED" else None,
    )
    db_session.add(job)
    await db_session.flush()
    return headers, job.id


# --- Live responses vs the spec ----------------------------------------------------------------


async def test_executive_report_conforms_to_executive_report_response(
    client: httpx.AsyncClient,
) -> None:
    headers, job_id = await completed_job(client)

    response = await client.get(executive_report_url(job_id), headers=headers)

    assert response.status_code == 200
    assert_conforms(response, EXECUTIVE_REPORT_PATH, "get")
    assert response.json()["job_id"] == job_id


async def test_a_forced_executive_report_conforms_to_executive_report_response(
    client: httpx.AsyncClient,
) -> None:
    headers, job_id = await completed_job(client)

    response = await client.get(
        executive_report_url(job_id), headers=headers, params={"force": "true"}
    )

    assert response.status_code == 200
    assert_conforms(response, EXECUTIVE_REPORT_PATH, "get")


@pytest.mark.parametrize(
    "sample_index", [pytest.param(0, id="first-sample"), pytest.param(1, id="second-sample")]
)
async def test_sample_audit_executive_reports_conform_to_executive_report_response(
    sample_index: int, client: httpx.AsyncClient
) -> None:
    headers = await demo_headers(client)
    sample_id = (await client.get(AUDITS_PATH, headers=headers)).json()["items"][sample_index]["id"]

    response = await client.get(executive_report_url(sample_id), headers=headers)

    assert response.status_code == 200
    assert_conforms(response, EXECUTIVE_REPORT_PATH, "get")


@pytest.mark.parametrize(
    ("job_id", "with_token", "status_code"),
    [
        pytest.param(UNKNOWN_JOB_ID, False, 401, id="no-token"),
        pytest.param(UNKNOWN_JOB_ID, True, 404, id="unknown-job"),
        pytest.param("not-a-uuid", True, 422, id="malformed-id"),
    ],
)
async def test_executive_report_errors_conform_to_error_response(
    job_id: str, with_token: bool, status_code: int, client: httpx.AsyncClient
) -> None:
    headers = await demo_headers(client) if with_token else {}

    response = await client.get(executive_report_url(job_id), headers=headers)

    assert response.status_code == status_code
    assert_conforms(response, EXECUTIVE_REPORT_PATH, "get")


async def test_a_missing_job_is_reported_as_audit_job_not_found(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get(
        executive_report_url(UNKNOWN_JOB_ID), headers=await demo_headers(client)
    )

    assert response.json() == {
        "detail": "Audit job not found.",
        "error_code": "AUDIT_JOB_NOT_FOUND",
    }


@pytest.mark.parametrize("force", ["maybe", "2"])
async def test_an_invalid_force_flag_conforms_to_error_response(
    force: str, client: httpx.AsyncClient
) -> None:
    headers, job_id = await completed_job(client)

    response = await client.get(
        executive_report_url(job_id), headers=headers, params={"force": force}
    )

    assert response.status_code == 422
    assert_conforms(response, EXECUTIVE_REPORT_PATH, "get")
    assert response.json()["error_code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("status", ["PENDING", "PROCESSING", "FAILED"])
async def test_an_unfinished_job_conforms_to_error_response(
    status: AuditJobStatus, client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    headers, job_id = await job_in_status(client, db_session, status)

    response = await client.get(executive_report_url(job_id), headers=headers)

    assert response.status_code == 409
    assert_conforms(response, EXECUTIVE_REPORT_PATH, "get")
    assert response.json() == {
        "detail": "Audit job has not completed processing yet.",
        "error_code": "AUDIT_JOB_NOT_COMPLETED",
    }


async def test_a_pending_upload_conforms_to_error_response(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def do_not_process(job_id: uuid.UUID) -> None:
        return None

    monkeypatch.setattr(audit_service, "process_audit_job", do_not_process)
    headers, job_id = await completed_job(client)

    response = await client.get(executive_report_url(job_id), headers=headers)

    assert response.status_code == 409
    assert_conforms(response, EXECUTIVE_REPORT_PATH, "get")


async def test_the_generation_rate_limit_conforms_to_error_response_with_retry_after(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUDIT_REPORT_RATE_LIMIT_PER_HOUR", "1")
    get_settings.cache_clear()
    app: FastAPI = build_app(db_session)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers, job_id = await completed_job(client)
        first = await client.get(executive_report_url(job_id), headers=headers)
        response = await client.get(
            executive_report_url(job_id), headers=headers, params={"force": "true"}
        )

    assert first.status_code == 200
    assert response.status_code == 429
    assert_conforms(response, EXECUTIVE_REPORT_PATH, "get")
    assert response.json()["error_code"] == "AUDIT_REPORT_RATE_LIMITED"
    assert int(response.headers["Retry-After"]) > 0


# --- The generated /openapi.json vs the spec ---------------------------------------------------


@pytest.fixture(scope="module")
def generated() -> dict[str, Any]:
    return generated_spec()


def test_generated_openapi_declares_the_executive_report_operation(
    generated: dict[str, Any],
) -> None:
    operation = operations(generated)[(EXECUTIVE_REPORT_PATH, "get")]
    documented = SPEC["paths"][EXECUTIVE_REPORT_PATH]["get"]

    for key in ("operationId", "tags", "security"):
        assert operation.get(key) == documented.get(key), key


def test_generated_executive_report_operation_matches_the_spec(
    generated: dict[str, Any],
) -> None:
    actual = operations(generated)[(EXECUTIVE_REPORT_PATH, "get")]
    documented = SPEC["paths"][EXECUTIVE_REPORT_PATH]["get"]
    actual_schemas = generated["components"]["schemas"]
    spec_schemas = SPEC["components"]["schemas"]

    assert "requestBody" not in actual
    assert normalize_schema(actual.get("parameters", []), actual_schemas) == normalize_schema(
        documented["parameters"], spec_schemas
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


@pytest.mark.parametrize("name", EXECUTIVE_SCHEMAS)
def test_generated_executive_component_schemas_match_the_spec_structurally(
    name: str, generated: dict[str, Any]
) -> None:
    schemas = generated["components"]["schemas"]
    canonical = SPEC["components"]["schemas"]

    assert normalize_schema(schemas[name], schemas) == normalize_schema(canonical[name], canonical)


def test_the_internal_llm_schema_is_not_part_of_the_public_api(
    generated: dict[str, Any],
) -> None:
    # LLMExecutiveSynthesis (with data-model.md's length bounds) is only Vertex AI's
    # response_schema; the public payload is ExecutiveReportResponse.
    assert "LLMExecutiveSynthesis" not in generated["components"]["schemas"]


# --- Phase 4 / US2 (T018): GET /api/v1/audits/{job_id}/export ----------------------------------
# ENV=local streams the workbook (200). The production 307 redirect to a GCS Signed URL needs
# `StorageProvider.signed_download_url` (T029); its live check is T028. Here the generated
# /openapi.json must still declare the 307 and its headers exactly as the spec does.

EXPORT_PATH = "/api/v1/audits/{job_id}/export"
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def export_url(job_id: str | uuid.UUID) -> str:
    return f"{AUDITS_PATH}/{job_id}/export"


def assert_workbook_conforms(response: httpx.Response) -> None:
    """A documented 200: the xlsx media type, the documented headers, and a zip body."""
    documented = SPEC["paths"][EXPORT_PATH]["get"]["responses"]["200"]
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE
    assert set(documented["content"]) == {XLSX_MEDIA_TYPE}
    for header in documented["headers"]:
        assert header in response.headers, f"documented header {header} is missing"
    assert response.content.startswith(b"PK\x03\x04")


async def test_an_export_streams_the_workbook_as_an_attachment(client: httpx.AsyncClient) -> None:
    headers, job_id = await completed_job(client)

    response = await client.get(export_url(job_id), headers=headers)

    assert_workbook_conforms(response)
    assert response.headers["content-disposition"] == (
        'attachment; filename="ledger_audit_report.xlsx"'
    )


@pytest.mark.parametrize(
    "sample_filename",
    ["Q3_2026_Accounts_Payable_Ledger.xlsx", "FY2026_Travel_Expense_Reimbursements.csv"],
)
async def test_sample_audit_exports_conform_to_the_spec(
    sample_filename: str, client: httpx.AsyncClient
) -> None:
    headers = await demo_headers(client)
    items = (await client.get(AUDITS_PATH, headers=headers)).json()["items"]
    sample_id = next(item["id"] for item in items if item["filename"] == sample_filename)

    response = await client.get(export_url(sample_id), headers=headers)

    assert_workbook_conforms(response)
    stem = sample_filename.rsplit(".", 1)[0]
    assert response.headers["content-disposition"] == (
        f'attachment; filename="{stem}_audit_report.xlsx"'
    )


@pytest.mark.parametrize(
    ("job_id", "with_token", "status_code"),
    [
        pytest.param(UNKNOWN_JOB_ID, False, 401, id="no-token"),
        pytest.param(UNKNOWN_JOB_ID, True, 404, id="unknown-job"),
        pytest.param("not-a-uuid", True, 422, id="malformed-id"),
    ],
)
async def test_export_errors_conform_to_error_response(
    job_id: str, with_token: bool, status_code: int, client: httpx.AsyncClient
) -> None:
    headers = await demo_headers(client) if with_token else {}

    response = await client.get(export_url(job_id), headers=headers)

    assert response.status_code == status_code
    assert_conforms(response, EXPORT_PATH, "get")


async def test_a_missing_export_job_is_reported_as_audit_job_not_found(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get(export_url(UNKNOWN_JOB_ID), headers=await demo_headers(client))

    assert response.json() == {
        "detail": "Audit job not found.",
        "error_code": "AUDIT_JOB_NOT_FOUND",
    }


@pytest.mark.parametrize("status", ["PENDING", "PROCESSING", "FAILED"])
async def test_exporting_an_unfinished_job_conforms_to_error_response(
    status: AuditJobStatus, client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    headers, job_id = await job_in_status(client, db_session, status)

    response = await client.get(export_url(job_id), headers=headers)

    assert response.status_code == 409
    assert_conforms(response, EXPORT_PATH, "get")
    assert response.json() == {
        "detail": "Audit job has not completed processing yet.",
        "error_code": "AUDIT_JOB_NOT_COMPLETED",
    }


def test_generated_openapi_declares_the_export_operation(generated: dict[str, Any]) -> None:
    operation = operations(generated)[(EXPORT_PATH, "get")]
    documented = SPEC["paths"][EXPORT_PATH]["get"]

    for key in ("operationId", "tags", "security"):
        assert operation.get(key) == documented.get(key), key


def test_generated_export_operation_matches_the_spec(generated: dict[str, Any]) -> None:
    # The canonical (feature 005) export: the 307 of the feature 003 copy was superseded.
    actual = operations(generated)[(EXPORT_PATH, "get")]
    documented = CANONICAL_SPEC["paths"][EXPORT_PATH]["get"]
    actual_schemas = generated["components"]["schemas"]
    spec_schemas = CANONICAL_SPEC["components"]["schemas"]

    assert "requestBody" not in actual
    assert normalize_schema(actual.get("parameters", []), actual_schemas) == normalize_schema(
        documented["parameters"], spec_schemas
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


# --- Phase 5 / US3 (T026): POST /api/v1/internal/tasks/audit-jobs/{job_id} -----------------------
# Google's ID token check is monkeypatched (no network): it accepts only VALID_OIDC_TOKEN, issued
# for the configured audience to the configured Cloud Tasks service account.

TASK_PATH = "/api/v1/internal/tasks/audit-jobs/{job_id}"
OIDC_AUDIENCE = "https://quantis-api-test-uc.a.run.app"
TASKS_SERVICE_ACCOUNT = "quantis-tasks-invoker@quantis-test.iam.gserviceaccount.com"
VALID_OIDC_TOKEN = "valid.cloud-tasks.oidc-token"


def task_url(job_id: str | uuid.UUID) -> str:
    return f"/api/v1/internal/tasks/audit-jobs/{job_id}"


@pytest.fixture
def cloud_tasks_oidc(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLOUD_TASKS_OIDC_AUDIENCE", OIDC_AUDIENCE)
    monkeypatch.setenv("CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL", TASKS_SERVICE_ACCOUNT)
    get_settings.cache_clear()

    def verify(token: str, request: object, audience: str | None = None) -> dict[str, Any]:
        if token != VALID_OIDC_TOKEN or audience != OIDC_AUDIENCE:
            raise ValueError("Could not verify token signature.")
        return {
            "iss": "https://accounts.google.com",
            "aud": audience,
            "email": TASKS_SERVICE_ACCOUNT,
            "email_verified": True,
        }

    monkeypatch.setattr(id_token, "verify_oauth2_token", verify)


OIDC_HEADERS = {"Authorization": f"Bearer {VALID_OIDC_TOKEN}"}


@pytest.mark.usefixtures("cloud_tasks_oidc")
async def test_a_verified_task_delivery_conforms_to_message_response(
    client: httpx.AsyncClient,
) -> None:
    # An unknown (or already claimed) job is skipped idempotently, so Cloud Tasks stops retrying.
    response = await client.post(task_url(UNKNOWN_JOB_ID), headers=OIDC_HEADERS)

    assert response.status_code == 200
    assert_conforms(response, TASK_PATH, "post")
    assert response.json() == {"message": "Audit job task processed."}


@pytest.mark.usefixtures("cloud_tasks_oidc")
@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="no-token"),
        pytest.param({"Authorization": "Bearer forged.oidc.token"}, id="forged-token"),
        pytest.param({"Authorization": f"Basic {VALID_OIDC_TOKEN}"}, id="not-bearer"),
    ],
)
async def test_unverified_task_deliveries_conform_to_error_response(
    headers: dict[str, str], client: httpx.AsyncClient
) -> None:
    response = await client.post(task_url(UNKNOWN_JOB_ID), headers=headers)

    assert response.status_code == 401
    assert_conforms(response, TASK_PATH, "post")
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"


@pytest.mark.usefixtures("cloud_tasks_oidc")
async def test_a_quantis_access_token_is_not_a_cloud_tasks_token(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(task_url(UNKNOWN_JOB_ID), headers=await demo_headers(client))

    assert response.status_code == 401
    assert_conforms(response, TASK_PATH, "post")
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"


@pytest.mark.usefixtures("cloud_tasks_oidc")
async def test_a_malformed_task_job_id_conforms_to_error_response(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(task_url("not-a-uuid"), headers=OIDC_HEADERS)

    assert response.status_code == 422
    assert_conforms(response, TASK_PATH, "post")
    assert response.json()["error_code"] == "VALIDATION_ERROR"


def test_generated_openapi_declares_the_task_operation(generated: dict[str, Any]) -> None:
    operation = operations(generated)[(TASK_PATH, "post")]
    documented = SPEC["paths"][TASK_PATH]["post"]

    for key in ("operationId", "tags", "security"):
        assert operation.get(key) == documented.get(key), key


# --- Feature 004 T004: the feature 003 contract is the exact 001 + 002 + 003 subset --------------
#
# The canonical spec grew feature 004's operations, schemas and error codes; the feature 003 copy
# keeps only features 001 to 003. Whole-API parity with the canonical spec lives in the feature
# 004 contract module.

FEATURE_002_CONTRACT_OPERATIONS = sorted(
    operations(yaml.safe_load(FEATURE_002_CONTRACT.read_text(encoding="utf-8")))
)
# Feature 003's own operations: the executive report (US1), the export (US2), the worker (US3).
FEATURE_003_OPERATIONS = sorted(
    [(EXECUTIVE_REPORT_PATH, "get"), (EXPORT_PATH, "get"), (TASK_PATH, "post")]
)
SPEC_OPERATIONS = sorted(operations(SPEC))
# Operations whose feature 003 shape a later feature replaced in the canonical spec.
SUPERSEDED_BY_FEATURE_005 = {(EXPORT_PATH, "get")}


def test_the_feature_003_contract_declares_exactly_the_feature_001_to_003_operations() -> None:
    assert sorted(FEATURE_002_CONTRACT_OPERATIONS + FEATURE_003_OPERATIONS) == SPEC_OPERATIONS
    assert set(SPEC_OPERATIONS) <= set(operations(CANONICAL_SPEC))


def test_the_feature_003_contract_paths_equal_the_canonical_ones() -> None:
    superseded_paths = {path for path, _method in SUPERSEDED_BY_FEATURE_005}
    for path, item in SPEC["paths"].items():
        if path not in superseded_paths:
            assert item == CANONICAL_SPEC["paths"][path], path


def test_the_feature_003_export_documents_the_307_that_feature_005_superseded() -> None:
    old = SPEC["paths"][EXPORT_PATH]["get"]["responses"]
    new = CANONICAL_SPEC["paths"][EXPORT_PATH]["get"]["responses"]

    assert "307" in old
    assert "307" not in new
    assert new["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/AuditExportSignedUrlResponse"
    }


def test_the_feature_003_contract_shares_the_canonical_version_info_servers_and_security() -> None:
    assert SPEC["openapi"] == CANONICAL_SPEC["openapi"]
    assert (SPEC["info"]["title"], SPEC["info"]["version"]) == (
        CANONICAL_SPEC["info"]["title"],
        CANONICAL_SPEC["info"]["version"],
    )
    assert SPEC["servers"] == CANONICAL_SPEC["servers"]
    assert SPEC["components"]["securitySchemes"] == CANONICAL_SPEC["components"]["securitySchemes"]


def test_the_feature_003_contract_declares_exactly_the_schemas_its_paths_reference() -> None:
    reachable = referenced_schemas(SPEC["paths"], CANONICAL_SPEC["components"]["schemas"], set())

    assert set(SPEC["components"]["schemas"]) == reachable
    assert set(EXECUTIVE_SCHEMAS) <= reachable
    assert reachable <= set(CANONICAL_SPEC["components"]["schemas"])


def test_feature_003_schemas_equal_the_canonical_ones_apart_from_the_error_code_enum() -> None:
    canonical = CANONICAL_SPEC["components"]["schemas"]

    def without_error_code_enum(schema: dict[str, Any]) -> dict[str, Any]:
        properties = dict(schema["properties"])
        properties["error_code"] = {
            key: value for key, value in properties["error_code"].items() if key != "enum"
        }
        return {**schema, "properties": properties}

    for name, schema in SPEC["components"]["schemas"].items():
        if name == "ErrorResponse":
            assert without_error_code_enum(schema) == without_error_code_enum(canonical[name])
        else:
            assert schema == canonical[name], name


def test_feature_003_error_codes_are_an_ordered_subset_of_the_canonical_ones() -> None:
    codes = error_code_enum(SPEC)
    canonical_codes = error_code_enum(CANONICAL_SPEC)

    assert set(codes) <= set(canonical_codes)
    assert codes == [code for code in canonical_codes if code in codes]


def test_feature_003_error_codes_are_all_backend_error_codes() -> None:
    from app.core.exceptions import ErrorCode

    assert set(error_code_enum(SPEC)) <= {code.value for code in ErrorCode}


def test_backend_error_codes_are_the_canonical_ones_in_order() -> None:
    from app.core.exceptions import ErrorCode

    assert [code.value for code in ErrorCode] == error_code_enum(CANONICAL_SPEC)


# --- Parity of the generated /openapi.json with the feature 003 contract (T026, T032) -----------
# Structural constraints must match exactly; prose, `servers` and `info.contact` are not compared
# (see test_audits_openapi.py).


def test_generated_openapi_declares_every_feature_003_contract_operation(
    generated: dict[str, Any],
) -> None:
    assert generated["openapi"] == SPEC["openapi"]
    assert (generated["info"]["title"], generated["info"]["version"]) == (
        SPEC["info"]["title"],
        SPEC["info"]["version"],
    )
    assert set(SPEC_OPERATIONS) <= set(operations(generated))


def test_generated_openapi_declares_only_canonical_operations(
    generated: dict[str, Any],
) -> None:
    assert set(operations(generated)) <= set(operations(CANONICAL_SPEC))


@pytest.mark.parametrize(("path", "method"), SPEC_OPERATIONS)
def test_every_generated_operation_matches_the_feature_003_contract(
    path: str, method: str, generated: dict[str, Any]
) -> None:
    actual = operations(generated)[(path, method)]
    contract = CANONICAL_SPEC if (path, method) in SUPERSEDED_BY_FEATURE_005 else SPEC
    documented = contract["paths"][path][method]
    actual_schemas = generated["components"]["schemas"]
    spec_schemas = contract["components"]["schemas"]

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


def test_generated_component_schemas_match_the_feature_003_contract_ones(
    generated: dict[str, Any],
) -> None:
    # Compared with the canonical spec: the app has one ErrorResponse carrying every feature's
    # error codes, while the feature 003 copy lists only the 001 to 003 ones (checked above).
    # ErrorCode is the app's named enum, which the spec inlines in ErrorResponse.
    actual = generated["components"]["schemas"]
    canonical = CANONICAL_SPEC["components"]["schemas"]

    assert set(SPEC["components"]["schemas"]) <= set(actual)
    assert set(actual) - {"ErrorCode"} <= set(canonical)
    for name in SPEC["components"]["schemas"]:
        assert normalize_schema(actual[name], actual) == normalize_schema(
            canonical[name], canonical
        ), name


def test_generated_security_schemes_match_the_feature_003_contract(
    generated: dict[str, Any],
) -> None:
    assert normalize_schema(generated["components"]["securitySchemes"], {}) == normalize_schema(
        SPEC["components"]["securitySchemes"], {}
    )
