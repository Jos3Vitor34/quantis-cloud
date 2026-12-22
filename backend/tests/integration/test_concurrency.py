"""Races between workers, the maintenance sweep and requests, on real connections.

The rest of the suite shares one rolled-back connection, so it cannot show two workers after the
same job or requests queueing for the pool. Here the app runs on its own pool (`get_engine()`) and
commits; `committed_db` empties the tables afterwards. The rules come from `specs/domain.md`
section 2.9: a job runs once, and its first terminal state wins.
"""

import asyncio
import threading
import uuid
from collections.abc import AsyncIterator, Callable, Coroutine
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, event, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.pool import AsyncAdaptedQueuePool

from app.api.deps import get_audit_task_dispatcher, get_batch_task_dispatcher
from app.core.config import get_settings
from app.core.database import get_engine, get_sessionmaker
from app.models import (
    Anomaly,
    AuditJob,
    FlaggedTransactionAnomaly,
    TransactionBatchEvaluation,
    User,
)
from app.models.base import utcnow
from app.schemas.batch import TransactionBatchCreateRequest
from app.services import (
    audit_service,
    auth_service,
    batch_anomaly_service,
    maintenance_service,
    statistical_engine,
)
from app.services.storage_service import LocalStorageProvider, batch_key, upload_key

Sessions = async_sessionmaker[AsyncSession]

AUDITS_PATH = "/api/v1/audits"
BATCHES_PATH = "/api/v1/batches"
DEMO_PATH = "/api/v1/auth/demo"
POOL_CAPACITY = 15  # SQLAlchemy's defaults: 5 connections plus 10 overflow


@pytest.fixture
async def live_app(
    committed_db: Sessions, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[FastAPI]:
    """The app and its workers on the pool production uses, created in this test's event loop."""
    from app.main import create_app

    monkeypatch.setenv("LOCAL_UPLOAD_DIR", str(tmp_path / "uploads"))
    # Two audits at a time, as two instances would run them: with one slot they would only queue.
    monkeypatch.setenv("AUDIT_WORKER_CONCURRENCY", "2")
    for budget in ("DEMO", "AUDIT_UPLOAD"):  # every request here comes from one address
        monkeypatch.setenv(f"{budget}_RATE_LIMIT_PER_HOUR", "1000")
    caches: tuple[Any, ...] = (get_settings, get_engine, get_sessionmaker)
    for cache in caches:
        cache.cache_clear()
    try:
        yield create_app()
    finally:
        await get_engine().dispose()
        for cache in caches:
            cache.cache_clear()


@pytest.fixture
async def live_client(live_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=live_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


class HeldCall:
    """Stops a CPU-bound call in its worker thread until `release()`."""

    def __init__(self, real: Callable[..., Any]) -> None:
        self.real = real
        self._started = threading.Event()
        self._released = threading.Event()

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self._started.set()
        assert self._released.wait(10), "the call was never released"
        return self.real(*args, **kwargs)

    async def started(self) -> None:
        assert await asyncio.to_thread(self._started.wait, 10), "the call never started"

    def release(self) -> None:
        self._released.set()


@pytest.fixture
def held_audit(monkeypatch: pytest.MonkeyPatch) -> HeldCall:
    held = HeldCall(statistical_engine.audit_spreadsheet)
    monkeypatch.setattr(statistical_engine, "audit_spreadsheet", held)
    return held


@pytest.fixture
def held_evaluation(monkeypatch: pytest.MonkeyPatch) -> HeldCall:
    held = HeldCall(batch_anomaly_service.evaluate_batch)
    monkeypatch.setattr(batch_anomaly_service, "evaluate_batch", held)
    return held


async def demo_headers(client: httpx.AsyncClient) -> dict[str, str]:
    response = await client.post(DEMO_PATH)
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def ledger(*, missing: int, rows: int = 12) -> bytes:
    """A CSV whose only findings are its `missing` empty amounts."""
    lines = ["invoice_id,amount"]
    lines += [f"INV-{i:03d},{'' if i < missing else 100 + i}" for i in range(rows)]
    return "\n".join(lines).encode()


def storage() -> LocalStorageProvider:
    return LocalStorageProvider(get_settings().LOCAL_UPLOAD_DIR)


def stored_files() -> list[str]:
    directory = get_settings().LOCAL_UPLOAD_DIR
    return sorted(path.name for path in directory.iterdir()) if directory.exists() else []


async def add_demo_user(db: Sessions) -> User:
    user = auth_service.new_demo_user(hashed_password="locked", now=utcnow())
    async with db() as session:
        session.add(user)
        await session.commit()
    return user


async def pending_job(db: Sessions, *, missing: int = 3) -> uuid.UUID:
    user, content = await add_demo_user(db), ledger(missing=missing)
    job = AuditJob(
        id=uuid.uuid4(),
        user_id=user.id,
        filename="ledger.csv",
        file_format="CSV",
        file_size_bytes=len(content),
        status="PENDING",
    )
    await storage().save(upload_key(job.id, "CSV"), content)
    async with db() as session:
        session.add(job)
        await session.commit()
    return job.id


def batch_request() -> dict[str, Any]:
    """Fifteen payments, the last two of them duplicates of each other."""
    transactions = [
        {
            "transaction_id": f"TX-{i:03d}",
            "timestamp": f"2026-10-{min(i, 14):02d}T10:00:00Z",
            "amount": 1000.0 + 10 * min(i, 14),
            "counterparty": f"Vendor {min(i, 14)}",
            "category": "Supplies",
            "description": "Monthly order",
        }
        for i in range(1, 16)
    ]
    return {"batch_name": "October", "sync": False, "transactions": transactions}


async def queued_batch(db: Sessions) -> uuid.UUID:
    user = await add_demo_user(db)
    request = TransactionBatchCreateRequest.model_validate(batch_request())
    async with db() as session:
        batch = await batch_anomaly_service.create_batch_evaluation(
            session, user=user, request=request, storage=storage(), settings=get_settings()
        )
    return batch.id


async def job_row(db: Sessions, job_id: uuid.UUID) -> AuditJob | None:
    async with db() as session:
        return await session.get(AuditJob, job_id)


async def batch_row(db: Sessions, batch_id: uuid.UUID) -> TransactionBatchEvaluation | None:
    async with db() as session:
        return await session.get(TransactionBatchEvaluation, batch_id)


async def stored_findings(
    db: Sessions, model: type[Anomaly] | type[FlaggedTransactionAnomaly]
) -> int:
    async with db() as session:
        return await session.scalar(select(func.count()).select_from(model)) or 0


# --- one job, one run -------------------------------------------------------------------------


@pytest.mark.usefixtures("live_app")
async def test_an_audit_job_delivered_twice_at_once_runs_once(committed_db: Sessions) -> None:
    job_id = await pending_job(committed_db, missing=3)

    await asyncio.gather(*(audit_service.process_audit_job(job_id) for _ in range(2)))

    job = await job_row(committed_db, job_id)
    assert job is not None
    assert (job.status, job.anomaly_count) == ("COMPLETED", 3)
    assert await stored_findings(committed_db, Anomaly) == 3


@pytest.mark.usefixtures("live_app")
async def test_a_queued_batch_delivered_twice_at_once_runs_once(committed_db: Sessions) -> None:
    batch_id = await queued_batch(committed_db)

    await asyncio.gather(
        *(batch_anomaly_service.process_batch_evaluation(batch_id) for _ in range(2))
    )

    batch = await batch_row(committed_db, batch_id)
    assert batch is not None
    assert batch.status == "COMPLETED"
    assert batch.anomaly_count > 0
    assert await stored_findings(committed_db, FlaggedTransactionAnomaly) == batch.anomaly_count


# --- the maintenance sweep and running work -----------------------------------------------------


async def sweep(db: Sessions, **kwargs: Any) -> Any:
    async with db() as session:
        return await maintenance_service.run_maintenance_sweep(
            session, storage(), get_settings(), **kwargs
        )


@pytest.mark.usefixtures("live_app")
async def test_a_sweep_leaves_a_running_audit_alone(
    committed_db: Sessions, held_audit: HeldCall
) -> None:
    job_id = await pending_job(committed_db)
    worker = asyncio.create_task(audit_service.process_audit_job(job_id))
    await held_audit.started()

    swept = await sweep(committed_db)
    held_audit.release()
    await worker

    assert swept.recovered_audit_jobs == 0
    job = await job_row(committed_db, job_id)
    assert job is not None
    assert (job.status, job.error_message) == ("COMPLETED", None)
    assert stored_files() == [upload_key(job_id, "CSV")]


@pytest.mark.usefixtures("live_app")
async def test_a_sweep_leaves_a_running_batch_alone(
    committed_db: Sessions, held_evaluation: HeldCall
) -> None:
    batch_id = await queued_batch(committed_db)
    worker = asyncio.create_task(batch_anomaly_service.process_batch_evaluation(batch_id))
    await held_evaluation.started()

    swept = await sweep(committed_db)
    assert stored_files() == [batch_key(batch_id)]
    held_evaluation.release()
    await worker

    assert swept.recovered_batch_evaluations == 0
    batch = await batch_row(committed_db, batch_id)
    assert batch is not None
    assert (batch.status, batch.error_message) == ("COMPLETED", None)


# --- the first terminal state wins (domain.md 2.9 item 5) ---------------------------------------

OVERDUE = timedelta(minutes=31)  # past both recovery windows (30 min audits, 15 min batches)


def failing(held: HeldCall) -> None:
    """Make the held call end in an error once released, instead of a result."""

    def explode(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("the late worker failed")

    held.real = explode


@pytest.mark.parametrize("worker_ends_in", ["a result", "an error"])
@pytest.mark.usefixtures("live_app")
async def test_a_late_audit_worker_does_not_overrule_the_sweep(
    worker_ends_in: str, committed_db: Sessions, held_audit: HeldCall
) -> None:
    if worker_ends_in == "an error":
        failing(held_audit)
    job_id = await pending_job(committed_db)
    worker = asyncio.create_task(audit_service.process_audit_job(job_id))
    await held_audit.started()
    swept_at = utcnow() + OVERDUE

    swept = await sweep(committed_db, now=swept_at)
    held_audit.release()
    await worker

    assert swept.recovered_audit_jobs == 1
    job = await job_row(committed_db, job_id)
    assert job is not None
    assert (job.status, job.error_message, job.completed_at) == (
        "FAILED",
        maintenance_service.AUDIT_RECOVERY_MESSAGE,
        swept_at,
    )
    assert (job.anomaly_count, await stored_findings(committed_db, Anomaly)) == (0, 0)
    assert stored_files() == []


@pytest.mark.usefixtures("live_app")
async def test_a_demo_user_deleted_during_their_audit_leaves_nothing_behind(
    committed_db: Sessions, held_audit: HeldCall, caplog: pytest.LogCaptureFixture
) -> None:
    job_id = await pending_job(committed_db)
    worker = asyncio.create_task(audit_service.process_audit_job(job_id))
    await held_audit.started()

    async with committed_db() as session:
        await session.execute(delete(User))  # what the sweep does two hours after sign-in
        await session.commit()
    held_audit.release()
    await worker

    assert await job_row(committed_db, job_id) is None
    assert await stored_findings(committed_db, Anomaly) == 0
    assert stored_files() == []
    # An expected race, not a failure: no foreign-key error and no traceback in the log.
    assert [record for record in caplog.records if record.levelname == "ERROR"] == []


def raising_after_commit(
    monkeypatch: pytest.MonkeyPatch, module: Any, error: BaseException
) -> None:
    """The result is committed, but the worker hears an error: a lost reply, or a shutdown."""
    complete = module._complete

    async def complete_then_raise(*args: Any) -> None:
        await complete(*args)
        raise error

    monkeypatch.setattr(module, "_complete", complete_then_raise)


@pytest.mark.parametrize(
    "error", [ConnectionError("reply lost"), asyncio.CancelledError()], ids=["error", "cancelled"]
)
@pytest.mark.usefixtures("live_app")
async def test_a_committed_audit_survives_a_worker_that_fails_right_after(
    error: BaseException, committed_db: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    raising_after_commit(monkeypatch, audit_service, error)
    job_id = await pending_job(committed_db, missing=3)

    outcome = await asyncio.gather(
        asyncio.create_task(audit_service.process_audit_job(job_id)), return_exceptions=True
    )

    assert isinstance(outcome[0], asyncio.CancelledError | None)
    job = await job_row(committed_db, job_id)
    assert job is not None
    assert (job.status, job.anomaly_count, job.error_message) == ("COMPLETED", 3, None)
    assert stored_files() == [upload_key(job_id, "CSV")]  # the export reads it again


@pytest.mark.usefixtures("live_app")
async def test_an_upload_is_kept_when_the_jobs_state_cannot_be_read(
    committed_db: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = await pending_job(committed_db)
    connected = get_sessionmaker()

    class Unreachable:
        """The claim gets a session; every later one finds the database gone."""

        def __init__(self) -> None:
            self.opened = 0

        def __call__(self) -> AsyncSession:
            self.opened += 1
            if self.opened > 1:
                raise ConnectionError("database unreachable")
            return connected()

    monkeypatch.setattr(audit_service, "get_sessionmaker", Unreachable)

    await audit_service.process_audit_job(job_id)

    job = await job_row(committed_db, job_id)
    assert job is not None
    assert job.status == "PROCESSING"  # the sweep will fail it, and delete its file then
    assert stored_files() == [upload_key(job_id, "CSV")]


@pytest.mark.parametrize("worker_ends_in", ["a result", "an error"])
@pytest.mark.usefixtures("live_app")
async def test_a_late_batch_worker_does_not_overrule_the_sweep(
    worker_ends_in: str, committed_db: Sessions, held_evaluation: HeldCall
) -> None:
    if worker_ends_in == "an error":
        failing(held_evaluation)
    batch_id = await queued_batch(committed_db)
    worker = asyncio.create_task(batch_anomaly_service.process_batch_evaluation(batch_id))
    await held_evaluation.started()
    swept_at = utcnow() + OVERDUE

    swept = await sweep(committed_db, now=swept_at)
    held_evaluation.release()
    await worker

    assert swept.recovered_batch_evaluations == 1
    batch = await batch_row(committed_db, batch_id)
    assert batch is not None
    assert (batch.status, batch.error_message, batch.completed_at) == (
        "FAILED",
        maintenance_service.BATCH_RECOVERY_MESSAGE,
        swept_at,
    )
    assert batch.anomaly_count == 0
    assert await stored_findings(committed_db, FlaggedTransactionAnomaly) == 0
    assert stored_files() == []


@pytest.mark.usefixtures("live_app")
async def test_a_demo_user_deleted_during_their_batch_leaves_nothing_behind(
    committed_db: Sessions, held_evaluation: HeldCall, caplog: pytest.LogCaptureFixture
) -> None:
    batch_id = await queued_batch(committed_db)
    worker = asyncio.create_task(batch_anomaly_service.process_batch_evaluation(batch_id))
    await held_evaluation.started()

    async with committed_db() as session:
        await session.execute(delete(User))
        await session.commit()
    held_evaluation.release()
    await worker

    assert await batch_row(committed_db, batch_id) is None
    assert await stored_findings(committed_db, FlaggedTransactionAnomaly) == 0
    assert stored_files() == []
    assert [record for record in caplog.records if record.levelname == "ERROR"] == []


@pytest.mark.usefixtures("live_app")
async def test_a_committed_batch_survives_a_worker_that_fails_right_after(
    committed_db: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    raising_after_commit(monkeypatch, batch_anomaly_service, ConnectionError("reply lost"))
    batch_id = await queued_batch(committed_db)

    await batch_anomaly_service.process_batch_evaluation(batch_id)

    batch = await batch_row(committed_db, batch_id)
    assert batch is not None
    assert (batch.status, batch.error_message) == ("COMPLETED", None)
    assert await stored_findings(committed_db, FlaggedTransactionAnomaly) == batch.anomaly_count


class LostReplyDispatcher:
    """Cloud Tasks created and delivered the task, but the API never heard back.

    The worker has claimed the work (`until_claimed`) or finished it when the error arrives.
    """

    def __init__(self, until_claimed: HeldCall | None) -> None:
        self._until_claimed = until_claimed
        self.worker: asyncio.Task[None] | None = None

    async def dispatch_audit_job(self, job_id: uuid.UUID, background_tasks: Any) -> None:
        await self._deliver(audit_service.process_audit_job(job_id))

    async def dispatch_batch_evaluation(self, batch_id: uuid.UUID, background_tasks: Any) -> None:
        await self._deliver(batch_anomaly_service.process_batch_evaluation(batch_id))

    async def _deliver(self, work: Coroutine[Any, Any, None]) -> None:
        self.worker = asyncio.create_task(work)
        if self._until_claimed is None:
            await self.worker
        else:
            await self._until_claimed.started()
        raise TimeoutError("Cloud Tasks did not answer")


async def test_a_lost_dispatch_reply_keeps_the_audit_its_worker_has_finished(
    live_app: FastAPI, live_client: httpx.AsyncClient, committed_db: Sessions
) -> None:
    live_app.dependency_overrides[get_audit_task_dispatcher] = lambda: LostReplyDispatcher(None)
    headers = await demo_headers(live_client)

    response = await live_client.post(
        AUDITS_PATH, headers=headers, files={"file": ("a.csv", ledger(missing=3), "text/csv")}
    )

    assert response.status_code == 202, response.text
    body = response.json()
    assert (body["status"], body["anomaly_count"], body["error_message"]) == ("COMPLETED", 3, None)
    job = await job_row(committed_db, uuid.UUID(body["id"]))
    assert job is not None
    assert (job.status, job.error_message) == ("COMPLETED", None)
    assert stored_files() == [f"{body['id']}.csv"]


async def test_a_lost_dispatch_reply_leaves_a_claimed_audit_to_its_worker(
    live_app: FastAPI,
    live_client: httpx.AsyncClient,
    committed_db: Sessions,
    held_audit: HeldCall,
) -> None:
    dispatcher = LostReplyDispatcher(held_audit)
    live_app.dependency_overrides[get_audit_task_dispatcher] = lambda: dispatcher
    headers = await demo_headers(live_client)

    response = await live_client.post(
        AUDITS_PATH, headers=headers, files={"file": ("a.csv", ledger(missing=3), "text/csv")}
    )
    held_audit.release()
    assert dispatcher.worker is not None
    await dispatcher.worker

    assert (response.status_code, response.json()["status"]) == (202, "PROCESSING")
    job = await job_row(committed_db, uuid.UUID(response.json()["id"]))
    assert job is not None
    assert (job.status, job.anomaly_count) == ("COMPLETED", 3)
    assert stored_files() == [f"{job.id}.csv"]


async def test_a_lost_dispatch_reply_returns_the_finished_batch_with_its_findings(
    live_app: FastAPI, live_client: httpx.AsyncClient, committed_db: Sessions
) -> None:
    live_app.dependency_overrides[get_batch_task_dispatcher] = lambda: LostReplyDispatcher(None)
    headers = await demo_headers(live_client)

    response = await live_client.post(BATCHES_PATH, headers=headers, json=batch_request())

    assert response.status_code == 202, response.text
    body = response.json()
    assert (body["status"], body["error_message"]) == ("COMPLETED", None)
    assert body["anomaly_count"] == len(body["anomalies"]) > 0
    batch = await batch_row(committed_db, uuid.UUID(body["id"]))
    assert batch is not None
    assert batch.status == "COMPLETED"


async def test_a_lost_dispatch_reply_leaves_a_claimed_batch_and_its_payload_to_its_worker(
    live_app: FastAPI,
    live_client: httpx.AsyncClient,
    committed_db: Sessions,
    held_evaluation: HeldCall,
) -> None:
    dispatcher = LostReplyDispatcher(held_evaluation)
    live_app.dependency_overrides[get_batch_task_dispatcher] = lambda: dispatcher
    headers = await demo_headers(live_client)

    response = await live_client.post(BATCHES_PATH, headers=headers, json=batch_request())
    body = response.json()
    files_meanwhile = stored_files()
    held_evaluation.release()
    assert dispatcher.worker is not None
    await dispatcher.worker

    assert (response.status_code, body["status"], body["anomalies"]) == (202, "RUNNING", [])
    assert files_meanwhile == [f"{body['id']}.batch.json"]
    batch = await batch_row(committed_db, uuid.UUID(body["id"]))
    assert batch is not None
    assert (batch.status, batch.error_message) == ("COMPLETED", None)


# --- several users at once ----------------------------------------------------------------------


async def test_ten_users_uploading_at_once_see_only_their_own_findings(
    live_client: httpx.AsyncClient,
) -> None:
    users = [await demo_headers(live_client) for _ in range(10)]

    async def upload(number: int, headers: dict[str, str]) -> str:
        file = ("ledger.csv", ledger(missing=number), "text/csv")
        response = await live_client.post(AUDITS_PATH, headers=headers, files={"file": file})
        assert response.status_code == 202, response.text
        return str(response.json()["id"])

    # The in-process transport returns once the background audit has finished.
    job_ids = await asyncio.gather(*(upload(n, h) for n, h in enumerate(users, start=1)))

    for number, (headers, job_id) in enumerate(zip(users, job_ids, strict=True), start=1):
        report = await live_client.get(f"{AUDITS_PATH}/{job_id}/report", headers=headers)
        assert report.status_code == 200, report.text
        assert report.json()["job"]["status"] == "COMPLETED"
        assert report.json()["total_anomalies"] == number
        listed = (await live_client.get(AUDITS_PATH, headers=headers)).json()["items"]
        assert [job["id"] for job in listed if not job["is_sample"]] == [job_id]
        neighbour = job_ids[number % len(job_ids)]
        other = await live_client.get(f"{AUDITS_PATH}/{neighbour}", headers=headers)
        assert (other.status_code, other.json()["error_code"]) == (404, "AUDIT_JOB_NOT_FOUND")


async def test_forty_requests_at_once_share_the_apps_fifteen_connections(
    live_client: httpx.AsyncClient,
) -> None:
    headers = await demo_headers(live_client)
    pool = get_engine().pool
    assert isinstance(pool, AsyncAdaptedQueuePool)
    in_use: list[int] = []
    event.listen(pool, "checkout", lambda *_: in_use.append(pool.checkedout()))

    # The first request of a demo session also stores the shared samples, so these race for that.
    paths = [AUDITS_PATH, BATCHES_PATH] * 20
    responses = await asyncio.gather(*(live_client.get(p, headers=headers) for p in paths))

    assert [response.status_code for response in responses] == [200] * 40
    assert {len(response.json()["items"]) for response in responses} == {2}
    assert max(in_use) == POOL_CAPACITY  # the pool was full, and the rest waited for it
    assert pool.checkedout() == 0
