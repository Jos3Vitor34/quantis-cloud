"""Integration tests for feature 003's report and export endpoints.

Phase 3 (US1, T012): `GET /api/v1/audits/{job_id}/executive-report`. The report is generated on
the first request, cached on the job (`executive_report`, `executive_report_generated_at`) and
served from that cache until `force=true` regenerates it. Generations (cache misses and forced
ones) are limited to `AUDIT_REPORT_RATE_LIMIT_PER_HOUR` per client IP; cached reads are not.

The suite runs with `VERTEX_AI_ENABLED=false` (the default), so every report here comes from the
deterministic fallback. httpx's ASGI transport returns only after background tasks finish, so an
uploaded job is already audited when the upload response arrives.

Phase 4 (US2, T020) covers `GET /api/v1/audits/{job_id}/export`. Phase 5 (US3, T028) adds the
production paths: the signed URL when the storage provider signs one (a 200 JSON body since
feature 005, T008; it was a 307 redirect), the upload's dispatch through the `TaskDispatcher`,
and the OIDC-guarded Cloud Tasks worker endpoint.
"""

import asyncio
import csv
import io
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import BackgroundTasks, FastAPI
from google.oauth2 import id_token
from openpyxl import Workbook, load_workbook
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_audit_task_dispatcher, get_upload_storage
from app.core.config import get_settings
from app.core.security import create_access_token, decode_access_token
from app.models import Anomaly, AuditJob, User
from app.models.audit_job import AuditJobStatus
from app.schemas.audit import AuditMetadataSummary, ExecutiveReportResponse
from app.services import (
    audit_service,
    excel_exporter,
    executive_report_service,
    storage_service,
)
from tests.utils import build_app

AUDITS_PATH = "/api/v1/audits"
DEMO_PATH = "/api/v1/auth/demo"
REGISTER_PATH = "/api/v1/auth/register"
LOGIN_PATH = "/api/v1/auth/login"
SAMPLE_LEDGER = Path(__file__).resolve().parents[3] / "sample_data" / "demo_ledger_anomalies.csv"
# Five distinct invoices with ordinary amounts: no detector fires.
CLEAN_CSV = (
    b"invoice_id,vendor,amount\n"
    b"INV-001,Acme,120.00\n"
    b"INV-002,Globex,135.50\n"
    b"INV-003,Initech,128.25\n"
    b"INV-004,Umbrella,131.75\n"
    b"INV-005,Hooli,126.40\n"
)
SAMPLE_FILENAMES = {
    "Q3_2026_Accounts_Payable_Ledger.xlsx",
    "FY2026_Travel_Expense_Reimbursements.csv",
}
SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
FALLBACK_MODEL = "deterministic-fallback-v1"
NOT_FOUND = {"detail": "Audit job not found.", "error_code": "AUDIT_JOB_NOT_FOUND"}
NOT_COMPLETED = {
    "detail": "Audit job has not completed processing yet.",
    "error_code": "AUDIT_JOB_NOT_COMPLETED",
}


@pytest.fixture(autouse=True)
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "uploads"
    monkeypatch.setenv("LOCAL_UPLOAD_DIR", str(directory))
    get_settings.cache_clear()
    return directory


@pytest.fixture
def paused_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the background audit from running, to inspect a job as the upload left it."""

    async def do_not_process(job_id: uuid.UUID) -> None:
        return None

    monkeypatch.setattr(audit_service, "process_audit_job", do_not_process)


@pytest.fixture
async def limited_client(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[httpx.AsyncClient]:
    """A client whose app allows two report generations per hour."""
    monkeypatch.setenv("AUDIT_REPORT_RATE_LIMIT_PER_HOUR", "2")
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=build_app(db_session))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def report_path(job_id: str | uuid.UUID) -> str:
    return f"{AUDITS_PATH}/{job_id}/executive-report"


async def demo_token(client: httpx.AsyncClient) -> str:
    response = await client.post(DEMO_PATH)
    assert response.status_code == 200
    token: str = response.json()["access_token"]
    return token


async def standard_token(client: httpx.AsyncClient) -> str:
    credentials = {"email": f"cfo-{uuid.uuid4().hex[:8]}@quantis.io", "password": "Audit2026!"}
    assert (await client.post(REGISTER_PATH, json=credentials)).status_code == 201
    response = await client.post(LOGIN_PATH, json=credentials)
    assert response.status_code == 200
    token: str = response.json()["access_token"]
    return token


async def upload(
    client: httpx.AsyncClient, token: str, content: bytes = b"", filename: str = "ledger.csv"
) -> str:
    response = await client.post(
        AUDITS_PATH,
        headers=bearer(token),
        files={"file": (filename, content or SAMPLE_LEDGER.read_bytes(), "text/csv")},
    )
    assert response.status_code == 202, response.text
    job_id: str = response.json()["id"]
    return job_id


async def get_report(
    client: httpx.AsyncClient,
    token: str,
    job_id: str | uuid.UUID,
    *,
    force: bool | None = None,
    language: str | None = None,
) -> httpx.Response:
    params = {} if force is None else {"force": str(force).lower()}
    if language is not None:
        params["language"] = language
    return await client.get(report_path(job_id), headers=bearer(token), params=params)


async def generated_report(
    client: httpx.AsyncClient,
    token: str,
    job_id: str | uuid.UUID,
    *,
    force: bool | None = None,
    language: str | None = None,
) -> dict[str, Any]:
    response = await get_report(client, token, job_id, force=force, language=language)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def stored_job(db_session: AsyncSession, job_id: str | uuid.UUID) -> AuditJob:
    db_session.expire_all()
    job = await db_session.scalar(select(AuditJob).where(AuditJob.id == uuid.UUID(str(job_id))))
    assert job is not None
    return job


async def sample_ids(client: httpx.AsyncClient, token: str) -> list[str]:
    response = await client.get(AUDITS_PATH, headers=bearer(token))
    assert response.status_code == 200
    items = response.json()["items"]
    assert {item["filename"] for item in items if item["is_sample"]} == SAMPLE_FILENAMES
    return [item["id"] for item in items if item["is_sample"]]


async def job_in_status(
    client: httpx.AsyncClient, db_session: AsyncSession, status: AuditJobStatus
) -> tuple[str, uuid.UUID]:
    """A standard user's job written straight to the database in `status`."""
    token = await standard_token(client)
    job = AuditJob(
        user_id=decode_access_token(token).sub,
        is_sample=False,
        filename="ledger.csv",
        file_format="CSV",
        file_size_bytes=100,
        status=status,
        anomaly_count=0,
        error_message="The spreadsheet has no data rows." if status == "FAILED" else None,
        completed_at=datetime.now(UTC) if status == "FAILED" else None,
    )
    db_session.add(job)
    await db_session.flush()
    return token, job.id


def parse_generated_at(report: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(report["generated_at"])


# (1) First-time synthesis and persistence -------------------------------------------------------


async def test_the_first_request_generates_and_caches_the_report(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    assert (await stored_job(db_session, job_id)).executive_report is None
    before = datetime.now(UTC)

    report = await generated_report(client, token, job_id)

    ExecutiveReportResponse.model_validate(report)
    assert report["job_id"] == job_id
    job = await stored_job(db_session, job_id)
    assert job.executive_report == report
    assert job.executive_report_generated_at == parse_generated_at(report)
    assert before <= parse_generated_at(report) <= datetime.now(UTC)


async def test_the_report_reconciles_every_count_with_the_metadata_summary(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)

    report = await generated_report(client, token, job_id)

    job = await stored_job(db_session, job_id)
    summary = AuditMetadataSummary.model_validate(job.metadata_summary)
    assert report["total_anomalies"] == summary.total_detected_anomalies == job.anomaly_count == 12
    assert report["severity_breakdown"] == {
        severity: summary.anomaly_counts_by_severity.get(severity, 0) for severity in SEVERITIES
    }
    assert report["key_patterns"], "a ledger with 12 findings has patterns to report"
    for pattern in report["key_patterns"]:
        assert pattern["anomaly_count"] == summary.anomaly_counts_by_type[pattern["anomaly_type"]]
    assert 1 <= len(report["priority_remediation_actions"]) <= 10
    assert report["total_calculated_financial_exposure"] >= 0.0


async def test_without_vertex_ai_the_report_is_the_deterministic_fallback(
    client: httpx.AsyncClient,
) -> None:
    assert get_settings().VERTEX_AI_ENABLED is False
    token = await standard_token(client)
    job_id = await upload(client, token)

    report = await generated_report(client, token, job_id)

    assert (report["is_fallback"], report["model_name"]) == (True, FALLBACK_MODEL)


async def test_a_clean_audit_gets_a_clean_attestation(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token, CLEAN_CSV)
    assert (await stored_job(db_session, job_id)).anomaly_count == 0

    report = await generated_report(client, token, job_id)

    assert report["total_anomalies"] == 0
    assert report["severity_breakdown"] == dict.fromkeys(SEVERITIES, 0)
    assert report["key_patterns"] == []
    assert report["total_calculated_financial_exposure"] == 0.0
    assert report["priority_remediation_actions"]


# (2) Idempotent cached reads --------------------------------------------------------------------


async def test_repeated_reads_return_the_cached_report(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    first = await generated_report(client, token, job_id)

    again = await generated_report(client, token, job_id)
    explicit = await generated_report(client, token, job_id, force=False)

    assert again == first
    assert explicit == first
    job = await stored_job(db_session, job_id)
    assert job.executive_report_generated_at == parse_generated_at(first)


async def test_a_cached_report_is_served_without_generating_it_again(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    cached = await generated_report(client, token, job_id)
    # Rewrite the cached payload: a read must return it as stored, not a fresh synthesis.
    job = await stored_job(db_session, job_id)
    job.executive_report = {**cached, "executive_summary": "Cached summary served as stored."}
    await db_session.commit()

    report = await generated_report(client, token, job_id)

    assert report["executive_summary"] == "Cached summary served as stored."
    assert report["generated_at"] == cached["generated_at"]


async def test_cached_reads_do_not_consume_the_generation_budget(
    limited_client: httpx.AsyncClient,
) -> None:
    token = await standard_token(limited_client)
    job_id = await upload(limited_client, token)
    await generated_report(limited_client, token, job_id)

    for _ in range(5):
        await generated_report(limited_client, token, job_id)

    # Both generations of the budget are still there: one used, one left for this force.
    forced = await get_report(limited_client, token, job_id, force=True)
    assert forced.status_code == 200


# (3) force=true regeneration --------------------------------------------------------------------


async def test_force_regenerates_and_replaces_the_cached_report(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    first = await generated_report(client, token, job_id)

    forced = await generated_report(client, token, job_id, force=True)

    assert parse_generated_at(forced) > parse_generated_at(first)
    job = await stored_job(db_session, job_id)
    assert job.executive_report == forced
    assert job.executive_report_generated_at == parse_generated_at(forced)
    # Later plain reads serve the regenerated report.
    assert await generated_report(client, token, job_id) == forced


async def test_force_on_an_uncached_job_generates_the_first_report(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)

    report = await generated_report(client, token, job_id, force=True)

    assert (await stored_job(db_session, job_id)).executive_report == report


# (4) Generation rate limit (10/hour/IP; 2 in `limited_client`) ----------------------------------


async def test_the_generation_after_the_budget_is_rate_limited(
    limited_client: httpx.AsyncClient,
) -> None:
    token = await standard_token(limited_client)
    job_id = await upload(limited_client, token)
    await generated_report(limited_client, token, job_id)
    await generated_report(limited_client, token, job_id, force=True)

    response = await get_report(limited_client, token, job_id, force=True)

    assert response.status_code == 429
    assert response.json() == {
        "detail": response.json()["detail"],
        "error_code": "AUDIT_REPORT_RATE_LIMITED",
    }
    assert response.json()["detail"]
    retry_after = int(response.headers["Retry-After"])
    assert 0 < retry_after <= 3600


async def test_uncached_generations_count_toward_the_budget(
    limited_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(limited_client)
    first, second, third = [await upload(limited_client, token) for _ in range(3)]
    await generated_report(limited_client, token, first)
    await generated_report(limited_client, token, second)

    response = await get_report(limited_client, token, third)

    assert response.status_code == 429
    assert response.json()["error_code"] == "AUDIT_REPORT_RATE_LIMITED"
    assert (await stored_job(db_session, third)).executive_report is None


async def test_cached_reads_still_succeed_once_the_budget_is_spent(
    limited_client: httpx.AsyncClient,
) -> None:
    token = await standard_token(limited_client)
    job_id = await upload(limited_client, token)
    cached = await generated_report(limited_client, token, job_id)
    await generated_report(limited_client, token, job_id, force=True)
    refused = await get_report(limited_client, token, job_id, force=True)
    assert refused.status_code == 429

    response = await get_report(limited_client, token, job_id)

    assert response.status_code == 200
    assert response.json()["generated_at"] != cached["generated_at"]  # the forced one


async def test_a_refused_regeneration_keeps_the_cached_report(
    limited_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(limited_client)
    job_id = await upload(limited_client, token)
    await generated_report(limited_client, token, job_id)
    latest = await generated_report(limited_client, token, job_id, force=True)

    assert (await get_report(limited_client, token, job_id, force=True)).status_code == 429

    job = await stored_job(db_session, job_id)
    assert job.executive_report == latest
    assert job.executive_report_generated_at == parse_generated_at(latest)


async def test_rejected_lookups_do_not_consume_the_generation_budget(
    limited_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    # Tenant lookup and the completion guard run before the rate limit (research.md section 2).
    token, pending_id = await job_in_status(limited_client, db_session, "PENDING")
    for _ in range(3):
        assert (await get_report(limited_client, token, uuid.uuid4())).status_code == 404
        assert (await get_report(limited_client, token, pending_id, force=True)).status_code == 409
    job_id = await upload(limited_client, token)

    assert (await get_report(limited_client, token, job_id)).status_code == 200
    assert (await get_report(limited_client, token, job_id, force=True)).status_code == 200


async def test_the_generation_budget_is_per_client_ip_across_users(
    limited_client: httpx.AsyncClient,
) -> None:
    first_user = await standard_token(limited_client)
    second_user = await standard_token(limited_client)
    first_job = await upload(limited_client, first_user)
    second_job = await upload(limited_client, second_user)
    await generated_report(limited_client, first_user, first_job)
    await generated_report(limited_client, first_user, first_job, force=True)

    response = await get_report(limited_client, second_user, second_job)

    assert response.status_code == 429


async def test_the_generation_budget_is_independent_of_the_upload_limit(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUDIT_UPLOAD_RATE_LIMIT_PER_HOUR", "1")
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=build_app(db_session))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        token = await standard_token(client)
        job_id = await upload(client, token)

        first = await get_report(client, token, job_id)
        forced = await get_report(client, token, job_id, force=True)

    assert (first.status_code, forced.status_code) == (200, 200)


# (5) Demo sessions and the shared sample audits -------------------------------------------------


async def test_a_demo_user_reads_and_regenerates_both_sample_reports(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await demo_token(client)

    for sample_id in await sample_ids(client, token):
        report = await generated_report(client, token, sample_id)
        forced = await generated_report(client, token, sample_id, force=True)

        job = await stored_job(db_session, sample_id)
        summary = AuditMetadataSummary.model_validate(job.metadata_summary)
        assert report["job_id"] == forced["job_id"] == sample_id
        assert report["total_anomalies"] == summary.total_detected_anomalies == job.anomaly_count
        assert report["severity_breakdown"] == {
            severity: summary.anomaly_counts_by_severity.get(severity, 0) for severity in SEVERITIES
        }
        assert parse_generated_at(forced) > parse_generated_at(report)
        assert job.executive_report == forced


async def test_a_sample_report_is_cached_for_every_demo_session(
    client: httpx.AsyncClient,
) -> None:
    first = await demo_token(client)
    sample_id = (await sample_ids(client, first))[0]
    cached = await generated_report(client, first, sample_id)
    second = await demo_token(client)

    assert await generated_report(client, second, sample_id) == cached


async def test_a_demo_user_gets_a_report_for_their_own_upload(client: httpx.AsyncClient) -> None:
    token = await demo_token(client)
    job_id = await upload(client, token)

    report = await generated_report(client, token, job_id)

    assert (report["job_id"], report["total_anomalies"]) == (job_id, 12)


async def test_demo_sample_generations_are_rate_limited_too(
    limited_client: httpx.AsyncClient,
) -> None:
    token = await demo_token(limited_client)
    first, second = await sample_ids(limited_client, token)
    await generated_report(limited_client, token, first)
    await generated_report(limited_client, token, second)

    forced = await get_report(limited_client, token, first, force=True)
    cached = await get_report(limited_client, token, second)

    assert forced.status_code == 429
    assert forced.json()["error_code"] == "AUDIT_REPORT_RATE_LIMITED"
    assert cached.status_code == 200


async def test_an_expired_demo_session_cannot_read_a_report(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    started = datetime.now(UTC) - timedelta(minutes=61)
    user = User(
        email=f"demo-{uuid.uuid4()}@demo.quantis.local",
        hashed_password="locked",
        is_demo=True,
        created_at=started,
        updated_at=started,
    )
    db_session.add(user)
    await db_session.flush()
    token = create_access_token(
        user_id=user.id, email=user.email, is_demo=True, expires_in=timedelta(minutes=15)
    )

    response = await get_report(client, token, uuid.uuid4())

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_DEMO_SESSION_EXPIRED"


# (6) Tenant isolation: 404 AUDIT_JOB_NOT_FOUND --------------------------------------------------


@pytest.mark.parametrize("force", [None, True])
async def test_a_user_cannot_read_another_users_report(
    force: bool | None, client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    owner = await standard_token(client)
    job_id = await upload(client, owner)
    intruder = await standard_token(client)

    response = await get_report(client, intruder, job_id, force=force)
    unknown = await get_report(client, intruder, uuid.uuid4(), force=force)

    assert (response.status_code, response.json()) == (404, NOT_FOUND)
    # Indistinguishable from a job that does not exist, and nothing was generated.
    assert (unknown.status_code, unknown.json()) == (404, NOT_FOUND)
    assert (await stored_job(db_session, job_id)).executive_report is None


async def test_a_demo_user_cannot_read_another_demo_sessions_report(
    client: httpx.AsyncClient,
) -> None:
    owner = await demo_token(client)
    job_id = await upload(client, owner)
    intruder = await demo_token(client)

    response = await get_report(client, intruder, job_id)

    assert (response.status_code, response.json()) == (404, NOT_FOUND)


@pytest.mark.parametrize("force", [None, True])
async def test_a_standard_user_cannot_read_a_sample_report(
    force: bool | None, client: httpx.AsyncClient
) -> None:
    sample_id = (await sample_ids(client, await demo_token(client)))[0]
    token = await standard_token(client)

    response = await get_report(client, token, sample_id, force=force)

    assert (response.status_code, response.json()) == (404, NOT_FOUND)


async def test_a_demo_user_cannot_read_a_standard_users_report(
    client: httpx.AsyncClient,
) -> None:
    owner = await standard_token(client)
    job_id = await upload(client, owner)
    demo = await demo_token(client)

    response = await get_report(client, demo, job_id)

    assert (response.status_code, response.json()) == (404, NOT_FOUND)


# (7) Unfinished jobs: 409 AUDIT_JOB_NOT_COMPLETED -----------------------------------------------


@pytest.mark.parametrize("force", [None, True])
@pytest.mark.parametrize("status", ["PENDING", "PROCESSING", "FAILED"])
async def test_an_unfinished_job_has_no_report(
    status: AuditJobStatus,
    force: bool | None,
    client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    token, job_id = await job_in_status(client, db_session, status)

    response = await get_report(client, token, job_id, force=force)

    assert (response.status_code, response.json()) == (409, NOT_COMPLETED)
    job = await stored_job(db_session, job_id)
    assert (job.executive_report, job.executive_report_generated_at) == (None, None)


@pytest.mark.usefixtures("paused_worker")
async def test_a_just_uploaded_job_has_no_report_yet(client: httpx.AsyncClient) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)

    response = await get_report(client, token, job_id)

    assert (response.status_code, response.json()) == (409, NOT_COMPLETED)


async def test_another_tenants_unfinished_job_is_not_found_rather_than_not_completed(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    _, job_id = await job_in_status(client, db_session, "PENDING")
    intruder = await standard_token(client)

    response = await get_report(client, intruder, job_id)

    assert (response.status_code, response.json()) == (404, NOT_FOUND)


# Review fixes: concurrent first requests and stale cache payloads ------------------------------


async def test_a_report_cached_while_waiting_for_the_worker_is_served_without_a_generation(
    limited_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    # Two first requests (two tabs, or React StrictMode's double effect) both miss the cache;
    # the second waits for the worker slot while the first generates and caches the report.
    token = await standard_token(limited_client)
    job_id = await upload(limited_client, token)
    cached = {
        **ExecutiveReportResponse.model_validate(
            await generated_report(limited_client, token, await upload(limited_client, token))
        ).model_dump(mode="json"),
        "job_id": job_id,
        "executive_summary": "Written by the request that won the race.",
    }
    held_a_transaction: list[bool] = []

    @asynccontextmanager
    async def slot_after_another_request() -> AsyncIterator[None]:
        held_a_transaction.append(db_session.in_transaction())
        await db_session.execute(
            update(AuditJob)
            .where(AuditJob.id == uuid.UUID(job_id))
            .values(
                executive_report=cached,
                executive_report_generated_at=datetime.fromisoformat(cached["generated_at"]),
            )
        )
        await db_session.commit()
        yield

    def no_generation(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the report must not be generated twice")

    third = await upload(limited_client, token)
    # Scoped, so the db_session fixture's own patches stay in place.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(executive_report_service, "report_worker_slot", slot_after_another_request)
        patch.setattr(executive_report_service, "generate_executive_report", no_generation)

        report = await generated_report(limited_client, token, job_id)

    assert report == cached
    # The request released its connection before waiting for the slot.
    assert held_a_transaction == [False]
    # Its token was refunded: one generation is still left in the budget of two.
    assert (await get_report(limited_client, token, third)).status_code == 200


async def test_a_forced_regeneration_does_not_reuse_a_report_cached_meanwhile(
    client: httpx.AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    first = await generated_report(client, token, job_id)
    real_slot = executive_report_service.report_worker_slot

    @asynccontextmanager
    async def slot_after_another_request() -> AsyncIterator[None]:
        await db_session.execute(
            update(AuditJob)
            .where(AuditJob.id == uuid.UUID(job_id))
            .values(executive_report={**first, "executive_summary": "Another request's report."})
        )
        await db_session.commit()
        async with real_slot():
            yield

    monkeypatch.setattr(executive_report_service, "report_worker_slot", slot_after_another_request)

    forced = await generated_report(client, token, job_id, force=True)

    assert forced["executive_summary"] != "Another request's report."
    assert parse_generated_at(forced) > parse_generated_at(first)
    assert (await stored_job(db_session, job_id)).executive_report == forced


async def test_a_cached_payload_that_no_longer_validates_is_regenerated(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    job = await stored_job(db_session, job_id)
    job.executive_report = {"executive_summary": "an older shape of the report"}
    await db_session.commit()

    report = await generated_report(client, token, job_id)

    ExecutiveReportResponse.model_validate(report)
    assert (await stored_job(db_session, job_id)).executive_report == report


# agy's post-Phase 3 rulings (T017a) -------------------------------------------------------------


def scripted_advisor(executive_summary: str, portuguese: str = "") -> type:
    """A stand-in for `VertexAIAdvisor` that is enabled and returns a fixed synthesis."""

    class ScriptedAdvisor:
        enabled = True

        def __init__(self, settings: Any, *, language: str = "en", **_options: Any) -> None:
            self.settings = settings
            self.summary = executive_summary if language == "en" else portuguese

        def synthesize(self, prompt: str) -> executive_report_service.LLMExecutiveSynthesis:
            return executive_report_service.LLMExecutiveSynthesis.model_validate(
                {
                    "executive_summary": self.summary,
                    "total_anomalies": 1,
                    "severity_breakdown": {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0},
                    "key_patterns": [],
                    "priority_remediation_actions": [
                        {
                            "priority": "IMMEDIATE",
                            "control_area": "Accounts Payable Approval Controls",
                            "action": "Review every flagged payment before it is released.",
                        }
                    ],
                }
            )

    return ScriptedAdvisor


async def test_model_prose_with_only_audit_figures_is_served(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    summary_text = "The ledger shows material formula injection and duplicate payment risk."
    monkeypatch.setattr(executive_report_service, "VertexAIAdvisor", scripted_advisor(summary_text))

    report = await generated_report(client, token, job_id)

    assert (report["is_fallback"], report["executive_summary"]) == (False, summary_text)


async def test_model_prose_with_an_invented_figure_falls_back(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    invented = "Outliers put an estimated $9,876,543 of payments at risk this quarter."
    monkeypatch.setattr(executive_report_service, "VertexAIAdvisor", scripted_advisor(invented))

    report = await generated_report(client, token, job_id)

    assert (report["is_fallback"], report["model_name"]) == (True, FALLBACK_MODEL)
    assert "9,876,543" not in report["executive_summary"]
    assert (await stored_job(db_session, job_id)).executive_report == report


def no_model_call(*_args: Any, **_kwargs: Any) -> Any:
    raise AssertionError("the report must not be generated again")


async def test_force_keeps_the_ai_report_of_a_shared_sample(
    limited_client: httpx.AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Every demo visitor shares the samples: one of them must not spend the model's daily
    # attempts, nor throw away the cached workbook, on a report that is already there.
    token = await demo_token(limited_client)
    first, second = await sample_ids(limited_client, token)
    monkeypatch.setattr(
        executive_report_service, "VertexAIAdvisor", scripted_advisor("The ledger needs a review.")
    )
    saved = await generated_report(limited_client, token, first)
    assert saved["is_fallback"] is False
    await exported(limited_client, token, first)

    with monkeypatch.context() as patch:
        patch.setattr(executive_report_service, "generate_executive_report", no_model_call)
        for _ in range(3):
            assert await generated_report(limited_client, token, first, force=True) == saved

    job = await stored_job(db_session, first)
    assert job.executive_report == saved
    assert job.export_storage_key == f"{first}.export.xlsx"
    # Nothing was generated, so nothing was spent: one of the two generations is still left.
    assert (await get_report(limited_client, token, second)).status_code == 200


async def test_force_gives_a_shared_sample_its_first_ai_report(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await demo_token(client)
    sample_id = (await sample_ids(client, token))[0]
    assert (await generated_report(client, token, sample_id))["is_fallback"] is True
    monkeypatch.setattr(
        executive_report_service, "VertexAIAdvisor", scripted_advisor("The ledger needs a review.")
    )

    forced = await generated_report(client, token, sample_id, force=True)

    assert (forced["is_fallback"], forced["executive_summary"]) == (
        False,
        "The ledger needs a review.",
    )


async def test_a_forced_sample_report_reuses_the_ai_report_saved_while_it_waited(
    limited_client: httpx.AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await demo_token(limited_client)
    first, second = await sample_ids(limited_client, token)
    fallback = await generated_report(limited_client, token, first)
    by_ai = {**fallback, "is_fallback": False, "model_name": "gemini-4-hydrogen"}

    @asynccontextmanager
    async def slot_after_another_request() -> AsyncIterator[None]:
        await db_session.execute(
            update(AuditJob)
            .where(AuditJob.id == uuid.UUID(first))
            .values(executive_report=by_ai)
            .execution_options(synchronize_session=False)
        )
        await db_session.commit()
        yield

    with monkeypatch.context() as patch:
        patch.setattr(executive_report_service, "report_worker_slot", slot_after_another_request)
        patch.setattr(executive_report_service, "generate_executive_report", no_model_call)
        assert await generated_report(limited_client, token, first, force=True) == by_ai

    # The generation it did not need was refunded.
    assert (await get_report(limited_client, token, second)).status_code == 200


async def test_a_report_is_generated_while_an_audit_holds_the_worker_slot(
    client: httpx.AsyncClient,
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)

    # AUDIT_WORKER_CONCURRENCY is 1: a running audit holds the only audit slot.
    async with audit_service.worker_slot(), asyncio.timeout(10):
        report = await generated_report(client, token, job_id)

    assert report["job_id"] == job_id


# Phase 4 / US2 (T020): GET /api/v1/audits/{job_id}/export ---------------------------------------

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EXPORT_SHEETS = ["Executive KPI Dashboard", "Highlighted Audited Data", "Anomaly Findings Log"]


def export_path(job_id: str | uuid.UUID) -> str:
    return f"{AUDITS_PATH}/{job_id}/export"


async def exported(client: httpx.AsyncClient, token: str, job_id: str | uuid.UUID) -> Workbook:
    response = await client.get(export_path(job_id), headers=bearer(token))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE
    return load_workbook(io.BytesIO(response.content))


def ledger_xlsx() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    for row in csv.reader(io.StringIO(SAMPLE_LEDGER.read_text(encoding="utf-8"))):
        sheet.append([cell or None for cell in row])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


async def test_a_csv_audit_exports_and_caches_the_highlighted_workbook(
    client: httpx.AsyncClient, db_session: AsyncSession, upload_dir: Path
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)

    workbook = await exported(client, token, job_id)

    assert workbook.sheetnames == EXPORT_SHEETS
    data = workbook["Highlighted Audited Data"]
    assert data.max_row == 64  # header + 63 data rows
    assert data["G62"].value == "'=CMD|' /C calc'!A0"
    assert data["G62"].data_type == "s"
    key = f"{job_id}.export.xlsx"
    assert (await stored_job(db_session, job_id)).export_storage_key == key
    assert (upload_dir / key).is_file()


@pytest.mark.parametrize(("basis", "row_index"), [("DATA_ROW", 2), ("PHYSICAL", 5)])
async def test_an_export_highlights_a_job_of_either_row_numbering(
    client: httpx.AsyncClient, db_session: AsyncSession, basis: str, row_index: int
) -> None:
    # The second data row, without its amount, is row 5 of the file and row 3 of the export.
    content = b"\nid,vendor,amount\nA,Acme,1\n\nB,Beta,\nC,Gamma,3\n"
    token = await standard_token(client)
    job_id = await upload(client, token, content)
    await db_session.execute(
        update(AuditJob).where(AuditJob.id == uuid.UUID(job_id)).values(row_index_basis=basis)
    )
    await db_session.execute(
        update(Anomaly)
        .where(Anomaly.audit_job_id == uuid.UUID(job_id), Anomaly.column_name == "amount")
        .values(row_index=row_index)
    )
    await db_session.commit()

    sheet = (await exported(client, token, job_id))["Highlighted Audited Data"]

    assert [cell.coordinate for row in sheet["A2:C4"] for cell in row if cell.comment] == ["C3"]


async def test_an_upload_with_blank_rows_is_highlighted_on_the_right_row(
    client: httpx.AsyncClient,
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token, b"\nid,vendor,amount\nA,Acme,1\n\nB,Beta,\nC,Gamma,3\n")

    workbook = await exported(client, token, job_id)

    # Beta: row 5 of the file, and row 3 of a sheet that leaves the blank rows out.
    assert workbook["Anomaly Findings Log"]["D2"].value == 5
    sheet = workbook["Highlighted Audited Data"]
    assert [cell.coordinate for row in sheet["A2:C4"] for cell in row if cell.comment] == ["C3"]


async def test_an_xlsx_audit_exports_the_highlighted_workbook(client: httpx.AsyncClient) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token, ledger_xlsx(), filename="ledger.xlsx")

    response = await client.get(export_path(job_id), headers=bearer(token))

    assert response.status_code == 200
    assert response.headers["content-disposition"] == (
        'attachment; filename="ledger_audit_report.xlsx"'
    )
    workbook = load_workbook(io.BytesIO(response.content))
    assert workbook.sheetnames == EXPORT_SHEETS
    assert workbook["Highlighted Audited Data"].max_row == 64


async def test_a_cached_export_is_served_without_building_it_again(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    first = await client.get(export_path(job_id), headers=bearer(token))

    def no_build(*args: Any, **kwargs: Any) -> bytes:
        raise AssertionError("the cached workbook must be reused")

    monkeypatch.setattr(excel_exporter, "build_highlighted_audit_workbook", no_build)
    second = await client.get(export_path(job_id), headers=bearer(token))

    assert second.status_code == 200
    assert second.content == first.content


async def test_an_evicted_export_file_is_rebuilt(
    client: httpx.AsyncClient, upload_dir: Path
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    await exported(client, token, job_id)
    (upload_dir / f"{job_id}.export.xlsx").unlink()

    workbook = await exported(client, token, job_id)

    assert workbook.sheetnames == EXPORT_SHEETS
    assert (upload_dir / f"{job_id}.export.xlsx").is_file()


async def test_the_export_builds_inside_the_audit_worker_slot(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    entered: list[str] = []
    real_slot = audit_service.worker_slot

    @asynccontextmanager
    async def recording_slot() -> AsyncIterator[None]:
        entered.append("slot")
        async with real_slot():
            yield

    monkeypatch.setattr(audit_service, "worker_slot", recording_slot)

    await exported(client, token, job_id)

    assert entered == ["slot"]


async def test_the_dashboard_shows_the_cached_executive_report(client: httpx.AsyncClient) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    report = await generated_report(client, token, job_id)

    dashboard = (await exported(client, token, job_id))["Executive KPI Dashboard"]

    texts = [cell.value for row in dashboard.iter_rows() for cell in row]
    assert report["executive_summary"] in texts


async def test_a_regenerated_report_invalidates_the_cached_export(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    await exported(client, token, job_id)

    await generated_report(client, token, job_id, force=True)

    assert (await stored_job(db_session, job_id)).export_storage_key is None


async def test_a_completed_job_without_its_source_file_still_exports(
    client: httpx.AsyncClient, upload_dir: Path
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    (upload_dir / f"{job_id}.csv").unlink()

    workbook = await exported(client, token, job_id)

    data = workbook["Highlighted Audited Data"]
    assert "no longer available" in str(data["A2"].value)
    assert workbook["Anomaly Findings Log"].max_row == 13


@pytest.mark.parametrize("sample_filename", sorted(SAMPLE_FILENAMES))
async def test_a_demo_user_exports_both_samples_without_their_files_on_disk(
    sample_filename: str, client: httpx.AsyncClient, upload_dir: Path
) -> None:
    token = await demo_token(client)
    response = await client.get(AUDITS_PATH, headers=bearer(token))
    sample = next(i for i in response.json()["items"] if i["filename"] == sample_filename)
    assert not (upload_dir / f"{sample['id']}.{sample['file_format'].lower()}").is_file()

    workbook = await exported(client, token, sample["id"])

    assert workbook.sheetnames == EXPORT_SHEETS
    assert workbook["Highlighted Audited Data"].max_row == sample["row_count"] + 1
    assert workbook["Anomaly Findings Log"].max_row == sample["anomaly_count"] + 1


async def test_a_user_cannot_export_another_users_audit(client: httpx.AsyncClient) -> None:
    owner = await standard_token(client)
    job_id = await upload(client, owner)

    response = await client.get(export_path(job_id), headers=bearer(await standard_token(client)))

    assert (response.status_code, response.json()) == (404, NOT_FOUND)


async def test_a_standard_user_cannot_export_a_sample(client: httpx.AsyncClient) -> None:
    sample_id = (await sample_ids(client, await demo_token(client)))[0]

    response = await client.get(
        export_path(sample_id), headers=bearer(await standard_token(client))
    )

    assert (response.status_code, response.json()) == (404, NOT_FOUND)


async def test_a_demo_user_cannot_export_another_demo_sessions_audit(
    client: httpx.AsyncClient,
) -> None:
    first = await demo_token(client)
    job_id = await upload(client, first)

    response = await client.get(export_path(job_id), headers=bearer(await demo_token(client)))

    assert (response.status_code, response.json()) == (404, NOT_FOUND)


@pytest.mark.parametrize("status", ["PENDING", "PROCESSING", "FAILED"])
async def test_an_unfinished_job_cannot_be_exported(
    status: AuditJobStatus, client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token, job_id = await job_in_status(client, db_session, status)

    response = await client.get(export_path(job_id), headers=bearer(token))

    assert (response.status_code, response.json()) == (409, NOT_COMPLETED)


# Phase 4 review fixes: export cache under concurrency and storage failures ----------------------


async def test_a_report_regenerated_during_the_build_keeps_the_export_uncached(
    client: httpx.AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    real_slot = audit_service.worker_slot

    @asynccontextmanager
    async def slot_after_a_regeneration() -> AsyncIterator[None]:
        # Another request writes a new report (and clears the cache) while this build waits.
        await db_session.execute(
            update(AuditJob)
            .where(AuditJob.id == uuid.UUID(job_id))
            .values(executive_report_generated_at=datetime.now(UTC), export_storage_key=None)
        )
        await db_session.commit()
        async with real_slot():
            yield

    monkeypatch.setattr(audit_service, "worker_slot", slot_after_a_regeneration)

    workbook = await exported(client, token, job_id)

    assert workbook.sheetnames == EXPORT_SHEETS
    # The workbook quotes the older report, so it must not become the cached export.
    assert (await stored_job(db_session, job_id)).export_storage_key is None


async def test_an_export_cached_while_waiting_for_the_slot_is_served_without_a_build(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    upload_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    key = f"{job_id}.export.xlsx"
    built_elsewhere = ledger_xlsx()
    real_slot = audit_service.worker_slot

    @asynccontextmanager
    async def slot_after_another_export() -> AsyncIterator[None]:
        (upload_dir / key).write_bytes(built_elsewhere)
        await db_session.execute(
            update(AuditJob).where(AuditJob.id == uuid.UUID(job_id)).values(export_storage_key=key)
        )
        await db_session.commit()
        async with real_slot():
            yield

    def no_build(*args: Any, **kwargs: Any) -> bytes:
        raise AssertionError("the workbook cached meanwhile must be reused")

    monkeypatch.setattr(audit_service, "worker_slot", slot_after_another_export)
    monkeypatch.setattr(excel_exporter, "build_highlighted_audit_workbook", no_build)

    response = await client.get(export_path(job_id), headers=bearer(token))

    assert response.status_code == 200
    assert response.content == built_elsewhere


async def test_a_failed_cache_write_still_delivers_the_workbook(
    client: httpx.AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    real_save = storage_service.LocalStorageProvider.save

    async def full_disk(self: storage_service.LocalStorageProvider, key: str, data: bytes) -> None:
        if key.endswith(".export.xlsx"):
            raise OSError(28, "No space left on device")
        await real_save(self, key, data)

    monkeypatch.setattr(storage_service.LocalStorageProvider, "save", full_disk)

    workbook = await exported(client, token, job_id)

    assert workbook.sheetnames == EXPORT_SHEETS
    assert (await stored_job(db_session, job_id)).export_storage_key is None


# Phase 5 / US3 (T028), feature 005 (T008): a GCS Signed URL v4 served as JSON -----------------

SIGNED_URL_KEYS = {"download_url", "expires_at", "filename"}


class SigningStorage(storage_service.LocalStorageProvider):
    """Local files that sign download URLs, as the GCS provider does when ENV=production."""

    def __init__(self, base_dir: Path) -> None:
        super().__init__(base_dir)
        self.reads: list[str] = []
        self.signed: list[tuple[str, str, int]] = []

    async def read(self, key: str) -> bytes:
        self.reads.append(key)
        return await super().read(key)

    async def signed_download_url(
        self, key: str, *, download_filename: str, expires_seconds: int = 900
    ) -> tuple[str, datetime] | None:
        if not self.path_for(key).is_file():
            raise FileNotFoundError(key)
        self.signed.append((key, download_filename, expires_seconds))
        url = (
            f"https://storage.googleapis.com/quantis-uploads/{key}"
            f"?X-Goog-Algorithm=GOOG4-RSA-SHA256&X-Goog-Expires={expires_seconds}"
            "&X-Goog-Signature=0f1e2d"
        )
        return url, datetime.now(UTC) + timedelta(seconds=expires_seconds)


@pytest.fixture
def signing_storage(app: FastAPI, upload_dir: Path) -> SigningStorage:
    storage = SigningStorage(upload_dir)
    app.dependency_overrides[get_upload_storage] = lambda: storage
    return storage


def signed_url_body(response: httpx.Response) -> dict[str, Any]:
    """The `AuditExportSignedUrlResponse` of a 200 export, checked for its exact shape."""
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/json"
    # No redirect and no attachment: the browser downloads `download_url` itself.
    for header in ("location", "x-export-expires-at", "content-disposition"):
        assert header not in response.headers
    body: dict[str, Any] = response.json()
    assert set(body) == SIGNED_URL_KEYS
    return body


def parse_expiry(body: dict[str, Any]) -> datetime:
    expires_at: str = body["expires_at"]
    assert expires_at.endswith("Z"), expires_at
    assert "+00:00" not in expires_at
    return datetime.fromisoformat(expires_at)


async def test_an_export_returns_a_signed_url_as_json_when_storage_signs(
    client: httpx.AsyncClient, db_session: AsyncSession, signing_storage: SigningStorage
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    before = datetime.now(UTC)

    response = await client.get(export_path(job_id), headers=bearer(token))

    key = f"{job_id}.export.xlsx"
    body = signed_url_body(response)
    assert body["download_url"] == (
        f"https://storage.googleapis.com/quantis-uploads/{key}"
        "?X-Goog-Algorithm=GOOG4-RSA-SHA256&X-Goog-Expires=60&X-Goog-Signature=0f1e2d"
    )
    assert body["filename"] == "ledger_audit_report.xlsx"
    assert signing_storage.signed == [(key, "ledger_audit_report.xlsx", 60)]
    expires_at = parse_expiry(body)
    assert before + timedelta(seconds=59) <= expires_at
    assert expires_at <= datetime.now(UTC) + timedelta(seconds=61)
    # The workbook was built and cached under its export key before it was signed.
    assert (await stored_job(db_session, job_id)).export_storage_key == key
    assert load_workbook(signing_storage.path_for(key)).sheetnames == EXPORT_SHEETS


async def test_the_signed_url_filename_is_the_sanitized_attachment_name(
    client: httpx.AsyncClient, signing_storage: SigningStorage
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token, filename="Relatório Q3 (final).csv")

    body = signed_url_body(await client.get(export_path(job_id), headers=bearer(token)))

    assert body["filename"] == excel_exporter.sanitize_export_filename("Relatório Q3 (final).csv")
    assert signing_storage.signed[0][1] == body["filename"]


async def test_a_cached_export_is_signed_without_reading_or_rebuilding_it(
    client: httpx.AsyncClient, signing_storage: SigningStorage, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    signed_url_body(await client.get(export_path(job_id), headers=bearer(token)))
    signing_storage.reads.clear()

    def no_build(*args: Any, **kwargs: Any) -> bytes:
        raise AssertionError("the cached workbook must be reused")

    monkeypatch.setattr(excel_exporter, "build_highlighted_audit_workbook", no_build)
    response = await client.get(export_path(job_id), headers=bearer(token))

    assert signed_url_body(response)["filename"] == "ledger_audit_report.xlsx"
    assert signing_storage.reads == []
    assert len(signing_storage.signed) == 2


async def test_an_evicted_cached_export_is_rebuilt_before_it_is_signed(
    client: httpx.AsyncClient, signing_storage: SigningStorage, upload_dir: Path
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    signed_url_body(await client.get(export_path(job_id), headers=bearer(token)))
    (upload_dir / f"{job_id}.export.xlsx").unlink()

    response = await client.get(export_path(job_id), headers=bearer(token))

    signed_url_body(response)
    assert (upload_dir / f"{job_id}.export.xlsx").is_file()


async def test_the_signed_url_lifetime_comes_from_the_settings(
    client: httpx.AsyncClient, signing_storage: SigningStorage, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GCS_SIGNED_URL_EXPIRE_SECONDS", "120")
    get_settings.cache_clear()
    token = await standard_token(client)
    job_id = await upload(client, token)

    response = await client.get(export_path(job_id), headers=bearer(token))

    assert signing_storage.signed[0][2] == 120
    assert parse_expiry(signed_url_body(response)) <= datetime.now(UTC) + timedelta(seconds=121)


async def test_exports_stop_at_the_hourly_budget_of_the_address(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each signed URL can be downloaded any number of times while it lasts, and storage bills the
    # traffic. The budget bounds how many of them an address gets.
    monkeypatch.setenv("AUDIT_EXPORT_RATE_LIMIT_PER_HOUR", "2")
    get_settings.cache_clear()
    transport = httpx.ASGITransport(app=build_app(db_session))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        token = await demo_token(client)
        first, second = await sample_ids(client, token)
        # A request without a valid session is refused before the budget: the page answers an
        # expired access token by renewing it and asking again.
        for _ in range(3):
            assert (await client.get(export_path(first), headers=bearer("x"))).status_code == 401
        assert (await client.get(export_path(first), headers=bearer(token))).status_code == 200
        # A cached workbook counts too: the traffic is the same.
        assert (await client.get(export_path(first), headers=bearer(token))).status_code == 200

        refused = await client.get(export_path(second), headers=bearer(token))
        report = await get_report(client, token, second)

    assert refused.status_code == 429
    assert refused.json() == {
        "detail": "Too many Excel exports. Try again later.",
        "error_code": "AUDIT_EXPORT_RATE_LIMITED",
    }
    assert 0 < int(refused.headers["Retry-After"]) <= 3600
    assert report.status_code == 200  # reports have their own budget


async def test_a_sample_export_is_signed_for_a_demo_user(
    client: httpx.AsyncClient, signing_storage: SigningStorage
) -> None:
    token = await demo_token(client)
    sample_id = (await sample_ids(client, token))[0]

    response = await client.get(export_path(sample_id), headers=bearer(token))

    signed_url_body(response)
    assert signing_storage.signed[0][0] == f"{sample_id}.export.xlsx"


async def test_local_storage_still_streams_the_workbook_itself(
    client: httpx.AsyncClient,
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)

    response = await client.get(export_path(job_id), headers=bearer(token))

    assert response.status_code == 200
    assert response.headers["content-type"] == XLSX_MEDIA_TYPE
    assert response.headers["content-disposition"] == (
        'attachment; filename="ledger_audit_report.xlsx"'
    )
    assert load_workbook(io.BytesIO(response.content)).sheetnames == EXPORT_SHEETS


@pytest.mark.usefixtures("signing_storage")
async def test_signing_storage_keeps_tenant_isolation(client: httpx.AsyncClient) -> None:
    owner = await standard_token(client)
    job_id = await upload(client, owner)

    response = await client.get(export_path(job_id), headers=bearer(await standard_token(client)))

    assert response.status_code == 404
    assert response.json() == NOT_FOUND
    assert "location" not in response.headers


@pytest.mark.parametrize("status", ["PENDING", "PROCESSING", "FAILED"])
async def test_signing_storage_keeps_the_not_completed_guard(
    status: AuditJobStatus,
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    signing_storage: SigningStorage,
) -> None:
    token, job_id = await job_in_status(client, db_session, status)

    response = await client.get(export_path(job_id), headers=bearer(token))

    assert (response.status_code, response.json()) == (409, NOT_COMPLETED)
    assert signing_storage.signed == []


async def test_signing_storage_still_requires_a_bearer_token(
    client: httpx.AsyncClient, signing_storage: SigningStorage
) -> None:
    owner = await standard_token(client)
    job_id = await upload(client, owner)

    response = await client.get(export_path(job_id))

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"
    assert signing_storage.signed == []


# Phase 5 / US3 (T028): uploads dispatch through the TaskDispatcher ------------------------------


class RecordingDispatcher:
    """Stands in for Cloud Tasks: records the job ids it was asked to run, and runs none."""

    def __init__(self) -> None:
        self.job_ids: list[uuid.UUID] = []

    async def dispatch_audit_job(
        self, job_id: uuid.UUID, background_tasks: BackgroundTasks
    ) -> None:
        self.job_ids.append(job_id)


@pytest.fixture
def recording_dispatcher(app: FastAPI) -> RecordingDispatcher:
    dispatcher = RecordingDispatcher()
    app.dependency_overrides[get_audit_task_dispatcher] = lambda: dispatcher
    return dispatcher


async def test_an_upload_is_dispatched_through_the_task_dispatcher(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    recording_dispatcher: RecordingDispatcher,
) -> None:
    token = await standard_token(client)

    job_id = await upload(client, token)

    assert recording_dispatcher.job_ids == [uuid.UUID(job_id)]
    # Nothing ran it in-process: the job waits for the Cloud Tasks delivery.
    assert (await stored_job(db_session, job_id)).status == "PENDING"


async def test_a_rejected_upload_is_not_dispatched(
    client: httpx.AsyncClient, recording_dispatcher: RecordingDispatcher
) -> None:
    token = await standard_token(client)

    response = await client.post(
        AUDITS_PATH,
        headers=bearer(token),
        files={"file": ("ledger.csv", b"MZ\x90\x00binary", "text/csv")},
    )

    assert response.status_code == 422
    assert recording_dispatcher.job_ids == []


# Phase 5 / US3 (T028): POST /api/v1/internal/tasks/audit-jobs/{job_id} ---------------------------

OIDC_AUDIENCE = "https://quantis-api-test-uc.a.run.app"
TASKS_SERVICE_ACCOUNT = "quantis-tasks-invoker@quantis-test.iam.gserviceaccount.com"
VALID_OIDC_TOKEN = "valid.cloud-tasks.oidc-token"
OTHER_ACCOUNT_TOKEN = "valid.other-service-account.oidc-token"


def task_path(job_id: str | uuid.UUID) -> str:
    return f"/api/v1/internal/tasks/audit-jobs/{job_id}"


@pytest.fixture
def cloud_tasks_oidc(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Google's ID token check, without the network: returns the tokens it was shown."""
    monkeypatch.setenv("CLOUD_TASKS_OIDC_AUDIENCE", OIDC_AUDIENCE)
    monkeypatch.setenv("CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL", TASKS_SERVICE_ACCOUNT)
    get_settings.cache_clear()
    seen: list[str] = []

    def verify(token: str, request: object, audience: str | None = None) -> dict[str, Any]:
        seen.append(token)
        emails = {
            VALID_OIDC_TOKEN: TASKS_SERVICE_ACCOUNT,
            OTHER_ACCOUNT_TOKEN: "intruder@another-project.iam.gserviceaccount.com",
        }
        if token not in emails or audience != OIDC_AUDIENCE:
            raise ValueError("Could not verify token signature.")
        return {
            "iss": "https://accounts.google.com",
            "aud": audience,
            "email": emails[token],
            "email_verified": True,
        }

    monkeypatch.setattr(id_token, "verify_oauth2_token", verify)
    return seen


async def pending_dispatched_job(client: httpx.AsyncClient) -> str:
    """A standard user's upload, left PENDING for Cloud Tasks by the recording dispatcher."""
    return await upload(client, await standard_token(client))


@pytest.mark.usefixtures("recording_dispatcher", "cloud_tasks_oidc")
async def test_a_verified_cloud_tasks_delivery_audits_the_pending_job(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    job_id = await pending_dispatched_job(client)

    response = await client.post(task_path(job_id), headers=bearer(VALID_OIDC_TOKEN))

    assert response.status_code == 200
    assert response.json() == {"message": "Audit job task processed."}
    job = await stored_job(db_session, job_id)
    assert (job.status, job.row_count, job.anomaly_count) == ("COMPLETED", 63, 12)


@pytest.mark.usefixtures("recording_dispatcher", "cloud_tasks_oidc")
async def test_a_repeated_delivery_is_idempotent(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    job_id = await pending_dispatched_job(client)
    assert (await client.post(task_path(job_id), headers=bearer(VALID_OIDC_TOKEN))).is_success
    completed_at = (await stored_job(db_session, job_id)).completed_at

    response = await client.post(task_path(job_id), headers=bearer(VALID_OIDC_TOKEN))

    assert response.status_code == 200
    job = await stored_job(db_session, job_id)
    assert (job.status, job.anomaly_count, job.completed_at) == ("COMPLETED", 12, completed_at)


@pytest.mark.usefixtures("recording_dispatcher")
@pytest.mark.parametrize(
    "token",
    [
        pytest.param(None, id="no-token"),
        pytest.param("forged.oidc.token", id="forged"),
        pytest.param(OTHER_ACCOUNT_TOKEN, id="another-service-account"),
        pytest.param("user-access-token", id="quantis-access-token"),
    ],
)
async def test_an_unverified_delivery_is_rejected_and_leaves_the_job_pending(
    token: str | None,
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    cloud_tasks_oidc: list[str],
) -> None:
    owner = await standard_token(client)
    job_id = await upload(client, owner)
    presented = owner if token == "user-access-token" else token
    headers = {} if presented is None else bearer(presented)

    response = await client.post(task_path(job_id), headers=headers)

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_TOKEN_INVALID"
    assert response.headers["www-authenticate"] == "Bearer"
    assert (await stored_job(db_session, job_id)).status == "PENDING"
    assert cloud_tasks_oidc == ([] if presented is None else [presented])


@pytest.mark.usefixtures("recording_dispatcher", "cloud_tasks_oidc")
async def test_an_unconfigured_worker_endpoint_rejects_even_a_google_verified_token(
    client: httpx.AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLOUD_TASKS_SERVICE_ACCOUNT_EMAIL", "")
    get_settings.cache_clear()
    job_id = await pending_dispatched_job(client)

    response = await client.post(task_path(job_id), headers=bearer(VALID_OIDC_TOKEN))

    assert response.status_code == 401
    assert (await stored_job(db_session, job_id)).status == "PENDING"


# Phase 5 review: Cloud Tasks failure semantics, and signing failures after a build ---------------


class FailingDispatcher:
    async def dispatch_audit_job(
        self, job_id: uuid.UUID, background_tasks: BackgroundTasks
    ) -> None:
        raise RuntimeError("503 Cloud Tasks is unavailable")


async def test_an_upload_that_cannot_be_queued_is_failed_and_its_file_removed(
    app: FastAPI, client: httpx.AsyncClient, db_session: AsyncSession, upload_dir: Path
) -> None:
    app.dependency_overrides[get_audit_task_dispatcher] = FailingDispatcher
    token = await standard_token(client)

    response = await client.post(
        AUDITS_PATH,
        headers=bearer(token),
        files={"file": ("ledger.csv", SAMPLE_LEDGER.read_bytes(), "text/csv")},
    )

    # The job is never left PENDING with nothing to run it: the reply says it failed.
    assert response.status_code == 202, response.text
    body = response.json()
    assert (body["status"], body["error_message"]) == (
        "FAILED",
        audit_service.DISPATCH_FAILURE_MESSAGE,
    )
    job = await stored_job(db_session, body["id"])
    assert (job.status, job.error_message) == ("FAILED", audit_service.DISPATCH_FAILURE_MESSAGE)
    assert job.completed_at is not None
    assert not (upload_dir / f"{body['id']}.csv").exists()


@pytest.mark.usefixtures("recording_dispatcher", "cloud_tasks_oidc")
async def test_a_failed_claim_is_reported_so_cloud_tasks_retries_the_delivery(
    app: FastAPI,
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id = await pending_dispatched_job(client)
    real_claim = audit_service._claim

    async def database_unavailable(*args: Any, **kwargs: Any) -> None:
        raise ConnectionError("database unavailable")

    monkeypatch.setattr(audit_service, "_claim", database_unavailable)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as raw_client:
        failed = await raw_client.post(task_path(job_id), headers=bearer(VALID_OIDC_TOKEN))

    assert failed.status_code == 500
    assert (await stored_job(db_session, job_id)).status == "PENDING"

    # Cloud Tasks retries once the database is back, and the job is audited then.
    monkeypatch.setattr(audit_service, "_claim", real_claim)
    retried = await client.post(task_path(job_id), headers=bearer(VALID_OIDC_TOKEN))

    assert retried.status_code == 200
    assert (await stored_job(db_session, job_id)).status == "COMPLETED"


class UnsignableStorage(SigningStorage):
    """Saves fine, but the IAM signBlob call is refused."""

    async def signed_download_url(
        self, key: str, *, download_filename: str, expires_seconds: int = 900
    ) -> tuple[str, datetime] | None:
        raise OSError("Could not sign the download URL: 403 iam.serviceAccounts.signBlob")


async def test_a_fresh_build_whose_url_cannot_be_signed_is_delivered_directly(
    app: FastAPI, client: httpx.AsyncClient, upload_dir: Path
) -> None:
    app.dependency_overrides[get_upload_storage] = lambda: UnsignableStorage(upload_dir)
    token = await standard_token(client)
    job_id = await upload(client, token)

    workbook = await exported(client, token, job_id)

    assert workbook.sheetnames == EXPORT_SHEETS


# AI text in the reader's language ----------------------------------------------------------------

ENGLISH = "The ledger needs a review of its 63 rows."
PORTUGUESE = "O razão precisa de uma revisão das suas 63 linhas."


async def stored_reports(
    db_session: AsyncSession, job_id: str | uuid.UUID
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The English and the Portuguese report saved on the job."""
    row = await db_session.execute(
        select(AuditJob.executive_report, AuditJob.executive_report_pt_br).where(
            AuditJob.id == uuid.UUID(str(job_id))
        )
    )
    english, portuguese = row.one()
    return english, portuguese


@pytest.fixture
def bilingual_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        executive_report_service, "VertexAIAdvisor", scripted_advisor(ENGLISH, PORTUGUESE)
    )


@pytest.mark.usefixtures("bilingual_model")
@pytest.mark.parametrize("order", [("en", "pt-BR"), ("pt-BR", "en")])
async def test_each_language_is_written_once_and_kept_apart(
    order: tuple[str, str], client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)

    written = {code: await generated_report(client, token, job_id, language=code) for code in order}

    assert (written["en"]["language"], written["en"]["executive_summary"]) == ("en", ENGLISH)
    assert (written["pt-BR"]["language"], written["pt-BR"]["executive_summary"]) == (
        "pt-BR",
        PORTUGUESE,
    )
    assert await stored_reports(db_session, job_id) == (written["en"], written["pt-BR"])
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(executive_report_service, "generate_executive_report", no_model_call)
        for code in order:
            assert await generated_report(client, token, job_id, language=code) == written[code]
        # A client that says nothing gets English, as before.
        assert await generated_report(client, token, job_id) == written["en"]


@pytest.mark.usefixtures("bilingual_model")
async def test_force_writes_only_the_language_asked_for(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    english = await generated_report(client, token, job_id)
    portuguese = await generated_report(client, token, job_id, language="pt-BR")

    forced = await generated_report(client, token, job_id, force=True, language="pt-BR")

    assert parse_generated_at(forced) > parse_generated_at(portuguese)
    assert await stored_reports(db_session, job_id) == (english, forced)


async def test_a_fallback_asked_for_in_portuguese_says_it_is_english(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)

    report = await generated_report(client, token, job_id, language="pt-BR")

    assert (report["is_fallback"], report["language"]) == (True, "en")
    assert await stored_reports(db_session, job_id) == (None, report)


async def test_an_english_figure_in_a_portuguese_report_falls_back(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 284,250.00 is the exposure of the sample ledger: right, but not as Portuguese writes it.
    token = await standard_token(client)
    job_id = await upload(client, token)
    for amount, is_fallback in (("284,250.00", True), ("284.250,00", False)):
        text = f"A exposição calculada do razão é de US$ {amount}."
        monkeypatch.setattr(
            executive_report_service, "VertexAIAdvisor", scripted_advisor(ENGLISH, text)
        )

        report = await generated_report(client, token, job_id, force=True, language="pt-BR")

        assert report["is_fallback"] is is_fallback


async def test_a_fallback_never_replaces_a_portuguese_ai_report(
    client: httpx.AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    with monkeypatch.context() as patch:
        patch.setattr(
            executive_report_service, "VertexAIAdvisor", scripted_advisor(ENGLISH, PORTUGUESE)
        )
        by_ai = await generated_report(client, token, job_id, language="pt-BR")

    # The model is off again: the engine writes, and the English column takes its report.
    assert await generated_report(client, token, job_id, force=True, language="pt-BR") == by_ai
    english = await generated_report(client, token, job_id, force=True)

    assert english["is_fallback"] is True
    assert await stored_reports(db_session, job_id) == (english, by_ai)


async def test_force_keeps_the_portuguese_ai_report_of_a_shared_sample(
    limited_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await demo_token(limited_client)
    first, second = await sample_ids(limited_client, token)
    monkeypatch.setattr(
        executive_report_service, "VertexAIAdvisor", scripted_advisor(ENGLISH, PORTUGUESE)
    )
    saved = await generated_report(limited_client, token, first, language="pt-BR")
    assert saved["language"] == "pt-BR"

    with monkeypatch.context() as patch:
        patch.setattr(executive_report_service, "generate_executive_report", no_model_call)
        for _ in range(3):
            forced = await generated_report(
                limited_client, token, first, force=True, language="pt-BR"
            )
            assert forced == saved

    # One of the two generations is still left.
    assert (await get_report(limited_client, token, second)).status_code == 200


async def test_a_portuguese_report_saved_while_another_request_waited_is_reused(
    limited_client: httpx.AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await standard_token(limited_client)
    job_id = await upload(limited_client, token)
    other = await upload(limited_client, token)
    english = await generated_report(limited_client, token, job_id)
    saved = {**english, "language": "pt-BR", "executive_summary": PORTUGUESE}

    @asynccontextmanager
    async def slot_after_another_request() -> AsyncIterator[None]:
        await db_session.execute(
            update(AuditJob)
            .where(AuditJob.id == uuid.UUID(job_id))
            .values(executive_report_pt_br=saved)
            .execution_options(synchronize_session=False)
        )
        await db_session.commit()
        yield

    with monkeypatch.context() as patch:
        patch.setattr(executive_report_service, "report_worker_slot", slot_after_another_request)
        patch.setattr(executive_report_service, "generate_executive_report", no_model_call)
        assert await generated_report(limited_client, token, job_id, language="pt-BR") == saved

    # The generation it did not need was refunded: the second of the two is still left.
    assert (await get_report(limited_client, token, other)).status_code == 200


@pytest.mark.usefixtures("bilingual_model")
async def test_a_portuguese_report_leaves_the_cached_export_alone(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    english = await generated_report(client, token, job_id)
    await exported(client, token, job_id)

    await generated_report(client, token, job_id, language="pt-BR")

    job = await stored_job(db_session, job_id)
    assert job.export_storage_key == f"{job_id}.export.xlsx"
    assert job.executive_report_generated_at == parse_generated_at(english)


@pytest.mark.usefixtures("bilingual_model")
async def test_the_export_quotes_the_engine_when_only_a_portuguese_report_exists(
    client: httpx.AsyncClient,
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    await generated_report(client, token, job_id, language="pt-BR")

    dashboard = (await exported(client, token, job_id))["Executive KPI Dashboard"]

    texts = [str(cell.value) for row in dashboard.iter_rows() for cell in row]
    assert PORTUGUESE not in texts
    assert any("deterministic fallback engine" in text for text in texts)


async def test_a_report_saved_before_the_languages_is_english(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    token = await standard_token(client)
    job_id = await upload(client, token)
    report = await generated_report(client, token, job_id)
    old = {key: value for key, value in report.items() if key != "language"}
    await db_session.execute(
        update(AuditJob).where(AuditJob.id == uuid.UUID(job_id)).values(executive_report=old)
    )
    await db_session.commit()

    assert await generated_report(client, token, job_id) == report
    assert report["language"] == "en"


@pytest.mark.parametrize("language", ["fr", "pt", "PT-BR", ""])
async def test_an_unknown_report_language_is_refused(
    language: str, client: httpx.AsyncClient
) -> None:
    token = await standard_token(client)

    response = await get_report(client, token, uuid.uuid4(), language=language)

    assert response.status_code == 422
    assert response.json()["error_code"] == "VALIDATION_ERROR"
