"""Contract tests for the feature 002 slice of the API (`/api/v1/audits*`).

Live responses are validated against `specs/002-spreadsheet-audit-engine/contracts/openapi.yaml`
(`SPEC`), which must be the exact feature 001 + 002 subset of the canonical `specs/openapi.yaml`
(`CANONICAL_SPEC`). Later features' operations (feature 003's executive report, export and
internal task endpoints) are checked in their own contract module. Phase 3 (US1) covers
`POST /api/v1/audits`; the polling and report operations are added with US3 (T030).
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
FEATURE_001_CONTRACT = SPECS_DIR / "001-auth-and-demo-session" / "contracts" / "openapi.yaml"
FEATURE_002_CONTRACT = SPECS_DIR / "002-spreadsheet-audit-engine" / "contracts" / "openapi.yaml"
# The feature 002 contract; the live-response and operation checks below are scoped to it.
SPEC: dict[str, Any] = yaml.safe_load(FEATURE_002_CONTRACT.read_text(encoding="utf-8"))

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
    # ErrorCode is the app's named enum, which the spec inlines in ErrorResponse. Compared with
    # the canonical spec, since the app also serves later features' schemas.
    assert set(generated["components"]["schemas"]) <= set(
        CANONICAL_SPEC["components"]["schemas"]
    ) | {"ErrorCode"}


# --- US3 (T030): polling, listing and report retrieval ----------------------------------------

JOB_PATH = "/api/v1/audits/{job_id}"
REPORT_PATH = "/api/v1/audits/{job_id}/report"
REGISTER_PATH = "/api/v1/auth/register"
LOGIN_PATH = "/api/v1/auth/login"
SAMPLE_LEDGER = Path(__file__).resolve().parents[3] / "sample_data" / "demo_ledger_anomalies.csv"
US3_OPERATIONS = [(AUDITS_PATH, "get"), (JOB_PATH, "get"), (REPORT_PATH, "get")]
UNKNOWN_JOB_ID = "00000000-0000-4000-8000-000000000000"


async def standard_headers(client: httpx.AsyncClient) -> dict[str, str]:
    credentials = {"email": "contract-us3@quantis.io", "password": "Audit2026!"}
    assert (await client.post(REGISTER_PATH, json=credentials)).status_code == 201
    token = (await client.post(LOGIN_PATH, json=credentials)).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def completed_job(client: httpx.AsyncClient) -> tuple[dict[str, str], str]:
    """A standard user's job for the reference ledger, audited before the upload returns."""
    headers = await standard_headers(client)
    response = await client.post(
        AUDITS_PATH, headers=headers, **upload("ledger.csv", SAMPLE_LEDGER.read_bytes())
    )
    assert response.status_code == 202
    return headers, response.json()["id"]


async def test_job_list_conforms_to_audit_job_list_response(client: httpx.AsyncClient) -> None:
    headers, _ = await completed_job(client)

    response = await client.get(AUDITS_PATH, headers=headers)

    assert response.status_code == 200
    assert_conforms(response, AUDITS_PATH, "get")
    assert response.json()["total"] == 1


async def test_demo_job_list_with_sample_audits_conforms(client: httpx.AsyncClient) -> None:
    response = await client.get(AUDITS_PATH, headers=await demo_headers(client))

    assert response.status_code == 200
    assert_conforms(response, AUDITS_PATH, "get")
    assert [item["is_sample"] for item in response.json()["items"]] == [True, True]


async def test_job_list_without_a_token_conforms_to_error_response(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get(AUDITS_PATH)

    assert response.status_code == 401
    assert_conforms(response, AUDITS_PATH, "get")


async def test_job_status_conforms_to_audit_job_response(client: httpx.AsyncClient) -> None:
    headers, job_id = await completed_job(client)

    response = await client.get(f"{AUDITS_PATH}/{job_id}", headers=headers)

    assert response.status_code == 200
    assert_conforms(response, JOB_PATH, "get")
    assert response.json()["status"] == "COMPLETED"


@pytest.mark.parametrize(
    ("job_id", "with_token", "status_code"),
    [
        pytest.param(UNKNOWN_JOB_ID, False, 401, id="no-token"),
        pytest.param(UNKNOWN_JOB_ID, True, 404, id="unknown-job"),
        pytest.param("not-a-uuid", True, 422, id="malformed-id"),
    ],
)
async def test_job_status_errors_conform_to_error_response(
    job_id: str, with_token: bool, status_code: int, client: httpx.AsyncClient
) -> None:
    headers = await demo_headers(client) if with_token else {}

    response = await client.get(f"{AUDITS_PATH}/{job_id}", headers=headers)

    assert response.status_code == status_code
    assert_conforms(response, JOB_PATH, "get")


async def test_report_conforms_to_audit_report_response(client: httpx.AsyncClient) -> None:
    headers, job_id = await completed_job(client)

    response = await client.get(f"{AUDITS_PATH}/{job_id}/report", headers=headers)

    assert response.status_code == 200
    assert_conforms(response, REPORT_PATH, "get")
    body = response.json()
    assert body["metadata_summary"] is not None
    assert (body["total_anomalies"], body["limit"], body["offset"]) == (12, 100, 0)


async def test_filtered_report_conforms_to_audit_report_response(
    client: httpx.AsyncClient,
) -> None:
    headers, job_id = await completed_job(client)

    response = await client.get(
        f"{AUDITS_PATH}/{job_id}/report",
        headers=headers,
        params={"anomaly_type": "MISSING_VALUE", "severity": "LOW", "limit": 1, "offset": 1},
    )

    assert response.status_code == 200
    assert_conforms(response, REPORT_PATH, "get")


@pytest.mark.parametrize(
    "sample_index", [pytest.param(0, id="first-sample"), pytest.param(1, id="second-sample")]
)
async def test_sample_audit_reports_conform_to_audit_report_response(
    sample_index: int, client: httpx.AsyncClient
) -> None:
    headers = await demo_headers(client)
    sample_id = (await client.get(AUDITS_PATH, headers=headers)).json()["items"][sample_index]["id"]

    response = await client.get(
        f"{AUDITS_PATH}/{sample_id}/report", headers=headers, params={"limit": 1000}
    )

    assert response.status_code == 200
    assert_conforms(response, REPORT_PATH, "get")


@pytest.mark.parametrize(
    "params",
    [
        pytest.param({"anomaly_type": "NOT_A_TYPE"}, id="anomaly-type"),
        pytest.param({"severity": "SEVERE"}, id="severity"),
        pytest.param({"limit": 0}, id="limit-below-minimum"),
        pytest.param({"limit": 1001}, id="limit-above-maximum"),
        pytest.param({"offset": -1}, id="negative-offset"),
        pytest.param({"limit": "ten"}, id="limit-not-an-integer"),
    ],
)
async def test_invalid_report_query_parameters_conform_to_error_response(
    params: dict[str, Any], client: httpx.AsyncClient
) -> None:
    headers, job_id = await completed_job(client)

    response = await client.get(f"{AUDITS_PATH}/{job_id}/report", headers=headers, params=params)

    assert response.status_code == 422
    assert_conforms(response, REPORT_PATH, "get")
    assert response.json()["error_code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize(
    ("job_id", "with_token", "status_code"),
    [
        pytest.param(UNKNOWN_JOB_ID, False, 401, id="no-token"),
        pytest.param(UNKNOWN_JOB_ID, True, 404, id="unknown-job"),
        pytest.param("not-a-uuid", True, 422, id="malformed-id"),
    ],
)
async def test_report_errors_conform_to_error_response(
    job_id: str, with_token: bool, status_code: int, client: httpx.AsyncClient
) -> None:
    headers = await demo_headers(client) if with_token else {}

    response = await client.get(f"{AUDITS_PATH}/{job_id}/report", headers=headers)

    assert response.status_code == status_code
    assert_conforms(response, REPORT_PATH, "get")


async def test_a_missing_job_is_reported_as_audit_job_not_found(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get(
        f"{AUDITS_PATH}/{UNKNOWN_JOB_ID}", headers=await demo_headers(client)
    )

    assert response.json() == {
        "detail": "Audit job not found.",
        "error_code": "AUDIT_JOB_NOT_FOUND",
    }


# --- The generated /openapi.json vs the canonical US3 operations -------------------------------


@pytest.mark.parametrize(("path", "method"), US3_OPERATIONS)
def test_generated_openapi_declares_the_us3_operations(
    path: str, method: str, generated: dict[str, Any]
) -> None:
    operation = operations(generated)[(path, method)]

    assert operation["operationId"] == SPEC["paths"][path][method]["operationId"]
    assert operation.get("security") == SPEC["paths"][path][method]["security"]


@pytest.mark.parametrize(("path", "method"), US3_OPERATIONS)
def test_generated_us3_operations_document_the_spec_responses(
    path: str, method: str, generated: dict[str, Any]
) -> None:
    operation = operations(generated)[(path, method)]
    documented = SPEC["paths"][path][method]["responses"]

    assert set(operation["responses"]) == set(documented)
    for status_code, response in documented.items():
        actual = operation["responses"][status_code]["content"]["application/json"]["schema"]
        assert actual == response["content"]["application/json"]["schema"], status_code


@pytest.mark.parametrize(("path", "method"), US3_OPERATIONS)
def test_generated_us3_parameters_match_the_spec(
    path: str, method: str, generated: dict[str, Any]
) -> None:
    def by_name(spec: dict[str, Any], node: list[dict[str, Any]]) -> dict[str, Any]:
        components = spec["components"]["schemas"]
        return {
            param["name"]: {**param, "schema": normalize_schema(param["schema"], components)}
            for param in node
        }

    actual = operations(generated)[(path, method)].get("parameters", [])
    documented = SPEC["paths"][path][method].get("parameters", [])

    assert by_name(generated, actual) == by_name(SPEC, documented)


@pytest.mark.parametrize(
    "name",
    [
        "AuditJobListResponse",
        "AuditReportResponse",
        "AuditMetadataSummary",
        "AnomalyResponse",
        "ColumnProfile",
        "BenfordColumnAnalysis",
        "BenfordDigitStat",
    ],
)
def test_generated_us3_component_schemas_match_the_spec_structurally(
    name: str, generated: dict[str, Any]
) -> None:
    schemas = generated["components"]["schemas"]
    canonical = SPEC["components"]["schemas"]

    assert normalize_schema(schemas[name], schemas) == normalize_schema(canonical[name], canonical)


# --- T040 / T004: the feature 002 contract is the exact 001 + 002 subset of the canonical spec ---
#
# The canonical spec grew feature 003's operations and schemas; the feature 002 copy keeps only
# features 001 and 002. Whole-API parity with the canonical spec lives in the newest feature's
# contract module (feature 004's `test_batch_anomaly_openapi.py`).

FEATURE_001_OPERATIONS = sorted(
    operations(yaml.safe_load(FEATURE_001_CONTRACT.read_text(encoding="utf-8")))
)
# Feature 002's own operations: upload (US1), then listing, polling and the report (US3).
FEATURE_002_OPERATIONS = sorted(
    [(AUDITS_PATH, "post"), (AUDITS_PATH, "get"), (JOB_PATH, "get"), (REPORT_PATH, "get")]
)
SPEC_OPERATIONS = sorted(operations(SPEC))
FEATURE_002_SCHEMAS = sorted(
    referenced_schemas(
        [SPEC["paths"][path][method] for path, method in FEATURE_002_OPERATIONS],
        SPEC["components"]["schemas"],
        set(),
    )
)


def test_the_feature_002_contract_declares_exactly_the_feature_001_and_002_operations() -> None:
    assert sorted(FEATURE_001_OPERATIONS + FEATURE_002_OPERATIONS) == SPEC_OPERATIONS


def test_the_feature_002_contract_paths_equal_the_canonical_ones() -> None:
    for path, item in SPEC["paths"].items():
        assert item == CANONICAL_SPEC["paths"][path], path


def test_the_feature_002_contract_shares_the_canonical_version_info_servers_and_security() -> None:
    assert SPEC["openapi"] == CANONICAL_SPEC["openapi"]
    assert (SPEC["info"]["title"], SPEC["info"]["version"]) == (
        CANONICAL_SPEC["info"]["title"],
        CANONICAL_SPEC["info"]["version"],
    )
    assert SPEC["servers"] == CANONICAL_SPEC["servers"]
    assert SPEC["components"]["securitySchemes"] == CANONICAL_SPEC["components"]["securitySchemes"]


def test_the_feature_002_contract_declares_exactly_the_schemas_its_paths_reference() -> None:
    reachable = referenced_schemas(SPEC["paths"], CANONICAL_SPEC["components"]["schemas"], set())

    assert set(SPEC["components"]["schemas"]) == reachable
    assert set(FEATURE_002_SCHEMAS) <= reachable


def test_feature_002_schemas_equal_the_canonical_ones_apart_from_the_error_code_enum() -> None:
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


def test_feature_002_error_codes_are_an_ordered_subset_of_the_canonical_ones() -> None:
    codes = error_code_enum(SPEC)
    canonical_codes = error_code_enum(CANONICAL_SPEC)

    assert set(codes) <= set(canonical_codes)
    assert codes == [code for code in canonical_codes if code in codes]


def test_feature_002_error_codes_are_all_backend_error_codes() -> None:
    from app.core.exceptions import ErrorCode

    assert set(error_code_enum(SPEC)) <= {code.value for code in ErrorCode}


# --- T040: parity of the generated /openapi.json with the feature 002 contract -----------------
#
# Structural constraints must match exactly. Not compared:
# - prose (`title`, `description`, `example(s)`), which FastAPI words differently, including
#   `info.description` and the descriptions in the top-level `tags` list (each operation's
#   `tags` are compared);
# - `servers` and `info.contact`: mirroring the spec's servers in the app would make the
#   deployed Swagger UI send "Try it out" requests to them.


def test_generated_openapi_declares_every_feature_002_contract_operation(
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


def test_the_spec_request_bodies_use_json_and_multipart_form_data() -> None:
    media_types = {
        media_type
        for operation in operations(SPEC).values()
        for media_type in operation.get("requestBody", {}).get("content", {})
    }

    assert media_types == {"application/json", "multipart/form-data"}


@pytest.mark.parametrize(("path", "method"), SPEC_OPERATIONS)
def test_generated_operation_matches_the_spec(
    path: str, method: str, generated: dict[str, Any]
) -> None:
    actual = operations(generated)[(path, method)]
    documented = SPEC["paths"][path][method]
    actual_schemas = generated["components"]["schemas"]
    spec_schemas = SPEC["components"]["schemas"]

    def structure(node: Any, components: dict[str, Any]) -> Any:
        return normalize_schema(node, components)

    for key in ("operationId", "tags", "security"):
        assert actual.get(key) == documented.get(key), key
    assert structure(actual.get("requestBody"), actual_schemas) == structure(
        documented.get("requestBody"), spec_schemas
    )
    assert structure(actual.get("parameters", []), actual_schemas) == structure(
        documented.get("parameters", []), spec_schemas
    )
    assert set(actual["responses"]) == set(documented["responses"])
    for status_code, response in documented["responses"].items():
        produced = actual["responses"][status_code]
        assert structure(produced.get("content"), actual_schemas) == structure(
            response.get("content"), spec_schemas
        ), status_code
        assert structure(produced.get("headers"), actual_schemas) == structure(
            response.get("headers"), spec_schemas
        ), status_code


def test_generated_component_schemas_match_the_feature_002_contract_ones(
    generated: dict[str, Any],
) -> None:
    # Compared with the canonical spec: the app has one ErrorResponse carrying every feature's
    # error codes, while the feature 002 copy lists only the 001 + 002 ones (checked above).
    actual = generated["components"]["schemas"]
    canonical = CANONICAL_SPEC["components"]["schemas"]

    assert set(SPEC["components"]["schemas"]) <= set(actual)
    for name in SPEC["components"]["schemas"]:
        assert normalize_schema(actual[name], actual) == normalize_schema(
            canonical[name], canonical
        ), name


def test_generated_security_schemes_match_the_spec_structurally(
    generated: dict[str, Any],
) -> None:
    actual = generated["components"]["securitySchemes"]
    canonical = SPEC["components"]["securitySchemes"]

    assert normalize_schema(actual, {}) == normalize_schema(canonical, {})


def test_normalize_schema_keeps_properties_named_like_prose_keys() -> None:
    def schema(field_type: str) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "description": {"type": field_type, "description": "Free text."},
                "title": {"type": "string"},
            },
        }

    normalized = normalize_schema(schema("string"), {})

    assert normalized == {
        "type": "object",
        "properties": {"description": {"type": "string"}, "title": {"type": "string"}},
    }
    assert normalized != normalize_schema(schema("integer"), {})
