"""What a visitor gets while the file storage is down: 503 `STORAGE_UNAVAILABLE`, or their file.

The storage here is the local one, failing with `OSError` on the operations a test names, as every
provider does (`test_gcs_failures.py` checks that with the real client of GCS).
"""

import io
import logging
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_upload_storage
from app.core.config import get_settings
from app.models import AuditJob, TransactionBatchEvaluation
from app.services.storage_service import LocalStorageProvider

AUDITS_PATH = "/api/v1/audits"
BATCHES_PATH = "/api/v1/batches"
ORIGIN = "http://localhost:5173"
UNAVAILABLE = {
    "detail": "File storage is temporarily unavailable. Please try again in a moment.",
    "error_code": "STORAGE_UNAVAILABLE",
}
LEDGER = b"invoice_id,vendor,amount\nINV-1,Acme,120.00\nINV-2,Globex,135.50\nINV-3,Hooli,126.40\n"
DATA_SHEET = "Highlighted Audited Data"
SIGNED_URL = "https://storage.googleapis.com/signed"


class FlakyStorage(LocalStorageProvider):
    """Signs URLs, as GCS does. `down` holds the operations that fail, `reads` the keys read."""

    def __init__(self, base_dir: Path) -> None:
        super().__init__(base_dir)
        self.down: set[str] = set()
        self.reads: list[str] = []

    def _answer(self, operation: str, key: str) -> None:
        if operation in self.down:
            raise OSError(f"Could not {operation} {key} in GCS: 503 quantis-uploads-bucket")

    async def save(self, key: str, data: bytes) -> None:
        self._answer("save", key)
        await super().save(key, data)

    async def read(self, key: str) -> bytes:
        self.reads.append(key)
        self._answer("read", key)
        return await super().read(key)

    async def signed_download_url(
        self, key: str, *, download_filename: str, expires_seconds: int = 60
    ) -> tuple[str, datetime] | None:
        self._answer("sign", key)
        if not self.path_for(key).is_file():
            raise FileNotFoundError(key)
        return SIGNED_URL, datetime.now(UTC) + timedelta(seconds=expires_seconds)


@pytest.fixture
def storage(app: FastAPI, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FlakyStorage:
    # The background worker opens its own provider, on the same directory.
    monkeypatch.setenv("LOCAL_UPLOAD_DIR", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    flaky = FlakyStorage(tmp_path / "uploads")
    app.dependency_overrides[get_upload_storage] = lambda: flaky
    return flaky


async def signed_in(client: httpx.AsyncClient, *, demo: bool = False) -> dict[str, str]:
    """The headers of a new account's browser: its token and the page's origin."""
    if demo:
        response = await client.post("/api/v1/auth/demo")
    else:
        credentials = {"email": f"cfo-{uuid.uuid4().hex[:8]}@quantis.io", "password": "Audit2026!"}
        created = await client.post("/api/v1/auth/register", json=credentials)
        assert created.status_code == 201
        response = await client.post("/api/v1/auth/login", json=credentials)
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}", "Origin": ORIGIN}


async def upload(client: httpx.AsyncClient, headers: dict[str, str]) -> httpx.Response:
    files = {"file": ("ledger.csv", LEDGER, "text/csv")}
    return await client.post(AUDITS_PATH, headers=headers, files=files)


async def audited(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    response = await upload(client, headers)
    assert response.status_code == 202, response.text
    return str(response.json()["id"])


def batch_request(*, sync: bool) -> dict[str, Any]:
    return {
        "batch_name": "October",
        "sync": sync,
        "transactions": [
            {
                "transaction_id": f"TX-{day}",
                "timestamp": f"2026-10-{day:02d}T10:00:00Z",
                "amount": 1000.0 + day,
                "counterparty": f"Vendor {day}",
                "category": "Supplies",
                "description": "Monthly order",
            }
            for day in range(1, 6)
        ],
    }


async def export(client: httpx.AsyncClient, headers: dict[str, str], job_id: str) -> httpx.Response:
    return await client.get(f"{AUDITS_PATH}/{job_id}/export", headers=headers)


def workbook_in(response: httpx.Response) -> Workbook:
    assert response.status_code == 200, response.text
    return load_workbook(io.BytesIO(response.content))


async def cached_key(db_session: AsyncSession, job_id: str) -> str | None:
    return await db_session.scalar(
        select(AuditJob.export_storage_key).where(AuditJob.id == uuid.UUID(job_id))
    )


def assert_unavailable(response: httpx.Response, caplog: pytest.LogCaptureFixture) -> None:
    assert (response.status_code, response.json()) == (503, UNAVAILABLE)
    # Without this header the page cannot read the answer, and blames the visitor's network.
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "retry-after" not in response.headers
    (record,) = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert record.exc_info and isinstance(record.exc_info[1], OSError)


async def test_an_upload_that_cannot_be_stored_creates_no_job(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    storage: FlakyStorage,
    caplog: pytest.LogCaptureFixture,
) -> None:
    headers = await signed_in(client)
    storage.down = {"save"}

    assert_unavailable(await upload(client, headers), caplog)

    own_jobs = select(func.count()).select_from(AuditJob).where(AuditJob.is_sample.is_(False))
    assert await db_session.scalar(own_jobs) == 0


async def test_a_queued_batch_that_cannot_be_stored_is_not_created(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    storage: FlakyStorage,
    caplog: pytest.LogCaptureFixture,
) -> None:
    headers = await signed_in(client)
    storage.down = {"save"}

    response = await client.post(BATCHES_PATH, json=batch_request(sync=False), headers=headers)

    assert_unavailable(response, caplog)
    own_batches = (
        select(func.count())
        .select_from(TransactionBatchEvaluation)
        .where(TransactionBatchEvaluation.is_sample.is_(False))
    )
    assert await db_session.scalar(own_batches) == 0


async def test_a_synchronous_batch_does_not_need_the_storage(
    client: httpx.AsyncClient, storage: FlakyStorage
) -> None:
    headers = await signed_in(client)
    storage.down = {"save", "read", "sign"}

    response = await client.post(BATCHES_PATH, json=batch_request(sync=True), headers=headers)

    assert (response.status_code, response.json()["status"]) == (201, "COMPLETED")


async def test_a_cached_workbook_that_cannot_be_signed_is_delivered_by_the_api(
    client: httpx.AsyncClient, storage: FlakyStorage
) -> None:
    headers = await signed_in(client)
    job_id = await audited(client, headers)
    assert (await export(client, headers, job_id)).json()["download_url"] == SIGNED_URL
    cached = storage.path_for(f"{job_id}.export.xlsx").read_bytes()
    storage.down = {"sign"}

    response = await export(client, headers, job_id)

    assert response.status_code == 200
    assert response.content == cached


async def test_a_cached_workbook_that_cannot_be_read_either_is_unavailable(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    storage: FlakyStorage,
    caplog: pytest.LogCaptureFixture,
) -> None:
    headers = await signed_in(client)
    job_id = await audited(client, headers)
    await export(client, headers, job_id)
    storage.reads.clear()
    storage.down = {"sign", "read"}

    assert_unavailable(await export(client, headers, job_id), caplog)

    # It is not gone, so it is not built again: that would only wait for the same storage twice.
    assert storage.reads == [f"{job_id}.export.xlsx"]
    assert await cached_key(db_session, job_id) == f"{job_id}.export.xlsx"
    storage.down = set()
    assert (await export(client, headers, job_id)).json()["download_url"] == SIGNED_URL


async def test_an_unreadable_source_never_spoils_the_export(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    storage: FlakyStorage,
    caplog: pytest.LogCaptureFixture,
) -> None:
    headers = await signed_in(client)
    job_id = await audited(client, headers)
    storage.down = {"read"}

    assert_unavailable(await export(client, headers, job_id), caplog)

    # A workbook without its data sheet, cached here, would be every later export of this job.
    assert await cached_key(db_session, job_id) is None
    assert not storage.path_for(f"{job_id}.export.xlsx").exists()
    storage.down = {"sign"}
    assert workbook_in(await export(client, headers, job_id))[DATA_SHEET].max_row == 4


async def test_a_sample_is_exported_while_the_storage_is_down(
    client: httpx.AsyncClient, storage: FlakyStorage
) -> None:
    headers = await signed_in(client, demo=True)
    jobs = (await client.get(AUDITS_PATH, headers=headers)).json()["items"]
    sample = next(job for job in jobs if job["filename"].endswith(".csv"))
    storage.down = {"save", "read", "sign"}

    workbook = workbook_in(await export(client, headers, sample["id"]))

    assert workbook[DATA_SHEET].max_row == sample["row_count"] + 1
    assert storage.reads == []
