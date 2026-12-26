"""Contract tests for feature 004 against the canonical `specs/openapi.yaml`.

Phase 3 (US1, T009) covers the readiness probe `GET /api/v1/health`: the live response is
validated against the spec, and the generated `/openapi.json` must declare the operation exactly
as the spec does.

Phase 4 (US2, T014) covers the internal Cloud Tasks worker
`POST /api/v1/internal/tasks/batch-evaluations/{batch_id}`: 200 `MessageResponse`, 401
`AUTH_TOKEN_INVALID` and 422 `VALIDATION_ERROR`, with Google's ID token check monkeypatched.

Phase 5 (US3, T018) covers the public batch operations (`POST /api/v1/batches`,
`GET /api/v1/batches`, `GET /api/v1/batches/{batch_id}`), the seven feature 004 component
schemas, and whole-API parity of the generated `/openapi.json` with the canonical spec. The suite
runs with `VERTEX_AI_ENABLED=false`, so every evaluation is the deterministic one.

Feature 005 (T019) grew the canonical spec past the feature 004 copy: the maintenance sweep, two
schemas, and a JSON `200` that supersedes the export's `307`. The feature 004 copy is therefore
checked as the canonical spec before features 005 and 008, and byte-identity with the canonical
spec now lives in `test_session_security_openapi.py`.
"""

import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from fastapi import FastAPI
from google.oauth2 import id_token
from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import database
from app.core.config import get_settings
from app.core.database import get_db_session
from tests.contract.openapi_helpers import (
    FEATURE_008_ERROR_CODES,
    FEATURE_008_OPERATIONS,
    FEATURE_008_SCHEMAS,
    error_code_enum,
    generated_spec,
    normalize_schema,
    operations,
    without_error_code_enum,
)
from tests.utils import build_app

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


# --- Phase 4 / US2 (T014): POST /api/v1/internal/tasks/batch-evaluations/{batch_id} --------------
# Google's ID token check is monkeypatched (no network): it accepts only VALID_OIDC_TOKEN, issued
# for the configured audience to the configured Cloud Tasks service account.

BATCH_TASK_PATH = "/api/v1/internal/tasks/batch-evaluations/{batch_id}"
BATCH_TASK_OPERATION: dict[str, Any] = SPEC["paths"][BATCH_TASK_PATH]["post"]
DEMO_PATH = "/api/v1/auth/demo"
UNKNOWN_BATCH_ID = uuid.UUID("00000000-0000-4000-8000-000000000004")
OIDC_AUDIENCE = "https://quantis-api-test-uc.a.run.app"
TASKS_SERVICE_ACCOUNT = "quantis-tasks-invoker@quantis-test.iam.gserviceaccount.com"
VALID_OIDC_TOKEN = "valid.cloud-tasks.oidc-token"
OIDC_HEADERS = {"Authorization": f"Bearer {VALID_OIDC_TOKEN}"}


def batch_task_url(batch_id: str | uuid.UUID) -> str:
    return f"/api/v1/internal/tasks/batch-evaluations/{batch_id}"


def assert_task_conforms(response: httpx.Response) -> None:
    documented = BATCH_TASK_OPERATION["responses"]
    assert str(response.status_code) in documented, (
        f"POST {BATCH_TASK_PATH} returned undocumented status {response.status_code}"
    )
    schema = documented[str(response.status_code)]["content"]["application/json"]["schema"]
    Draft202012Validator(
        {**schema, "components": SPEC["components"]}, format_checker=FormatChecker()
    ).validate(response.json())


@pytest.fixture
def cloud_tasks_oidc(monkeypatch: pytest.MonkeyPatch) -> None:
    # conftest's autouse settings fixture clears the settings cache again at teardown.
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


def test_spec_declares_the_batch_task_as_a_bearer_guarded_tasks_operation() -> None:
    assert BATCH_TASK_OPERATION["operationId"] == "executeBatchEvaluationTask"
    assert BATCH_TASK_OPERATION["tags"] == ["tasks"]
    assert BATCH_TASK_OPERATION["security"] == [{"BearerAuth": []}]
    assert set(BATCH_TASK_OPERATION["responses"]) == {"200", "401", "422"}


@pytest.mark.usefixtures("cloud_tasks_oidc")
async def test_a_verified_batch_task_delivery_conforms_to_message_response(
    client: httpx.AsyncClient,
) -> None:
    # An unknown (or already claimed) batch is skipped idempotently, so Cloud Tasks stops retrying.
    response = await client.post(batch_task_url(UNKNOWN_BATCH_ID), headers=OIDC_HEADERS)

    assert response.status_code == 200
    assert_task_conforms(response)
    assert response.json() == {"message": "Batch evaluation task processed."}


@pytest.mark.usefixtures("cloud_tasks_oidc")
async def test_a_verified_batch_task_delivery_runs_the_worker_so_that_claim_errors_surface(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import batch_anomaly_service

    calls: list[tuple[uuid.UUID, bool]] = []

    async def worker(batch_id: uuid.UUID, *, raise_on_claim_error: bool = False) -> None:
        calls.append((batch_id, raise_on_claim_error))

    monkeypatch.setattr(batch_anomaly_service, "process_batch_evaluation", worker)

    response = await client.post(batch_task_url(UNKNOWN_BATCH_ID), headers=OIDC_HEADERS)

    assert response.status_code == 200
    # A claim that could not run must raise (a 500), so Cloud Tasks redelivers the task.
    assert calls == [(UNKNOWN_BATCH_ID, True)]


@pytest.mark.usefixtures("cloud_tasks_oidc")
async def test_a_worker_error_is_not_acknowledged_as_processed(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import batch_anomaly_service

    async def worker(batch_id: uuid.UUID, *, raise_on_claim_error: bool = False) -> None:
        raise RuntimeError("claim failed: database unreachable")

    monkeypatch.setattr(batch_anomaly_service, "process_batch_evaluation", worker)

    # The error must leave the route (a 500 in production), so Cloud Tasks redelivers the task;
    # the ASGI test transport re-raises it instead of rendering the 500.
    with pytest.raises(RuntimeError, match="claim failed"):
        await client.post(batch_task_url(UNKNOWN_BATCH_ID), headers=OIDC_HEADERS)


@pytest.mark.usefixtures("cloud_tasks_oidc")
@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="no-token"),
        pytest.param({"Authorization": "Bearer forged.oidc.token"}, id="forged-token"),
        pytest.param({"Authorization": f"Basic {VALID_OIDC_TOKEN}"}, id="not-bearer"),
    ],
)
async def test_unverified_batch_task_deliveries_conform_to_error_response(
    headers: dict[str, str], client: httpx.AsyncClient
) -> None:
    response = await client.post(batch_task_url(UNKNOWN_BATCH_ID), headers=headers)

    assert response.status_code == 401
    assert_task_conforms(response)
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.usefixtures("cloud_tasks_oidc")
async def test_a_quantis_access_token_is_not_a_cloud_tasks_token_for_batches(
    client: httpx.AsyncClient,
) -> None:
    demo = await client.post(DEMO_PATH)
    assert demo.status_code == 200
    headers = {"Authorization": f"Bearer {demo.json()['access_token']}"}

    response = await client.post(batch_task_url(UNKNOWN_BATCH_ID), headers=headers)

    assert response.status_code == 401
    assert_task_conforms(response)
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"


async def test_without_the_oidc_configuration_a_batch_task_delivery_is_refused(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLOUD_TASKS_OIDC_AUDIENCE", "")
    monkeypatch.setenv("CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL", "")
    get_settings.cache_clear()
    # Google would accept the token; an unconfigured endpoint must still refuse it.
    monkeypatch.setattr(id_token, "verify_oauth2_token", lambda *_a, **_k: {"email": ""})

    response = await client.post(batch_task_url(UNKNOWN_BATCH_ID), headers=OIDC_HEADERS)

    assert response.status_code == 401
    assert_task_conforms(response)
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"


@pytest.mark.usefixtures("cloud_tasks_oidc")
async def test_a_malformed_batch_id_conforms_to_error_response(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(batch_task_url("not-a-uuid"), headers=OIDC_HEADERS)

    assert response.status_code == 422
    assert_task_conforms(response)
    assert response.json()["error_code"] == "VALIDATION_ERROR"


def test_generated_openapi_declares_the_batch_task_operation_as_the_spec_does() -> None:
    generated = generated_spec()
    assert (BATCH_TASK_PATH, "post") in operations(generated), f"{BATCH_TASK_PATH} is not served"
    operation = generated["paths"][BATCH_TASK_PATH]["post"]
    assert set(generated["paths"][BATCH_TASK_PATH]) == {"post"}

    for key in ("operationId", "tags", "security"):
        assert operation.get(key) == BATCH_TASK_OPERATION.get(key), key
    assert "requestBody" not in operation
    assert normalize_schema(
        operation["parameters"], generated["components"]["schemas"]
    ) == normalize_schema(BATCH_TASK_OPERATION["parameters"], SPEC["components"]["schemas"])
    assert set(operation["responses"]) == set(BATCH_TASK_OPERATION["responses"])
    for status, documented in BATCH_TASK_OPERATION["responses"].items():
        assert (
            operation["responses"][status]["content"]["application/json"]["schema"]
            == documented["content"]["application/json"]["schema"]
        ), status


# --- Phase 5 / US3 (T018): the public batch operations -------------------------------------------

BATCHES_PATH = "/api/v1/batches"
BATCH_PATH = "/api/v1/batches/{batch_id}"
REGISTER_PATH = "/api/v1/auth/register"
LOGIN_PATH = "/api/v1/auth/login"
CONTRACT_COPY = SPECS_DIR / "004-automated-cloud-delivery-anomaly-detection/contracts/openapi.yaml"
FEATURE_004_SCHEMAS = [
    "HealthResponse",
    "TransactionItemInput",
    "TransactionBatchCreateRequest",
    "FlaggedTransactionAnomalyResponse",
    "TransactionBatchEvaluationSummaryResponse",
    "TransactionBatchEvaluationResponse",
    "TransactionBatchEvaluationListResponse",
]
SPEC_OPERATIONS = sorted(operations(SPEC))


def transaction(index: int, **overrides: Any) -> dict[str, Any]:
    return {
        "transaction_id": f"TX-{index:04d}",
        "timestamp": f"2026-10-{index % 28 + 1:02d}T10:00:00Z",
        "amount": 1200.0 + 37.5 * (index % 9),
        "counterparty": f"Vendor {index % 7}",
        "category": "Supplies",
        "description": "Monthly supply order",
        **overrides,
    }


def batch_request(**overrides: Any) -> dict[str, Any]:
    transactions = [transaction(index) for index in range(1, 13)]
    # One planted finding, so the response carries a FlaggedTransactionAnomalyResponse.
    transactions.append(transaction(13, description='=HYPERLINK("http://evil.test")'))
    return {"batch_name": "October disbursements", "transactions": transactions, **overrides}


def batch_url(batch_id: str | uuid.UUID) -> str:
    return f"{BATCHES_PATH}/{batch_id}"


def assert_batch_conforms(response: httpx.Response, path: str, method: str) -> None:
    """The status code, documented headers and JSON body must all match the spec."""
    documented = SPEC["paths"][path][method]["responses"]
    assert str(response.status_code) in documented, (
        f"{method.upper()} {path} returned undocumented status {response.status_code}"
    )
    operation_response = documented[str(response.status_code)]
    for header in operation_response.get("headers", {}):
        assert header in response.headers, f"documented header {header} is missing"
    schema = operation_response["content"]["application/json"]["schema"]
    Draft202012Validator(
        {**schema, "components": SPEC["components"]}, format_checker=FormatChecker()
    ).validate(response.json())


@pytest.fixture(autouse=True)
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # Queued batch payloads (`{batch_id}.batch.json`) are stored here.
    directory = tmp_path / "uploads"
    monkeypatch.setenv("LOCAL_UPLOAD_DIR", str(directory))
    get_settings.cache_clear()
    return directory


async def demo_headers(client: httpx.AsyncClient) -> dict[str, str]:
    token = (await client.post(DEMO_PATH)).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def standard_headers(client: httpx.AsyncClient) -> dict[str, str]:
    credentials = {
        "email": f"contract-004-{uuid.uuid4().hex[:8]}@quantis.io",
        "password": "Audit2026!",
    }
    assert (await client.post(REGISTER_PATH, json=credentials)).status_code == 201
    token = (await client.post(LOGIN_PATH, json=credentials)).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_spec_declares_the_three_batch_operations() -> None:
    create = SPEC["paths"][BATCHES_PATH]["post"]
    listing = SPEC["paths"][BATCHES_PATH]["get"]
    read = SPEC["paths"][BATCH_PATH]["get"]

    assert create["operationId"] == "createTransactionBatchEvaluation"
    assert set(create["responses"]) == {"201", "202", "401", "413", "422", "429", "503"}
    assert listing["operationId"] == "listTransactionBatchEvaluations"
    assert set(listing["responses"]) == {"200", "401"}
    assert read["operationId"] == "getTransactionBatchEvaluation"
    assert set(read["responses"]) == {"200", "401", "404", "422"}
    for operation in (create, listing, read):
        assert operation["tags"] == ["batches"]
        assert operation["security"] == [{"BearerAuth": []}]


async def test_a_synchronous_batch_conforms_to_transaction_batch_evaluation_response(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(
        BATCHES_PATH, json=batch_request(), headers=await standard_headers(client)
    )

    assert response.status_code == 201
    assert_batch_conforms(response, BATCHES_PATH, "post")
    body = response.json()
    assert body["status"] == "COMPLETED"
    assert body["anomalies"], "the planted formula must be flagged"
    assert 0.0 <= body["batch_risk_score"] <= 100.0
    assert all(0.0 <= anomaly["confidence_score"] <= 1.0 for anomaly in body["anomalies"])


async def test_a_queued_batch_conforms_to_transaction_batch_evaluation_response(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(
        BATCHES_PATH, json=batch_request(sync=False), headers=await standard_headers(client)
    )

    assert response.status_code == 202
    assert_batch_conforms(response, BATCHES_PATH, "post")
    assert response.json()["status"] == "QUEUED"
    assert response.json()["anomalies"] == []


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"transactions": []}, id="empty-batch"),
        pytest.param(
            {"transactions": [transaction(index) for index in range(1001)]}, id="1001-items"
        ),
        pytest.param({"currency": "usd"}, id="lower-case-currency"),
        pytest.param({"currency": "US"}, id="short-currency"),
        pytest.param({"batch_name": "   "}, id="blank-name"),
        pytest.param({"transactions": [transaction(1, amount="NaN")]}, id="nan-amount"),
        pytest.param({"unexpected": True}, id="unknown-field"),
    ],
)
async def test_an_invalid_batch_conforms_to_error_response(
    overrides: dict[str, Any], client: httpx.AsyncClient
) -> None:
    response = await client.post(
        BATCHES_PATH, json=batch_request(**overrides), headers=await standard_headers(client)
    )

    assert response.status_code == 422
    assert_batch_conforms(response, BATCHES_PATH, "post")
    assert response.json()["error_code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize(
    ("method", "path", "url"),
    [
        ("post", BATCHES_PATH, BATCHES_PATH),
        ("get", BATCHES_PATH, BATCHES_PATH),
        ("get", BATCH_PATH, batch_url(UNKNOWN_BATCH_ID)),
    ],
)
async def test_batch_operations_without_a_token_conform_to_error_response(
    method: str, path: str, url: str, client: httpx.AsyncClient
) -> None:
    response = await client.request(method, url, json=batch_request() if method == "post" else None)

    assert response.status_code == 401
    assert_batch_conforms(response, path, method)
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"


async def test_an_oversized_batch_conforms_to_error_response(client: httpx.AsyncClient) -> None:
    response = await client.post(BATCHES_PATH, content=b" " * (5 * 1024 * 1024 + 1))

    assert response.status_code == 413
    assert_batch_conforms(response, BATCHES_PATH, "post")
    assert response.json()["error_code"] == "VALIDATION_ERROR"


async def test_the_batch_rate_limit_conforms_to_error_response_with_retry_after(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BATCH_EVALUATION_RATE_LIMIT_PER_HOUR", "1")
    get_settings.cache_clear()
    app = build_app(db_session)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = await standard_headers(client)
        first = await client.post(BATCHES_PATH, json=batch_request(), headers=headers)
        response = await client.post(BATCHES_PATH, json=batch_request(), headers=headers)

    assert first.status_code == 201
    assert response.status_code == 429
    assert_batch_conforms(response, BATCHES_PATH, "post")
    assert response.json()["error_code"] == "BATCH_EVALUATION_RATE_LIMITED"
    assert int(response.headers["Retry-After"]) > 0


async def test_the_batch_list_conforms_to_transaction_batch_evaluation_list_response(
    client: httpx.AsyncClient,
) -> None:
    headers = await standard_headers(client)
    created = await client.post(BATCHES_PATH, json=batch_request(), headers=headers)

    response = await client.get(BATCHES_PATH, headers=headers)

    assert response.status_code == 200
    assert_batch_conforms(response, BATCHES_PATH, "get")
    assert [item["id"] for item in response.json()["items"]] == [created.json()["id"]]
    assert response.json()["total"] == 1


async def test_a_demo_batch_list_with_the_samples_conforms_to_the_spec(
    client: httpx.AsyncClient,
) -> None:
    headers = await demo_headers(client)

    response = await client.get(BATCHES_PATH, headers=headers)

    assert response.status_code == 200
    assert_batch_conforms(response, BATCHES_PATH, "get")
    samples = response.json()["items"]
    assert len(samples) == 2
    assert all(item["is_sample"] and item["user_id"] is None for item in samples)
    for sample in samples:
        detail = await client.get(batch_url(sample["id"]), headers=headers)
        assert detail.status_code == 200
        assert_batch_conforms(detail, BATCH_PATH, "get")


async def test_a_batch_read_conforms_to_transaction_batch_evaluation_response(
    client: httpx.AsyncClient,
) -> None:
    headers = await standard_headers(client)
    created = await client.post(BATCHES_PATH, json=batch_request(), headers=headers)

    response = await client.get(batch_url(created.json()["id"]), headers=headers)

    assert response.status_code == 200
    assert_batch_conforms(response, BATCH_PATH, "get")
    assert response.json() == created.json()


async def test_an_unknown_batch_is_reported_as_batch_evaluation_not_found(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get(batch_url(UNKNOWN_BATCH_ID), headers=await standard_headers(client))

    assert response.status_code == 404
    assert_batch_conforms(response, BATCH_PATH, "get")
    assert response.json()["error_code"] == "BATCH_EVALUATION_NOT_FOUND"


async def test_a_malformed_public_batch_id_conforms_to_error_response(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get(batch_url("not-a-uuid"), headers=await standard_headers(client))

    assert response.status_code == 422
    assert_batch_conforms(response, BATCH_PATH, "get")
    assert response.json()["error_code"] == "VALIDATION_ERROR"


# --- The generated /openapi.json vs the canonical spec (whole-API parity) ------------------------
# Structural constraints must match exactly; prose, `servers`, the top-level `tags` list and
# `info.contact` are not compared (see test_audits_openapi.py).


@pytest.fixture(scope="module")
def generated() -> dict[str, Any]:
    return generated_spec()


CONTRACT_004: dict[str, Any] = yaml.safe_load(CONTRACT_COPY.read_text(encoding="utf-8"))
# What feature 005 added to the canonical spec, or replaced in it.
FEATURE_005_OPERATIONS = {("/api/v1/internal/maintenance/sweep", "post")}
FEATURE_005_SCHEMAS = {"AuditExportSignedUrlResponse", "MaintenanceSweepResponse"}
EXPORT_PATH = "/api/v1/audits/{job_id}/export"


def test_the_feature_004_contract_declares_the_canonical_operations_before_feature_005() -> None:
    later = FEATURE_005_OPERATIONS | FEATURE_008_OPERATIONS

    assert set(operations(CONTRACT_004)) == set(SPEC_OPERATIONS) - later


def test_the_feature_004_contract_paths_equal_the_canonical_ones_but_the_superseded_export() -> (
    None
):
    for path, item in CONTRACT_004["paths"].items():
        if path != EXPORT_PATH:
            assert item == SPEC["paths"][path], path


def test_the_feature_004_export_still_documents_the_307_that_feature_005_superseded() -> None:
    old = CONTRACT_004["paths"][EXPORT_PATH]["get"]["responses"]
    new = SPEC["paths"][EXPORT_PATH]["get"]["responses"]

    assert "307" in old
    assert "307" not in new
    # The export's 429 and 503 came later still, after the repository went public.
    assert set(old) - {"307"} == set(new) - {"429", "503"}
    assert set(new["200"]["content"]) == set(old["200"]["content"]) | {"application/json"}


def test_the_feature_004_contract_schemas_equal_the_canonical_ones_before_feature_005() -> None:
    canonical = SPEC["components"]["schemas"]
    schemas = CONTRACT_004["components"]["schemas"]

    assert set(schemas) == set(canonical) - FEATURE_005_SCHEMAS - FEATURE_008_SCHEMAS
    for name, schema in schemas.items():
        if name == "ErrorResponse":
            assert without_error_code_enum(schema) == without_error_code_enum(canonical[name])
        else:
            assert schema == canonical[name], name


def test_the_feature_004_contract_shares_the_canonical_error_codes_and_security() -> None:
    assert error_code_enum(CONTRACT_004) == [
        code for code in error_code_enum(SPEC) if code not in FEATURE_008_ERROR_CODES
    ]
    assert CONTRACT_004["components"]["securitySchemes"] == SPEC["components"]["securitySchemes"]
    assert (CONTRACT_004["openapi"], CONTRACT_004["info"]["version"]) == (
        SPEC["openapi"],
        SPEC["info"]["version"],
    )


def test_the_spec_declares_the_seven_feature_004_schemas() -> None:
    assert set(FEATURE_004_SCHEMAS) <= set(SPEC["components"]["schemas"])


@pytest.mark.parametrize("name", FEATURE_004_SCHEMAS)
def test_generated_feature_004_schemas_match_the_spec_structurally(
    name: str, generated: dict[str, Any]
) -> None:
    actual = generated["components"]["schemas"]
    assert name in actual, f"{name} is not part of the generated API"
    assert normalize_schema(actual[name], actual) == normalize_schema(
        SPEC["components"]["schemas"][name], SPEC["components"]["schemas"]
    )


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


def test_the_internal_batch_llm_schemas_are_not_part_of_the_public_api(
    generated: dict[str, Any],
) -> None:
    assert not {name for name in generated["components"]["schemas"] if name.startswith("LLM")}
