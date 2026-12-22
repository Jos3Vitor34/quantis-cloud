"""The daily Vertex AI ceiling through the API (specs/domain.md sections 2.5, 2.7 and 2.10).

The advisors and the count are the real ones; only the client that would reach Google is a
stand-in. Past the ceiling every request still completes, with the deterministic result.
"""

import json
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest
from google.genai import errors, types
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import AuditJob, VertexDailyUsage
from app.services import (
    batch_anomaly_service,
    executive_report_service,
    vertex_usage_service,
)

AUDITS_PATH = "/api/v1/audits"
BATCHES_PATH = "/api/v1/batches"
FALLBACK_MODEL = "deterministic-fallback-v1"
AI_SUMMARY = "The ledger shows a material duplicate payment risk."
LEDGER = b"invoice_id,vendor,amount\nINV-1,Acme,120.00\nINV-1,Acme,120.00\nINV-2,Globex,\n"
CLEAN_AMOUNTS = (1000.0, 1050.0, 1100.0, 1150.0, 1200.0)
OVERLOADED = errors.ServerError(503, {"error": {"message": "overloaded"}})
REPORT = json.dumps(
    {
        "executive_summary": AI_SUMMARY,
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


class FakeVertex:
    """Answers each call with the next outcome, and with the last one from then on."""

    def __init__(self, *outcomes: Any) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0
        self.models = self

    def generate_content(self, **_kwargs: Any) -> types.GenerateContentResponse:
        self.calls += 1
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return types.GenerateContentResponse.model_validate(
            {"candidates": [{"content": {"role": "model", "parts": [{"text": outcome}]}}]}
        )


UseVertex = Callable[..., FakeVertex]


@pytest.fixture
def use_vertex(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> UseVertex:
    """Turn Vertex AI on, with a daily limit and scripted answers."""
    monkeypatch.setenv("LOCAL_UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("GCP_PROJECT_ID", "quantis-test")
    real_report, real_batch = (
        executive_report_service.VertexAIAdvisor,
        batch_anomaly_service.VertexAIBatchAdvisor,
    )

    def start(*outcomes: Any, limit: int, enabled: bool = True) -> FakeVertex:
        vertex = FakeVertex(*outcomes)
        monkeypatch.setenv("VERTEX_AI_ENABLED", str(enabled).lower())
        monkeypatch.setenv("VERTEX_DAILY_ATTEMPT_LIMIT", str(limit))
        get_settings.cache_clear()
        scripted = {"client_factory": lambda _: vertex, "sleep": lambda _: None}
        monkeypatch.setattr(
            executive_report_service, "VertexAIAdvisor", partial(real_report, **scripted)
        )
        monkeypatch.setattr(
            batch_anomaly_service, "VertexAIBatchAdvisor", partial(real_batch, **scripted)
        )
        return vertex

    return start


async def sign_in(client: httpx.AsyncClient) -> dict[str, str]:
    response = await client.post("/api/v1/auth/demo")
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def audited(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    files = {"file": ("ledger.csv", LEDGER, "text/csv")}
    response = await client.post(AUDITS_PATH, headers=headers, files=files)
    assert response.status_code == 202, response.text
    job_id: str = response.json()["id"]
    return job_id


async def report_of(
    client: httpx.AsyncClient, headers: dict[str, str], job_id: str, *, force: bool = False
) -> dict[str, Any]:
    response = await client.get(
        f"{AUDITS_PATH}/{job_id}/executive-report",
        headers=headers,
        params={"force": str(force).lower()},
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def batch(*, sync: bool, duplicated: bool = True) -> dict[str, Any]:
    transactions = [
        {
            "transaction_id": f"TX-{i:03d}",
            "timestamp": f"2026-10-{i:02d}T10:00:00Z",
            "amount": CLEAN_AMOUNTS[i % 5],
            "counterparty": f"Vendor {i}",
            "category": "Supplies",
            "description": "Monthly order",
        }
        for i in range(1, 13)
    ]
    if duplicated:
        transactions.append({**transactions[-1], "transaction_id": "TX-013"})
    return {
        "batch_name": "October disbursements",
        "currency": "USD",
        "sync": sync,
        "transactions": transactions,
    }


async def attempts(db_session: AsyncSession) -> int:
    return int(await db_session.scalar(select(func.sum(VertexDailyUsage.attempts))) or 0)


async def stored(db_session: AsyncSession, job_id: str) -> AuditJob:
    job = await db_session.scalar(
        select(AuditJob)
        .where(AuditJob.id == uuid.UUID(job_id))
        .execution_options(populate_existing=True)
    )
    assert job is not None
    return job


# --- The ceiling ----------------------------------------------------------------------------------


async def test_reports_past_the_ceiling_come_from_the_deterministic_engine(
    client: httpx.AsyncClient, db_session: AsyncSession, use_vertex: UseVertex
) -> None:
    vertex = use_vertex(REPORT, limit=1)
    headers = await sign_in(client)

    first = await report_of(client, headers, await audited(client, headers))
    second = await report_of(client, headers, await audited(client, headers))

    assert (first["is_fallback"], first["executive_summary"]) == (False, AI_SUMMARY)
    assert (second["is_fallback"], second["model_name"]) == (True, FALLBACK_MODEL)
    assert (vertex.calls, await attempts(db_session)) == (1, 1)


async def test_reports_and_batches_share_one_count_that_includes_retries(
    client: httpx.AsyncClient, db_session: AsyncSession, use_vertex: UseVertex
) -> None:
    vertex = use_vertex(OVERLOADED, limit=5)
    headers = await sign_in(client)

    await report_of(client, headers, await audited(client, headers))  # three attempts
    assert await attempts(db_session) == 3
    response = await client.post(BATCHES_PATH, headers=headers, json=batch(sync=True))

    assert response.status_code == 201, response.text
    assert response.json()["evaluation_mode"] == "DETERMINISTIC_FALLBACK"
    assert (vertex.calls, await attempts(db_session)) == (5, 5)


@pytest.mark.parametrize("sync", [True, False])
async def test_a_batch_at_the_ceiling_completes_without_the_model(
    sync: bool, client: httpx.AsyncClient, use_vertex: UseVertex
) -> None:
    vertex = use_vertex(REPORT, limit=0)
    headers = await sign_in(client)

    created = await client.post(BATCHES_PATH, headers=headers, json=batch(sync=sync))
    assert created.status_code == (201 if sync else 202), created.text
    body = (await client.get(f"{BATCHES_PATH}/{created.json()['id']}", headers=headers)).json()

    assert (body["status"], body["is_fallback"]) == ("COMPLETED", True)
    assert body["anomaly_count"] > 0
    assert vertex.calls == 0


@pytest.mark.parametrize("sync", [True, False])
async def test_a_batch_attempt_is_counted(
    sync: bool, client: httpx.AsyncClient, db_session: AsyncSession, use_vertex: UseVertex
) -> None:
    vertex = use_vertex("not json", limit=30)
    headers = await sign_in(client)

    await client.post(BATCHES_PATH, headers=headers, json=batch(sync=sync))

    assert (vertex.calls, await attempts(db_session)) == (1, 1)


async def test_a_clean_batch_and_a_cached_report_spend_nothing(
    client: httpx.AsyncClient, db_session: AsyncSession, use_vertex: UseVertex
) -> None:
    use_vertex(REPORT, limit=30)
    headers = await sign_in(client)
    job_id = await audited(client, headers)
    await report_of(client, headers, job_id)
    assert await attempts(db_session) == 1

    await report_of(client, headers, job_id)
    clean = await client.post(
        BATCHES_PATH, headers=headers, json=batch(sync=True, duplicated=False)
    )

    assert clean.json()["anomaly_count"] == 0
    assert await attempts(db_session) == 1


async def test_a_disabled_model_never_touches_the_count(
    client: httpx.AsyncClient, use_vertex: UseVertex, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_database() -> Any:
        raise AssertionError("the count must not be asked")

    use_vertex(REPORT, limit=30, enabled=False)
    monkeypatch.setattr(vertex_usage_service, "get_sessionmaker", no_database)
    headers = await sign_in(client)

    assert (await report_of(client, headers, await audited(client, headers)))["is_fallback"]


async def test_a_count_that_cannot_be_read_stops_the_model_and_not_the_request(
    client: httpx.AsyncClient, use_vertex: UseVertex, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> Any:
        raise ConnectionRefusedError("database is down")

    vertex = use_vertex(REPORT, limit=30)
    monkeypatch.setattr(vertex_usage_service, "get_sessionmaker", broken)
    headers = await sign_in(client)

    report = await report_of(client, headers, await audited(client, headers))

    assert report["is_fallback"] is True
    assert vertex.calls == 0


# --- A saved AI report outlives a fallback --------------------------------------------------------


@pytest.mark.parametrize(
    ("limit", "second_outcome"),
    [(1, REPORT), (30, OVERLOADED), (30, "not json")],
    ids=["ceiling", "outage", "invalid response"],
)
async def test_a_forced_regeneration_that_falls_back_keeps_the_saved_ai_report(
    limit: int,
    second_outcome: Any,
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    use_vertex: UseVertex,
) -> None:
    use_vertex(REPORT, second_outcome, limit=limit)
    headers = await sign_in(client)
    job_id = await audited(client, headers)
    saved = await report_of(client, headers, job_id)
    job = await stored(db_session, job_id)
    generated_at, job.export_storage_key = job.executive_report_generated_at, "kept.export.xlsx"
    await db_session.commit()

    forced = await report_of(client, headers, job_id, force=True)

    assert saved["is_fallback"] is False
    assert forced == saved
    job = await stored(db_session, job_id)
    assert job.executive_report == saved
    # The workbook quotes the report, so an unchanged report keeps its export.
    assert (job.executive_report_generated_at, job.export_storage_key) == (
        generated_at,
        "kept.export.xlsx",
    )


async def test_an_ai_report_saved_during_a_fallback_generation_wins(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    use_vertex: UseVertex,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    use_vertex(REPORT, OVERLOADED, limit=30)
    headers = await sign_in(client)
    ai_report = await report_of(client, headers, await audited(client, headers))
    job_id = await audited(client, headers)
    rival = {**ai_report, "job_id": job_id, "executive_summary": "Saved by another instance."}
    real_slot = executive_report_service.report_worker_slot

    @asynccontextmanager
    async def slot_then_another_request() -> AsyncIterator[None]:
        async with real_slot():
            yield
        await db_session.execute(
            update(AuditJob).where(AuditJob.id == uuid.UUID(job_id)).values(executive_report=rival)
        )
        await db_session.commit()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(executive_report_service, "report_worker_slot", slot_then_another_request)
        served = await report_of(client, headers, job_id)

    assert served == rival
    assert (await stored(db_session, job_id)).executive_report == rival


async def test_a_new_ai_report_replaces_a_saved_one_and_a_saved_fallback(
    client: httpx.AsyncClient, db_session: AsyncSession, use_vertex: UseVertex
) -> None:
    # The ceiling is not reached: nothing about a normal regeneration changes.
    use_vertex("not json", REPORT, limit=30)
    headers = await sign_in(client)
    job_id = await audited(client, headers)

    reports = [await report_of(client, headers, job_id, force=True) for _ in range(3)]

    assert [report["is_fallback"] for report in reports] == [True, False, False]
    assert reports[2]["generated_at"] > reports[1]["generated_at"]
    assert (await stored(db_session, job_id)).executive_report == reports[2]


async def test_a_saved_ai_report_that_no_longer_validates_gives_way_to_a_fallback(
    client: httpx.AsyncClient, db_session: AsyncSession, use_vertex: UseVertex
) -> None:
    # Kept, it would never be served and every visit would generate again.
    use_vertex(REPORT, limit=0)
    headers = await sign_in(client)
    job_id = await audited(client, headers)
    job = await stored(db_session, job_id)
    job.executive_report = {"is_fallback": False, "executive_summary": "an older shape"}
    await db_session.commit()

    report = await report_of(client, headers, job_id)

    assert report["is_fallback"] is True
    assert (await stored(db_session, job_id)).executive_report == report
