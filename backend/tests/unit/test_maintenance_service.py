"""T004: the local storage age sweep of the maintenance service (DB-free)."""

import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.services import maintenance_service
from app.services.storage_service import (
    GCSStorageProvider,
    LocalStorageProvider,
    batch_key,
    export_key,
    upload_key,
)

NOW = datetime.now(UTC)
RETENTION = timedelta(hours=24)


def make_file(directory: Path, name: str, *, age: timedelta) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_bytes(b"payload")
    stamp = (NOW - age).timestamp()
    os.utime(path, (stamp, stamp))
    return path


async def sweep(storage: object, *, retention: timedelta = RETENTION) -> int:
    return await maintenance_service.sweep_local_storage(
        storage,  # type: ignore[arg-type]
        now=NOW,
        retention=retention,
    )


@pytest.fixture
def storage(tmp_path: Path) -> LocalStorageProvider:
    return LocalStorageProvider(tmp_path / "uploads")


async def test_staging_part_files_older_than_one_hour_are_deleted(
    storage: LocalStorageProvider,
) -> None:
    stale = make_file(storage.base_dir, ".tmpa1b2c3.part", age=timedelta(minutes=61))

    assert await sweep(storage) == 1
    assert not stale.exists()


async def test_staging_part_files_younger_than_one_hour_are_kept(
    storage: LocalStorageProvider,
) -> None:
    # An upload being written right now must never lose its staging file.
    fresh = make_file(storage.base_dir, ".tmpa1b2c3.part", age=timedelta(minutes=59))

    assert await sweep(storage) == 0
    assert fresh.exists()


@pytest.mark.parametrize(
    "key",
    [
        upload_key(uuid.uuid4(), "CSV"),
        upload_key(uuid.uuid4(), "XLSX"),
        export_key(uuid.uuid4()),
        batch_key(uuid.uuid4()),
    ],
)
async def test_artifacts_older_than_the_retention_window_are_deleted(
    storage: LocalStorageProvider, key: str
) -> None:
    stale = make_file(storage.base_dir, key, age=RETENTION + timedelta(minutes=1))

    assert await sweep(storage) == 1
    assert not stale.exists()


async def test_artifacts_inside_the_retention_window_are_kept(
    storage: LocalStorageProvider,
) -> None:
    # Older than the 1-hour staging limit, but well within the artifact retention window.
    fresh = make_file(
        storage.base_dir, upload_key(uuid.uuid4(), "CSV"), age=RETENTION - timedelta(minutes=1)
    )

    assert await sweep(storage) == 0
    assert fresh.exists()


async def test_the_retention_window_comes_from_the_caller(storage: LocalStorageProvider) -> None:
    artifact = make_file(storage.base_dir, export_key(uuid.uuid4()), age=timedelta(hours=3))

    assert await sweep(storage, retention=timedelta(hours=4)) == 0
    assert artifact.exists()
    assert await sweep(storage, retention=timedelta(hours=2)) == 1
    assert not artifact.exists()


async def test_files_the_app_does_not_name_are_never_deleted(
    storage: LocalStorageProvider,
) -> None:
    # Only the app's own keys and staging files are swept, however old the rest is.
    old = RETENTION * 10
    foreign = [
        make_file(storage.base_dir, f"{uuid.uuid4()}.CSV.tmp", age=old),
        make_file(storage.base_dir, "notes.txt", age=old),
        make_file(storage.base_dir, f"{uuid.uuid4()}.pdf", age=old),
        make_file(storage.base_dir, "report.export.xlsx", age=old),
    ]
    nested = storage.base_dir / "nested"
    nested.mkdir()
    inner = make_file(nested, upload_key(uuid.uuid4(), "CSV"), age=old)

    assert await sweep(storage) == 0
    assert all(path.exists() for path in foreign)
    assert inner.exists()


async def test_a_mixed_directory_counts_only_what_it_deleted(
    storage: LocalStorageProvider,
) -> None:
    stale_part = make_file(storage.base_dir, ".x.part", age=timedelta(hours=2))
    stale_batch = make_file(storage.base_dir, batch_key(uuid.uuid4()), age=timedelta(days=2))
    fresh_export = make_file(storage.base_dir, export_key(uuid.uuid4()), age=timedelta(hours=2))

    assert await sweep(storage) == 2
    assert not stale_part.exists()
    assert not stale_batch.exists()
    assert fresh_export.exists()


async def test_a_second_sweep_deletes_nothing(storage: LocalStorageProvider) -> None:
    make_file(storage.base_dir, ".x.part", age=timedelta(hours=2))
    make_file(storage.base_dir, upload_key(uuid.uuid4(), "XLSX"), age=timedelta(days=3))

    assert await sweep(storage) == 2
    assert await sweep(storage) == 0


async def test_a_missing_upload_directory_sweeps_nothing(storage: LocalStorageProvider) -> None:
    assert not storage.base_dir.exists()

    assert await sweep(storage) == 0


async def test_non_local_providers_sweep_nothing(tmp_path: Path) -> None:
    # GCS objects expire through the bucket's 30-day lifecycle rule, not through the sweep.
    gcs = GCSStorageProvider("quantis-test-bucket", client=object())

    assert await sweep(gcs) == 0
