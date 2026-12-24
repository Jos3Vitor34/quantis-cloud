"""Integration tests for the background audit worker, `audit_service.process_audit_job` (T024).

The worker opens its own sessions; `tests/conftest.py` binds them to the test's connection.
"""

import asyncio
import threading
import uuid
import weakref
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.models import Anomaly, AuditJob, User
from app.services import audit_service, statistical_engine
from app.services.storage_service import LocalStorageProvider, upload_key

VALID_CSV = b"invoice_id,amount\nINV-1,10\nINV-2,\n"
GENERIC_FAILURE = "The audit could not be completed because of an internal error. Try again later."


@pytest.fixture(autouse=True)
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "uploads"
    monkeypatch.setenv("LOCAL_UPLOAD_DIR", str(directory))
    get_settings.cache_clear()
    return directory


async def pending_job(
    db_session: AsyncSession, upload_dir: Path, content: bytes | None = VALID_CSV
) -> AuditJob:
    user = User(email=f"worker-{uuid.uuid4().hex[:8]}@quantis.io", hashed_password="x")
    db_session.add(user)
    await db_session.flush()
    job = AuditJob(
        user_id=user.id,
        filename="ledger.csv",
        file_format="CSV",
        file_size_bytes=len(content or b"x"),
        status="PENDING",
    )
    db_session.add(job)
    await db_session.commit()
    if content is not None:
        await LocalStorageProvider(upload_dir).save(upload_key(job.id, "CSV"), content)
    return job


def stored_files(directory: Path) -> list[Path]:
    return sorted(directory.iterdir()) if directory.exists() else []


async def reload(db_session: AsyncSession, job: AuditJob) -> AuditJob:
    job_id = job.id  # read before expiring: an expired attribute would lazy-load (sync IO)
    db_session.expire_all()
    fresh = await db_session.get(AuditJob, job_id)
    assert fresh is not None
    return fresh


async def anomaly_count(db_session: AsyncSession, job: AuditJob) -> int:
    query = select(func.count()).select_from(Anomaly).where(Anomaly.audit_job_id == job.id)
    return await db_session.scalar(query) or 0


async def test_a_pending_job_is_completed_and_its_upload_kept_for_the_export(
    db_session: AsyncSession, upload_dir: Path
) -> None:
    # Feature 003 (T008): GET /audits/{job_id}/export re-reads the source spreadsheet.
    job = await pending_job(db_session, upload_dir)

    await audit_service.process_audit_job(job.id)

    job = await reload(db_session, job)
    assert job.status == "COMPLETED"
    assert (job.row_count, job.column_count, job.anomaly_count) == (2, 2, 1)
    assert await anomaly_count(db_session, job) == 1
    assert stored_files(upload_dir) == [upload_dir / upload_key(job.id, "CSV")]
    assert (upload_dir / upload_key(job.id, "CSV")).read_bytes() == VALID_CSV


async def test_only_the_completion_says_that_a_job_has_the_row_numbers_of_the_sheet(
    db_session: AsyncSession, upload_dir: Path
) -> None:
    completed = await pending_job(db_session, upload_dir)
    failed = await pending_job(db_session, upload_dir)
    (upload_dir / upload_key(failed.id, "CSV")).unlink()

    await audit_service.process_audit_job(completed.id)
    await audit_service.process_audit_job(failed.id)

    assert (await reload(db_session, completed)).row_index_basis == "PHYSICAL"
    failed = await reload(db_session, failed)
    assert (failed.status, failed.row_index_basis) == ("FAILED", "DATA_ROW")


async def test_a_failed_completion_write_fails_the_job_and_removes_the_upload(
    db_session: AsyncSession, upload_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken_complete(*args: Any, **kwargs: Any) -> None:
        raise ConnectionError("database unavailable")

    monkeypatch.setattr(audit_service, "_complete", broken_complete)
    job = await pending_job(db_session, upload_dir)

    await audit_service.process_audit_job(job.id)

    job = await reload(db_session, job)
    assert job.status == "FAILED"
    assert job.error_message == GENERIC_FAILURE
    assert stored_files(upload_dir) == []


async def test_processing_a_job_twice_does_nothing_the_second_time(
    db_session: AsyncSession, upload_dir: Path
) -> None:
    job = await pending_job(db_session, upload_dir)
    await audit_service.process_audit_job(job.id)
    completed_at = (await reload(db_session, job)).completed_at

    await audit_service.process_audit_job(job.id)

    job = await reload(db_session, job)
    assert job.status == "COMPLETED"
    assert job.completed_at == completed_at
    assert await anomaly_count(db_session, job) == 1


async def test_an_unknown_job_id_is_ignored() -> None:
    await audit_service.process_audit_job(uuid.uuid4())


async def test_a_job_that_is_not_pending_is_left_alone(
    db_session: AsyncSession, upload_dir: Path
) -> None:
    job = await pending_job(db_session, upload_dir)
    job.status = "PROCESSING"  # another worker owns it
    await db_session.commit()

    await audit_service.process_audit_job(job.id)

    assert (await reload(db_session, job)).status == "PROCESSING"
    assert len(stored_files(upload_dir)) == 1


async def test_an_unexpected_error_fails_the_job_without_leaking_details(
    db_session: AsyncSession, upload_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("connection string postgres://secret")

    monkeypatch.setattr(statistical_engine, "audit_spreadsheet", explode)
    job = await pending_job(db_session, upload_dir)

    await audit_service.process_audit_job(job.id)

    job = await reload(db_session, job)
    assert job.status == "FAILED"
    assert job.error_message == GENERIC_FAILURE
    assert job.completed_at is not None
    assert stored_files(upload_dir) == []


async def test_a_missing_upload_fails_the_job(db_session: AsyncSession, upload_dir: Path) -> None:
    job = await pending_job(db_session, upload_dir, content=None)

    await audit_service.process_audit_job(job.id)

    job = await reload(db_session, job)
    assert job.status == "FAILED"
    assert job.error_message == "The uploaded file is no longer available. Upload it again."


async def test_the_engine_runs_off_the_event_loop_thread(
    db_session: AsyncSession, upload_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    threads: list[threading.Thread] = []
    real_audit = statistical_engine.audit_spreadsheet

    def recording_audit(*args: Any, **kwargs: Any) -> statistical_engine.AuditOutcome:
        threads.append(threading.current_thread())
        return real_audit(*args, **kwargs)

    monkeypatch.setattr(statistical_engine, "audit_spreadsheet", recording_audit)
    job = await pending_job(db_session, upload_dir)

    await audit_service.process_audit_job(job.id)

    assert threads
    assert threads[0] is not threading.main_thread()
    assert (await reload(db_session, job)).status == "COMPLETED"


async def test_the_demo_row_limit_applies_to_demo_users(
    db_session: AsyncSession, upload_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MAX_ROWS_DEMO", "1")
    get_settings.cache_clear()
    job = await pending_job(db_session, upload_dir)
    user = await db_session.get(User, job.user_id)
    assert user is not None
    user.is_demo = True
    await db_session.commit()

    await audit_service.process_audit_job(job.id)

    job = await reload(db_session, job)
    assert job.status == "FAILED"
    assert job.error_message == (
        "Spreadsheet exceeds the maximum allowed row limit of 1 rows for demo sessions."
    )


# --- Review fixes: connection use and terminal states -------------------------------------------


async def test_no_database_transaction_is_held_while_the_engine_runs(
    db_session: AsyncSession, upload_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The test-bound factory installed by conftest.
    sessions: async_sessionmaker[AsyncSession] = cast(Any, audit_service).get_sessionmaker()
    opened: list[AsyncSession] = []

    def recording_sessions() -> Any:
        def open_session() -> AsyncSession:
            session = sessions()
            opened.append(session)
            return session

        return open_session

    held_during_engine: list[bool] = []
    real_audit = statistical_engine.audit_spreadsheet

    def recording_audit(*args: Any, **kwargs: Any) -> statistical_engine.AuditOutcome:
        held_during_engine.append(any(s.in_transaction() for s in opened))
        return real_audit(*args, **kwargs)

    monkeypatch.setattr(audit_service, "get_sessionmaker", recording_sessions)
    monkeypatch.setattr(statistical_engine, "audit_spreadsheet", recording_audit)
    job = await pending_job(db_session, upload_dir)

    await audit_service.process_audit_job(job.id)

    assert opened
    assert held_during_engine == [False]
    assert (await reload(db_session, job)).status == "COMPLETED"


async def test_a_cancelled_audit_fails_the_job_and_removes_the_upload(
    db_session: AsyncSession, upload_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = threading.Event()
    release = threading.Event()

    def blocking_audit(*args: Any, **kwargs: Any) -> None:
        started.set()
        release.wait(timeout=10)
        raise RuntimeError("never reached in time")

    monkeypatch.setattr(statistical_engine, "audit_spreadsheet", blocking_audit)
    job = await pending_job(db_session, upload_dir)

    task = asyncio.create_task(audit_service.process_audit_job(job.id))
    assert await asyncio.to_thread(started.wait, 10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    release.set()

    job = await reload(db_session, job)
    assert job.status == "FAILED"
    assert job.error_message == "The audit was interrupted. Upload the spreadsheet again."
    assert stored_files(upload_dir) == []


async def test_a_database_error_while_claiming_does_not_escape_or_remove_the_upload(
    db_session: AsyncSession, upload_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_sessions() -> Any:
        raise ConnectionError("database unavailable")

    job = await pending_job(db_session, upload_dir)
    monkeypatch.setattr(audit_service, "get_sessionmaker", broken_sessions)

    await audit_service.process_audit_job(job.id)

    assert len(stored_files(upload_dir)) == 1


# --- Post-Phase 4 rulings (T029a) ---------------------------------------------------------------


async def test_the_demo_column_limit_applies_to_demo_users(
    db_session: AsyncSession, upload_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MAX_COLUMNS_DEMO", "1")
    get_settings.cache_clear()
    job = await pending_job(db_session, upload_dir)
    user = await db_session.get(User, job.user_id)
    assert user is not None
    user.is_demo = True
    await db_session.commit()

    await audit_service.process_audit_job(job.id)

    job = await reload(db_session, job)
    assert job.status == "FAILED"
    assert job.error_message == (
        "Spreadsheet exceeds the maximum allowed column limit of 1 columns for demo sessions."
    )
    assert stored_files(upload_dir) == []


async def test_the_standard_column_limit_applies_to_standard_users(
    db_session: AsyncSession, upload_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MAX_COLUMNS_STANDARD", "1")
    monkeypatch.setenv("MAX_COLUMNS_DEMO", "1")
    get_settings.cache_clear()
    job = await pending_job(db_session, upload_dir)

    await audit_service.process_audit_job(job.id)

    job = await reload(db_session, job)
    assert job.status == "FAILED"
    assert job.error_message == (
        "Spreadsheet exceeds the maximum allowed column limit of 1 columns for standard accounts."
    )


async def test_by_default_one_spreadsheet_is_audited_at_a_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A fresh slot registry, so the semaphore is built from the default settings.
    monkeypatch.setattr(audit_service, "_worker_slots", weakref.WeakKeyDictionary())
    active = peak = 0

    async def hold_a_slot() -> None:
        nonlocal active, peak
        async with audit_service.worker_slot():
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01)
            active -= 1

    await asyncio.gather(*(hold_a_slot() for _ in range(4)))

    assert get_settings().AUDIT_WORKER_CONCURRENCY == 1
    assert peak == 1
