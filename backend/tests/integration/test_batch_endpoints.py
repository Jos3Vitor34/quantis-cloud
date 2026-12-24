"""Integration tests for transaction batch anomaly evaluation (feature 004, US3, T020).

(1) a synchronous batch (`sync=true`, 201) persisted with its ordered findings; (2) a queued batch
(`sync=false`, 202) whose `{batch_id}.batch.json` payload is evaluated by the task dispatcher or
the OIDC worker route and then deleted; (3) the two read-only demo samples; (4) tenant isolation
(404 `BATCH_EVALUATION_NOT_FOUND`); and (5) the 10/hour/IP submission limit. Vertex AI is off
(`VERTEX_AI_ENABLED=false`), so every evaluation is the deterministic one.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import BackgroundTasks, FastAPI
from google.oauth2 import id_token
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_batch_task_dispatcher
from app.core.config import get_settings
from app.models import FlaggedTransactionAnomaly, TransactionBatchEvaluation
from app.services import batch_anomaly_service, executive_report_service
from tests.utils import build_app

BATCHES_PATH = "/api/v1/batches"
DEMO_PATH = "/api/v1/auth/demo"
REGISTER_PATH = "/api/v1/auth/register"
LOGIN_PATH = "/api/v1/auth/login"
FORMULA = '=HYPERLINK("http://evil.test","pay")'
OIDC_AUDIENCE = "https://quantis-api-test-uc.a.run.app"
TASKS_SERVICE_ACCOUNT = "quantis-tasks-invoker@quantis-test.iam.gserviceaccount.com"
VALID_OIDC_TOKEN = "valid.cloud-tasks.oidc-token"
OIDC_HEADERS = {"Authorization": f"Bearer {VALID_OIDC_TOKEN}"}


def batch_url(batch_id: str | uuid.UUID) -> str:
    return f"{BATCHES_PATH}/{batch_id}"


def task_url(batch_id: str | uuid.UUID) -> str:
    return f"/api/v1/internal/tasks/batch-evaluations/{batch_id}"


def transaction(index: int, amount: float, **overrides: Any) -> dict[str, Any]:
    return {
        "transaction_id": f"TX-{index:04d}",
        "timestamp": f"2026-10-{index:02d}T10:00:00Z",
        "amount": amount,
        "counterparty": f"Vendor {index}",
        "category": "Supplies",
        "description": "Monthly supply order",
        **overrides,
    }


def planted_transactions() -> list[dict[str, Any]]:
    """Twelve ordinary payments, then a formula (13), a duplicate pair (14/15) and an outlier."""
    amounts = (1000.0, 1050.0, 1100.0, 1150.0, 1200.0)
    same = {"counterparty": "Acme Corp", "timestamp": "2026-10-20T09:00:00Z"}
    return [
        *[transaction(index, amounts[index % 5]) for index in range(1, 13)],
        transaction(13, 1100.0, description=FORMULA),
        transaction(14, 1150.0, **same),
        transaction(15, 1150.0, **same),
        transaction(16, 48750.25),
    ]


def batch_request(**overrides: Any) -> dict[str, Any]:
    return {
        "batch_name": "October disbursements",
        "currency": "USD",
        "transactions": planted_transactions(),
        **overrides,
    }


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def demo_headers(client: httpx.AsyncClient) -> dict[str, str]:
    response = await client.post(DEMO_PATH)
    assert response.status_code == 200, response.text
    return bearer(response.json()["access_token"])


async def standard_headers(client: httpx.AsyncClient) -> dict[str, str]:
    credentials = {"email": f"batch-{uuid.uuid4().hex[:10]}@quantis.io", "password": "Audit2026!"}
    assert (await client.post(REGISTER_PATH, json=credentials)).status_code == 201
    response = await client.post(LOGIN_PATH, json=credentials)
    assert response.status_code == 200, response.text
    return bearer(response.json()["access_token"])


@pytest.fixture(autouse=True)
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # Queued batch payloads (`{batch_id}.batch.json`) are stored here.
    directory = tmp_path / "uploads"
    monkeypatch.setenv("LOCAL_UPLOAD_DIR", str(directory))
    get_settings.cache_clear()
    return directory


def payload_path(upload_dir: Path, batch_id: str | uuid.UUID) -> Path:
    return upload_dir / f"{batch_id}.batch.json"


async def stored_batch(db_session: AsyncSession, batch_id: str) -> TransactionBatchEvaluation:
    db_session.expire_all()
    batch = await db_session.get(TransactionBatchEvaluation, uuid.UUID(batch_id))
    assert batch is not None
    return batch


async def stored_findings(
    db_session: AsyncSession, batch_id: str
) -> list[FlaggedTransactionAnomaly]:
    rows = await db_session.scalars(
        select(FlaggedTransactionAnomaly)
        .where(FlaggedTransactionAnomaly.batch_evaluation_id == uuid.UUID(batch_id))
        .order_by(FlaggedTransactionAnomaly.row_index)
    )
    return list(rows)


def finding_view(finding: dict[str, Any]) -> tuple[Any, ...]:
    """A finding without its row-specific ids and timestamps."""
    return (
        finding["row_index"],
        finding["transaction_id"],
        finding["anomaly_category"],
        finding["severity"],
        finding["confidence_score"],
        finding["amount"],
        finding["counterparty"],
        finding["transaction_timestamp"],
        finding["audit_flags"],
        finding["explanation"],
    )


# --- (1) Synchronous evaluation (sync=true -> 201) ------------------------------------------------


async def test_a_synchronous_batch_is_evaluated_persisted_and_returned(
    client: httpx.AsyncClient, db_session: AsyncSession, upload_dir: Path
) -> None:
    response = await client.post(
        BATCHES_PATH, json=batch_request(), headers=await standard_headers(client)
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "COMPLETED"
    assert body["is_sample"] is False and body["user_id"] is not None
    assert body["batch_name"] == "October disbursements"
    assert body["currency"] == "USD"
    assert (body["evaluation_mode"], body["is_fallback"], body["model_name"]) == (
        "DETERMINISTIC_FALLBACK",
        True,
        "deterministic-fallback-v1",
    )
    assert body["total_transactions"] == 16
    volume = round(sum(abs(item["amount"]) for item in planted_transactions()), 2)
    assert body["total_monetary_volume"] == volume
    # Rows 13 (formula), 15 (repeat of 14) and 16 (outlier) are flagged, in batch order.
    assert [finding["row_index"] for finding in body["anomalies"]] == [13, 15, 16]
    assert [finding["anomaly_category"] for finding in body["anomalies"]] == [
        "SUSPICIOUS_DESCRIPTION_OR_INJECTION",
        "DUPLICATE_TRANSACTION",
        "AMOUNT_OUTLIER",
    ]
    assert body["anomaly_count"] == 3
    assert body["total_anomalous_exposure"] == round(1100.0 + 1150.0 + 48750.25, 2)
    assert 0.0 < body["batch_risk_score"] <= 100.0
    assert body["summary_narrative"]
    assert body["completed_at"] is not None
    assert body["error_message"] is None
    for finding in body["anomalies"]:
        assert finding["batch_evaluation_id"] == body["id"]
        assert 0.0 <= finding["confidence_score"] <= 1.0
        assert 1 <= len(finding["audit_flags"]) <= 10
        assert 10 <= len(finding["explanation"]) <= 1500
    # The payload of a synchronous batch is never stored.
    assert not payload_path(upload_dir, body["id"]).exists()

    batch = await stored_batch(db_session, body["id"])
    assert (batch.status, batch.anomaly_count, batch.storage_key) == ("COMPLETED", 3, None)
    rows = await stored_findings(db_session, body["id"])
    assert [row.row_index for row in rows] == [13, 15, 16]
    assert [str(row.id) for row in rows] == [finding["id"] for finding in body["anomalies"]]


async def test_formula_text_is_stored_neutralized_and_never_repeated_in_the_finding(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    transactions = planted_transactions()[:12]
    transactions.append(transaction(13, 1100.0, transaction_id="=1+1", counterparty="@SUM(A1:A9)"))

    response = await client.post(
        BATCHES_PATH,
        json=batch_request(batch_name="=cmd|' /C calc'!A0", transactions=transactions),
        headers=await standard_headers(client),
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["batch_name"] == "'=cmd|' /C calc'!A0"
    (finding,) = body["anomalies"]
    assert finding["anomaly_category"] == "SUSPICIOUS_DESCRIPTION_OR_INJECTION"
    assert finding["severity"] == "CRITICAL"
    assert finding["transaction_id"] == "'=1+1"
    assert finding["counterparty"] == "'@SUM(A1:A9)"
    assert "SUM(A1:A9)" not in finding["explanation"]
    (row,) = await stored_findings(db_session, body["id"])
    assert (row.transaction_id, row.counterparty) == ("'=1+1", "'@SUM(A1:A9)")


async def test_a_clean_batch_is_attested_with_no_findings(client: httpx.AsyncClient) -> None:
    response = await client.post(
        BATCHES_PATH,
        json=batch_request(transactions=planted_transactions()[:12]),
        headers=await standard_headers(client),
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["anomalies"] == []
    assert (body["anomaly_count"], body["batch_risk_score"], body["risk_tier"]) == (0, 0.0, "LOW")
    assert body["total_anomalous_exposure"] == 0.0
    assert body["summary_narrative"]


async def test_a_full_batch_of_1000_transactions_is_accepted(client: httpx.AsyncClient) -> None:
    transactions = [
        transaction(index % 28 + 1, 1000.0 + (index * 37) % 900, transaction_id=f"TX-{index}")
        for index in range(1000)
    ]

    response = await client.post(
        BATCHES_PATH,
        json=batch_request(transactions=transactions),
        headers=await standard_headers(client),
    )

    assert response.status_code == 201, response.text
    assert response.json()["total_transactions"] == 1000


# --- (2) Queued evaluation (sync=false -> 202) ----------------------------------------------------


class RecordingBatchDispatcher:
    """Stands in for Cloud Tasks: records the batch ids it was asked to run, and runs none."""

    def __init__(self) -> None:
        self.batch_ids: list[uuid.UUID] = []

    async def dispatch_audit_job(
        self, job_id: uuid.UUID, background_tasks: BackgroundTasks
    ) -> None:
        raise AssertionError("a batch must not be dispatched as an audit job")

    async def dispatch_batch_evaluation(
        self, batch_id: uuid.UUID, background_tasks: BackgroundTasks
    ) -> None:
        self.batch_ids.append(batch_id)


class FailingBatchDispatcher(RecordingBatchDispatcher):
    async def dispatch_batch_evaluation(
        self, batch_id: uuid.UUID, background_tasks: BackgroundTasks
    ) -> None:
        raise RuntimeError("503 Cloud Tasks is unavailable")


@pytest.fixture
def recording_dispatcher(app: FastAPI) -> RecordingBatchDispatcher:
    dispatcher = RecordingBatchDispatcher()
    app.dependency_overrides[get_batch_task_dispatcher] = lambda: dispatcher
    return dispatcher


@pytest.fixture
def cloud_tasks_oidc(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLOUD_TASKS_OIDC_AUDIENCE", OIDC_AUDIENCE)
    monkeypatch.setenv("CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL", TASKS_SERVICE_ACCOUNT)
    get_settings.cache_clear()

    def verify(token: str, request: object, audience: str | None = None) -> dict[str, Any]:
        if token != VALID_OIDC_TOKEN or audience != OIDC_AUDIENCE:
            raise ValueError("Could not verify token signature.")
        return {"aud": audience, "email": TASKS_SERVICE_ACCOUNT, "email_verified": True}

    monkeypatch.setattr(id_token, "verify_oauth2_token", verify)


async def test_a_queued_batch_is_stored_and_dispatched_without_being_evaluated(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    upload_dir: Path,
    recording_dispatcher: RecordingBatchDispatcher,
) -> None:
    response = await client.post(
        BATCHES_PATH, json=batch_request(sync=False), headers=await standard_headers(client)
    )

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "QUEUED"
    assert body["anomalies"] == [] and body["anomaly_count"] == 0
    assert body["total_transactions"] == 16
    assert body["completed_at"] is None
    assert recording_dispatcher.batch_ids == [uuid.UUID(body["id"])]
    payload = json.loads(payload_path(upload_dir, body["id"]).read_text(encoding="utf-8"))
    assert len(payload["transactions"]) == 16
    batch = await stored_batch(db_session, body["id"])
    assert (batch.status, batch.storage_key) == ("QUEUED", f"{body['id']}.batch.json")


@pytest.mark.usefixtures("cloud_tasks_oidc")
async def test_the_oidc_worker_evaluates_a_queued_batch_and_deletes_its_payload(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    upload_dir: Path,
    recording_dispatcher: RecordingBatchDispatcher,
) -> None:
    headers = await standard_headers(client)
    queued = await client.post(BATCHES_PATH, json=batch_request(sync=False), headers=headers)
    batch_id = queued.json()["id"]
    synchronous = (await client.post(BATCHES_PATH, json=batch_request(), headers=headers)).json()

    delivery = await client.post(task_url(batch_id), headers=OIDC_HEADERS)

    assert delivery.status_code == 200, delivery.text
    body = (await client.get(batch_url(batch_id), headers=headers)).json()
    assert body["status"] == "COMPLETED"
    assert body["completed_at"] is not None
    # The same transactions give the same assessment, queued or not.
    for field in (
        "total_transactions",
        "total_monetary_volume",
        "total_anomalous_exposure",
        "batch_risk_score",
        "risk_tier",
        "anomaly_count",
        "evaluation_mode",
    ):
        assert body[field] == synchronous[field], field
    assert [finding_view(f) for f in body["anomalies"]] == [
        finding_view(f) for f in synchronous["anomalies"]
    ]
    assert not payload_path(upload_dir, batch_id).exists()
    assert (await stored_batch(db_session, batch_id)).storage_key is None


@pytest.mark.usefixtures("cloud_tasks_oidc")
async def test_a_redelivered_task_is_idempotent(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    recording_dispatcher: RecordingBatchDispatcher,
) -> None:
    headers = await standard_headers(client)
    batch_id = (
        await client.post(BATCHES_PATH, json=batch_request(sync=False), headers=headers)
    ).json()["id"]
    assert (await client.post(task_url(batch_id), headers=OIDC_HEADERS)).status_code == 200
    first = (await client.get(batch_url(batch_id), headers=headers)).json()

    again = await client.post(task_url(batch_id), headers=OIDC_HEADERS)

    assert again.status_code == 200
    assert (await client.get(batch_url(batch_id), headers=headers)).json() == first
    assert len(await stored_findings(db_session, batch_id)) == 3


@pytest.mark.usefixtures("cloud_tasks_oidc")
async def test_an_unknown_batch_task_is_acknowledged(client: httpx.AsyncClient) -> None:
    response = await client.post(task_url(uuid.uuid4()), headers=OIDC_HEADERS)

    assert response.status_code == 200


@pytest.mark.usefixtures("cloud_tasks_oidc")
async def test_an_unverified_delivery_leaves_the_batch_queued(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    upload_dir: Path,
    recording_dispatcher: RecordingBatchDispatcher,
) -> None:
    headers = await standard_headers(client)
    batch_id = (
        await client.post(BATCHES_PATH, json=batch_request(sync=False), headers=headers)
    ).json()["id"]

    response = await client.post(task_url(batch_id), headers=bearer("forged.token"))

    assert response.status_code == 401
    assert (await stored_batch(db_session, batch_id)).status == "QUEUED"
    assert payload_path(upload_dir, batch_id).exists()


@pytest.mark.usefixtures("cloud_tasks_oidc")
async def test_a_batch_whose_payload_is_gone_is_failed(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    upload_dir: Path,
    recording_dispatcher: RecordingBatchDispatcher,
) -> None:
    headers = await standard_headers(client)
    batch_id = (
        await client.post(BATCHES_PATH, json=batch_request(sync=False), headers=headers)
    ).json()["id"]
    payload_path(upload_dir, batch_id).unlink()

    assert (await client.post(task_url(batch_id), headers=OIDC_HEADERS)).status_code == 200

    body = (await client.get(batch_url(batch_id), headers=headers)).json()
    assert body["status"] == "FAILED"
    assert body["error_message"]
    assert body["anomalies"] == []
    assert body["completed_at"] is not None


@pytest.mark.usefixtures("cloud_tasks_oidc")
async def test_an_unreadable_payload_fails_the_batch_and_is_removed(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    upload_dir: Path,
    recording_dispatcher: RecordingBatchDispatcher,
) -> None:
    headers = await standard_headers(client)
    batch_id = (
        await client.post(BATCHES_PATH, json=batch_request(sync=False), headers=headers)
    ).json()["id"]
    payload_path(upload_dir, batch_id).write_text('{"transactions": "nope"}', encoding="utf-8")

    assert (await client.post(task_url(batch_id), headers=OIDC_HEADERS)).status_code == 200

    body = (await client.get(batch_url(batch_id), headers=headers)).json()
    assert body["status"] == "FAILED"
    assert body["error_message"]
    assert not payload_path(upload_dir, batch_id).exists()


@pytest.mark.usefixtures("cloud_tasks_oidc")
async def test_an_unexpected_evaluation_error_fails_the_batch_and_removes_its_payload(
    client: httpx.AsyncClient,
    upload_dir: Path,
    recording_dispatcher: RecordingBatchDispatcher,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = await standard_headers(client)
    batch_id = (
        await client.post(BATCHES_PATH, json=batch_request(sync=False), headers=headers)
    ).json()["id"]

    def broken(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("engine bug")

    monkeypatch.setattr(batch_anomaly_service, "evaluate_batch", broken)

    # Acknowledged: the failure is recorded on the batch, so Cloud Tasks need not retry.
    assert (await client.post(task_url(batch_id), headers=OIDC_HEADERS)).status_code == 200

    body = (await client.get(batch_url(batch_id), headers=headers)).json()
    assert body["status"] == "FAILED"
    assert body["error_message"] == batch_anomaly_service.INTERNAL_FAILURE_MESSAGE
    assert "engine bug" not in body["error_message"]
    assert not payload_path(upload_dir, batch_id).exists()


async def test_the_local_dispatcher_runs_a_queued_batch_in_the_background(
    client: httpx.AsyncClient, upload_dir: Path
) -> None:
    headers = await standard_headers(client)

    queued = await client.post(BATCHES_PATH, json=batch_request(sync=False), headers=headers)

    # httpx's ASGI transport returns only after the background tasks have run.
    assert queued.status_code == 202, queued.text
    assert queued.json()["status"] == "QUEUED"
    body = (await client.get(batch_url(queued.json()["id"]), headers=headers)).json()
    assert body["status"] == "COMPLETED"
    assert body["anomaly_count"] == 3
    assert not payload_path(upload_dir, body["id"]).exists()


async def test_a_batch_that_cannot_be_queued_is_failed_and_its_payload_removed(
    app: FastAPI, client: httpx.AsyncClient, upload_dir: Path
) -> None:
    app.dependency_overrides[get_batch_task_dispatcher] = FailingBatchDispatcher
    headers = await standard_headers(client)

    response = await client.post(BATCHES_PATH, json=batch_request(sync=False), headers=headers)

    # Never left QUEUED with nothing to run it: the reply already says it failed.
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "FAILED"
    assert body["error_message"]
    assert not payload_path(upload_dir, body["id"]).exists()


# --- (3) Listing, and the demo samples ------------------------------------------------------------


async def test_a_standard_user_lists_only_their_own_batches_newest_first(
    client: httpx.AsyncClient,
) -> None:
    headers = await standard_headers(client)
    first = (await client.post(BATCHES_PATH, json=batch_request(), headers=headers)).json()
    second = (await client.post(BATCHES_PATH, json=batch_request(), headers=headers)).json()
    other = await standard_headers(client)
    await client.post(BATCHES_PATH, json=batch_request(), headers=other)

    response = await client.get(BATCHES_PATH, headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body["items"]] == [second["id"], first["id"]]
    assert body["total"] == 2
    assert all("anomalies" not in item for item in body["items"])
    assert all("storage_key" not in item for item in body["items"])


async def test_a_demo_session_sees_the_two_read_only_samples(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    headers = await demo_headers(client)

    response = await client.get(BATCHES_PATH, headers=headers)

    assert response.status_code == 200
    items = response.json()["items"]
    assert {item["id"] for item in items} == {
        str(batch_id) for batch_id in batch_anomaly_service.SAMPLE_BATCH_IDS
    }
    assert all(item["is_sample"] and item["user_id"] is None for item in items)
    assert all(item["status"] == "COMPLETED" for item in items)
    categories: set[str] = set()
    for item in items:
        detail = (await client.get(batch_url(item["id"]), headers=headers)).json()
        assert len(detail["anomalies"]) == detail["anomaly_count"] > 0
        categories.update(finding["anomaly_category"] for finding in detail["anomalies"])
    assert categories == {
        "AMOUNT_OUTLIER",
        "DUPLICATE_TRANSACTION",
        "ROUND_NUMBER_SPIKE",
        "THRESHOLD_SPLITTING",
        "SUSPICIOUS_DESCRIPTION_OR_INJECTION",
    }


async def test_demo_sessions_share_one_copy_of_the_samples(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    first = await client.get(BATCHES_PATH, headers=await demo_headers(client))
    second = await client.get(BATCHES_PATH, headers=await demo_headers(client))

    assert first.json() == second.json()
    count = await db_session.scalar(
        select(func.count())
        .select_from(TransactionBatchEvaluation)
        .where(TransactionBatchEvaluation.is_sample.is_(True))
    )
    assert count == 2


async def test_a_demo_session_lists_its_own_batches_before_the_samples(
    client: httpx.AsyncClient,
) -> None:
    headers = await demo_headers(client)
    created = (await client.post(BATCHES_PATH, json=batch_request(), headers=headers)).json()

    items = (await client.get(BATCHES_PATH, headers=headers)).json()["items"]

    assert len(items) == 3
    assert items[0]["id"] == created["id"]
    assert [item["is_sample"] for item in items] == [False, True, True]


# --- (4) Tenant isolation -------------------------------------------------------------------------


def assert_not_found(response: httpx.Response) -> None:
    assert response.status_code == 404, response.text
    assert response.json() == {
        "detail": "Transaction batch evaluation not found.",
        "error_code": "BATCH_EVALUATION_NOT_FOUND",
    }


async def test_another_users_batch_is_not_found(client: httpx.AsyncClient) -> None:
    owner = await standard_headers(client)
    batch_id = (await client.post(BATCHES_PATH, json=batch_request(), headers=owner)).json()["id"]

    assert_not_found(await client.get(batch_url(batch_id), headers=await standard_headers(client)))
    assert_not_found(await client.get(batch_url(batch_id), headers=await demo_headers(client)))


async def test_another_demo_sessions_batch_is_not_found(client: httpx.AsyncClient) -> None:
    owner = await demo_headers(client)
    batch_id = (await client.post(BATCHES_PATH, json=batch_request(), headers=owner)).json()["id"]

    assert_not_found(await client.get(batch_url(batch_id), headers=await demo_headers(client)))


async def test_a_standard_user_cannot_read_a_sample(client: httpx.AsyncClient) -> None:
    sample_id = batch_anomaly_service.SAMPLE_BATCH_IDS[0]
    await client.get(BATCHES_PATH, headers=await demo_headers(client))  # seeds the samples

    headers = await standard_headers(client)

    assert_not_found(await client.get(batch_url(sample_id), headers=headers))
    assert (await client.get(BATCHES_PATH, headers=headers)).json()["items"] == []


async def test_an_unknown_batch_is_not_found(client: httpx.AsyncClient) -> None:
    assert_not_found(
        await client.get(batch_url(uuid.uuid4()), headers=await standard_headers(client))
    )


# --- (5) The submission rate limit ----------------------------------------------------------------


@pytest.fixture
async def limited_client(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[httpx.AsyncClient]:
    monkeypatch.setenv("BATCH_EVALUATION_RATE_LIMIT_PER_HOUR", "2")
    get_settings.cache_clear()
    app = build_app(db_session)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


async def test_submissions_past_the_hourly_limit_are_refused_with_retry_after(
    limited_client: httpx.AsyncClient,
) -> None:
    headers = await standard_headers(limited_client)
    for _ in range(2):
        response = await limited_client.post(BATCHES_PATH, json=batch_request(), headers=headers)
        assert response.status_code == 201, response.text

    refused = await limited_client.post(BATCHES_PATH, json=batch_request(), headers=headers)

    assert refused.status_code == 429
    assert refused.json()["error_code"] == "BATCH_EVALUATION_RATE_LIMITED"
    assert 0 < int(refused.headers["Retry-After"]) <= 3600
    # Reading is not limited.
    assert (await limited_client.get(BATCHES_PATH, headers=headers)).status_code == 200


async def test_the_limit_is_shared_by_every_session_from_one_ip(
    limited_client: httpx.AsyncClient,
) -> None:
    for _ in range(2):
        headers = await standard_headers(limited_client)
        await limited_client.post(BATCHES_PATH, json=batch_request(), headers=headers)

    refused = await limited_client.post(
        BATCHES_PATH, json=batch_request(), headers=await demo_headers(limited_client)
    )

    assert refused.status_code == 429


async def test_refused_and_invalid_submissions_count_toward_the_limit(
    limited_client: httpx.AsyncClient,
) -> None:
    headers = await standard_headers(limited_client)
    invalid = await limited_client.post(
        BATCHES_PATH, json=batch_request(transactions=[]), headers=headers
    )
    assert invalid.status_code == 422
    assert (
        await limited_client.post(BATCHES_PATH, json=batch_request(), headers=headers)
    ).status_code == 201

    refused = await limited_client.post(BATCHES_PATH, json=batch_request(), headers=headers)

    assert refused.status_code == 429


async def test_the_batch_limit_is_independent_of_the_upload_limit(
    limited_client: httpx.AsyncClient,
) -> None:
    headers = await standard_headers(limited_client)
    for _ in range(2):
        await limited_client.post(BATCHES_PATH, json=batch_request(), headers=headers)

    upload = await limited_client.post(
        "/api/v1/audits",
        headers=headers,
        files={"file": ("ledger.csv", b"amount,vendor\n10,a\n20,b\n", "text/csv")},
    )

    assert upload.status_code == 202, upload.text


# --- Feature 005 (T012): a sync batch waits a bounded time for a worker slot -------------------

SLOTS_BUSY = {
    "detail": (
        "Batch evaluation workers are currently busy. Please retry or submit with sync=false."
    ),
    "error_code": "BATCH_EVALUATION_RATE_LIMITED",
}


@pytest.fixture
def short_slot_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYNC_BATCH_SLOT_TIMEOUT_SECONDS", "0.05")
    get_settings.cache_clear()


async def batch_count(db_session: AsyncSession) -> int:
    count = await db_session.scalar(select(func.count()).select_from(TransactionBatchEvaluation))
    return count or 0


# A request that waits forever for a slot fails the test instead of hanging the suite.
HANG_GUARD_SECONDS = 10


async def hold_every_report_slot(stack: AsyncExitStack) -> None:
    for _ in range(executive_report_service.REPORT_WORKER_CONCURRENCY):
        await stack.enter_async_context(executive_report_service.report_worker_slot())


@pytest.mark.usefixtures("short_slot_timeout")
async def test_a_sync_batch_is_refused_when_every_slot_stays_busy(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    headers = await standard_headers(client)
    before = await batch_count(db_session)

    async with AsyncExitStack() as stack:
        await hold_every_report_slot(stack)
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            response = await client.post(
                BATCHES_PATH, json=batch_request(sync=True), headers=headers
            )

    assert response.status_code == 429
    assert response.json() == SLOTS_BUSY
    assert response.headers["Retry-After"] == "5"
    assert await batch_count(db_session) == before


@pytest.mark.usefixtures("short_slot_timeout")
async def test_a_sync_batch_runs_once_a_slot_is_free_again(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    headers = await standard_headers(client)
    async with AsyncExitStack() as stack:
        await hold_every_report_slot(stack)
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            refused = await client.post(BATCHES_PATH, json=batch_request(), headers=headers)
    assert refused.status_code == 429

    response = await client.post(BATCHES_PATH, json=batch_request(), headers=headers)

    assert response.status_code == 201, response.text
    assert response.json()["status"] == "COMPLETED"
    assert await batch_count(db_session) == 1


@pytest.mark.usefixtures("short_slot_timeout")
async def test_a_queued_batch_is_accepted_while_every_slot_is_busy(
    client: httpx.AsyncClient, recording_dispatcher: RecordingBatchDispatcher
) -> None:
    # Only sync=true waits for a slot inside the request; a queued batch is just stored.
    headers = await standard_headers(client)

    async with AsyncExitStack() as stack:
        await hold_every_report_slot(stack)
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            response = await client.post(
                BATCHES_PATH, json=batch_request(sync=False), headers=headers
            )

    assert response.status_code == 202, response.text
    assert response.json()["status"] == "QUEUED"
    assert [str(batch_id) for batch_id in recording_dispatcher.batch_ids] == [response.json()["id"]]


async def test_a_sync_batch_waits_up_to_the_configured_timeout(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 2 s is far longer than this slot stays busy, so the request is served, not refused.
    monkeypatch.setenv("SYNC_BATCH_SLOT_TIMEOUT_SECONDS", "2.0")
    get_settings.cache_clear()
    headers = await standard_headers(client)

    async def release_soon(stack: AsyncExitStack) -> None:
        await asyncio.sleep(0.1)
        await stack.aclose()

    stack = AsyncExitStack()
    await hold_every_report_slot(stack)
    releaser = asyncio.create_task(release_soon(stack))
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        response = await client.post(BATCHES_PATH, json=batch_request(), headers=headers)
    await releaser

    assert response.status_code == 201, response.text


# --- Values PostgreSQL cannot store -------------------------------------------------------------


@pytest.mark.parametrize(
    "field",
    ["batch_name", "transaction_id", "timestamp", "counterparty", "category", "description"],
)
async def test_a_nul_character_in_a_batch_is_a_validation_error(
    client: httpx.AsyncClient, db_session: AsyncSession, field: str
) -> None:
    # It used to surface as a 500, for a transaction only once it was flagged and stored.
    headers = await demo_headers(client)
    value = "2026-10\x00-20"
    if field == "batch_name":
        body, location = batch_request(batch_name=value), "body.batch_name"
    else:
        body = batch_request(transactions=[transaction(1, 1000.0, **{field: value})])
        location = f"body.transactions.0.{field}"

    response = await client.post(BATCHES_PATH, headers=headers, json=body)

    assert response.status_code == 422
    assert response.json() == {
        "detail": f"{location}: Invalid value.",
        "error_code": "VALIDATION_ERROR",
    }
    stored = select(func.count()).select_from(TransactionBatchEvaluation)
    assert await db_session.scalar(stored) == 0


# --- AI text in the reader's language -----------------------------------------------------------

NARRATIVES = {
    "en": "The batch carries one executable formula payload.",
    "pt-BR": "O lote traz uma fórmula executável em uma das descrições.",
}


@pytest.fixture
def bilingual_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """A model that writes only the narrative, in the language it is told to."""

    class ScriptedAdvisor:
        enabled = True
        model_name = "gemini-x"

        def __init__(self, settings: Any, *, language: str = "en", **_options: Any) -> None:
            self.narrative = NARRATIVES[language]

        def synthesize(self, prompt: str) -> batch_anomaly_service.LLMBatchEvaluationSynthesis:
            return batch_anomaly_service.LLMBatchEvaluationSynthesis(
                batch_risk_score=10.0, summary_narrative=self.narrative, anomalies=[]
            )

    monkeypatch.setattr(batch_anomaly_service, "VertexAIBatchAdvisor", ScriptedAdvisor)


@pytest.mark.usefixtures("bilingual_model", "upload_dir")
@pytest.mark.parametrize("sync", [True, False], ids=["sync", "queued"])
@pytest.mark.parametrize("asked", [None, "en", "pt-BR"])
async def test_a_batch_is_written_in_the_language_asked_for(
    asked: str | None, sync: bool, client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    headers = await standard_headers(client)
    request = batch_request(sync=sync, **({} if asked is None else {"language": asked}))

    created = await client.post(BATCHES_PATH, json=request, headers=headers)

    assert created.status_code == (201 if sync else 202), created.text
    batch_id = created.json()["id"]
    body = (await client.get(batch_url(batch_id), headers=headers)).json()
    language = asked or "en"
    assert (body["status"], body["is_fallback"], body["language"], body["summary_narrative"]) == (
        "COMPLETED",
        False,
        language,
        NARRATIVES[language],
    )
    assert (await stored_batch(db_session, batch_id)).language == language


async def test_a_batch_the_rules_wrote_says_it_is_english(client: httpx.AsyncClient) -> None:
    created = await client.post(
        BATCHES_PATH,
        json=batch_request(language="pt-BR"),
        headers=await standard_headers(client),
    )

    assert (created.json()["is_fallback"], created.json()["language"]) == (True, "en")


@pytest.mark.usefixtures("bilingual_model", "cloud_tasks_oidc")
async def test_a_payload_queued_by_the_previous_revision_is_english(
    client: httpx.AsyncClient, upload_dir: Path, recording_dispatcher: RecordingBatchDispatcher
) -> None:
    headers = await standard_headers(client)
    queued = await client.post(
        BATCHES_PATH, json=batch_request(sync=False, language="pt-BR"), headers=headers
    )
    path = payload_path(upload_dir, queued.json()["id"])
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload.pop("language") == "pt-BR"
    path.write_text(json.dumps(payload), encoding="utf-8")

    await client.post(task_url(queued.json()["id"]), headers=OIDC_HEADERS)

    body = (await client.get(batch_url(queued.json()["id"]), headers=headers)).json()
    assert (body["status"], body["language"]) == ("COMPLETED", "en")


async def test_an_unknown_batch_language_is_refused(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    response = await client.post(
        BATCHES_PATH, json=batch_request(language="fr"), headers=await standard_headers(client)
    )

    assert response.status_code == 422
    assert response.json()["error_code"] == "VALIDATION_ERROR"
    assert "language" in response.json()["detail"]
    assert await batch_count(db_session) == 0
