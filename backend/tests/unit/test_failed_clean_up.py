"""An upload or a batch whose row cannot be committed, and whose file cannot be deleted either."""

import io
import logging
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import User
from app.schemas.batch import TransactionBatchCreateRequest
from app.services.audit_service import create_audit_job
from app.services.batch_anomaly_service import create_batch_evaluation
from app.services.storage_service import LocalStorageProvider

USER = User(id=uuid.uuid4(), email="analyst@quantis.io", hashed_password="x", is_demo=False)
BATCH = TransactionBatchCreateRequest.model_validate(
    {
        "batch_name": "October",
        "sync": False,
        "transactions": [
            {
                "transaction_id": "TX-1",
                "timestamp": "2026-10-01T10:00:00Z",
                "amount": 10.0,
                "counterparty": "Acme",
                "category": "Supplies",
                "description": "Order",
            }
        ],
    }
)


def files_in(directory: Path) -> list[Path]:
    return list(directory.iterdir())


class DatabaseDown:
    """Stands in for AsyncSession: accepts the row, then fails to commit it."""

    def add(self, instance: Any) -> None:
        pass

    async def commit(self) -> None:
        raise RuntimeError("database unavailable")


class UndeletableStorage(LocalStorageProvider):
    async def delete(self, key: str) -> None:
        raise OSError("storage unavailable")


async def create_job(session: AsyncSession, storage: LocalStorageProvider) -> object:
    upload = UploadFile(io.BytesIO(b"id,amount\n1,125.50\n"), filename="ledger.csv")
    return await create_audit_job(
        session, user=USER, upload=upload, storage=storage, settings=get_settings()
    )


async def create_batch(session: AsyncSession, storage: LocalStorageProvider) -> object:
    return await create_batch_evaluation(
        session, user=USER, request=BATCH, storage=storage, settings=get_settings()
    )


Create = Callable[[AsyncSession, LocalStorageProvider], Awaitable[object]]
every_file = pytest.mark.parametrize("create", [create_job, create_batch])


@every_file
async def test_the_database_error_is_the_one_that_comes_out(
    create: Create, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    session = cast(AsyncSession, DatabaseDown())

    with caplog.at_level(logging.WARNING), pytest.raises(RuntimeError, match="database"):
        await create(session, UndeletableStorage(tmp_path))

    # The file left behind is named, with the reason: only the bucket's lifecycle removes it.
    (left_behind,) = files_in(tmp_path)
    (record,) = caplog.records
    assert left_behind.name in record.getMessage()
    assert record.exc_info is not None and isinstance(record.exc_info[1], OSError)


@every_file
async def test_the_file_is_deleted_when_the_storage_works(create: Create, tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="database"):
        await create(cast(AsyncSession, DatabaseDown()), LocalStorageProvider(tmp_path))

    assert files_in(tmp_path) == []
