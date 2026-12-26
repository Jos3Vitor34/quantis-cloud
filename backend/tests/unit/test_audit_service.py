"""Unit tests for `audit_service.create_audit_job` paths that need no database."""

import asyncio
import io
import threading
import time
import uuid
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AppError, ErrorCode
from app.models import User
from app.services.audit_service import create_audit_job, worker_slot
from app.services.storage_service import LocalStorageProvider

VALID_CSV = b"invoice_id,amount\nINV-001,125.50\n"


class FailingCommitSession:
    """Stands in for AsyncSession: accepts the job, then fails to commit it."""

    def __init__(self) -> None:
        self.added: list[Any] = []

    def add(self, instance: Any) -> None:
        self.added.append(instance)

    async def commit(self) -> None:
        raise RuntimeError("database unavailable")


def stored_files(directory: Path) -> list[Path]:
    return list(directory.iterdir())


def standard_user() -> User:
    return User(id=uuid.uuid4(), email="analyst@quantis.io", hashed_password="x", is_demo=False)


async def test_the_stored_upload_is_removed_when_the_job_cannot_be_committed(
    tmp_path: Path,
) -> None:
    storage = LocalStorageProvider(tmp_path)
    session = FailingCommitSession()

    with pytest.raises(RuntimeError, match="database unavailable"):
        await create_audit_job(
            cast(AsyncSession, session),
            user=standard_user(),
            upload=UploadFile(io.BytesIO(VALID_CSV), filename="ledger.csv"),
            storage=storage,
            settings=get_settings(),
        )

    assert len(session.added) == 1
    assert stored_files(tmp_path) == []


class FailingStorage:
    async def save(self, key: str, data: bytes) -> None:
        raise OSError("disk full")

    async def read(self, key: str) -> bytes:
        raise AssertionError("not expected")

    async def delete(self, key: str) -> None:
        raise AssertionError("not expected")

    async def signed_download_url(
        self, key: str, *, download_filename: str, expires_seconds: int = 900
    ) -> None:
        raise AssertionError("not expected")


async def test_no_job_is_added_when_the_upload_cannot_be_stored() -> None:
    session = FailingCommitSession()

    with pytest.raises(AppError) as excinfo:
        await create_audit_job(
            cast(AsyncSession, session),
            user=standard_user(),
            upload=UploadFile(io.BytesIO(VALID_CSV), filename="ledger.csv"),
            storage=FailingStorage(),
            settings=get_settings(),
        )

    assert excinfo.value.error_code is ErrorCode.STORAGE_UNAVAILABLE
    assert session.added == []


# --- Background worker slots (US2, T028) -------------------------------------------------------


async def test_at_most_audit_worker_concurrency_audits_run_at_a_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_WORKER_CONCURRENCY", "2")
    get_settings.cache_clear()
    lock = threading.Lock()
    running = peak = 0
    threads: set[threading.Thread] = set()

    def work(n: int) -> int:
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
            threads.add(threading.current_thread())
        time.sleep(0.05)
        with lock:
            running -= 1
        return n * 2

    async def audit(n: int) -> int:
        async with worker_slot():
            return await asyncio.to_thread(work, n)

    results = await asyncio.gather(*(audit(n) for n in range(6)))

    assert results == [0, 2, 4, 6, 8, 10]
    assert peak == 2
    assert threading.main_thread() not in threads
