"""T011: environment-abstracted upload storage (DB-free)."""

import asyncio
import os
import sys
import uuid
from pathlib import Path

import pytest

from app.core.config import Settings
from app.services.storage_service import (
    GCSStorageProvider,
    LocalStorageProvider,
    StorageProvider,
    get_storage_provider,
    upload_key,
)

JOB_ID = uuid.UUID("6f1c2d3e-4b5a-4c7d-8e9f-0a1b2c3d4e5f")


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "DATABASE_URL": "postgresql+asyncpg://quantis:quantis@localhost:5432/quantis",
        "JWT_SECRET_KEY": "x" * 48,
        **overrides,
    }
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


def test_upload_key_is_derived_from_the_job_id_and_format_only() -> None:
    assert upload_key(JOB_ID, "CSV") == f"{JOB_ID}.csv"
    assert upload_key(JOB_ID, "XLSX") == f"{JOB_ID}.xlsx"


async def test_save_then_read_round_trips_the_bytes(tmp_path: Path) -> None:
    storage = LocalStorageProvider(tmp_path)
    key = upload_key(JOB_ID, "CSV")

    await storage.save(key, b"date,amount\n2026-01-01,10.50\n")

    assert await storage.read(key) == b"date,amount\n2026-01-01,10.50\n"
    assert (tmp_path / key).is_file()


async def test_save_creates_a_missing_upload_dir(tmp_path: Path) -> None:
    storage = LocalStorageProvider(tmp_path / "nested" / "uploads")

    await storage.save(upload_key(JOB_ID, "XLSX"), b"PK\x03\x04")

    assert (tmp_path / "nested" / "uploads" / f"{JOB_ID}.xlsx").is_file()


async def test_save_leaves_no_temporary_files_behind(tmp_path: Path) -> None:
    storage = LocalStorageProvider(tmp_path)

    await storage.save(upload_key(JOB_ID, "CSV"), b"a,b\n1,2\n")

    assert os.listdir(tmp_path) == [f"{JOB_ID}.csv"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
async def test_saved_files_are_private_to_the_service_user(tmp_path: Path) -> None:
    storage = LocalStorageProvider(tmp_path)
    key = upload_key(JOB_ID, "CSV")

    await storage.save(key, b"a\n1\n")

    assert (tmp_path / key).stat().st_mode & 0o777 == 0o600


async def test_delete_removes_the_file(tmp_path: Path) -> None:
    storage = LocalStorageProvider(tmp_path)
    key = upload_key(JOB_ID, "CSV")
    await storage.save(key, b"a\n1\n")

    await storage.delete(key)

    assert not (tmp_path / key).exists()


async def test_delete_of_a_missing_file_is_a_no_op(tmp_path: Path) -> None:
    # The worker deletes on both COMPLETED and FAILED paths; a second cleanup must not raise.
    storage = LocalStorageProvider(tmp_path)

    await storage.delete(upload_key(JOB_ID, "CSV"))


async def test_read_of_a_missing_file_raises_file_not_found(tmp_path: Path) -> None:
    storage = LocalStorageProvider(tmp_path)

    with pytest.raises(FileNotFoundError):
        await storage.read(upload_key(JOB_ID, "CSV"))


@pytest.mark.parametrize(
    "key",
    [
        "../escape.csv",
        "..\\escape.csv",
        f"sub/{JOB_ID}.csv",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        f"{JOB_ID}.exe",
        f"{JOB_ID}.CSV",
        "ledger.csv",
        "",
    ],
)
@pytest.mark.parametrize("operation", ["save", "read", "delete"])
async def test_keys_that_are_not_server_generated_are_rejected(
    tmp_path: Path, key: str, operation: str
) -> None:
    storage = LocalStorageProvider(tmp_path / "uploads")

    with pytest.raises(ValueError, match="storage key"):
        if operation == "save":
            await storage.save(key, b"x")
        elif operation == "read":
            await storage.read(key)
        else:
            await storage.delete(key)

    # Rejected before any I/O: nothing was written anywhere, not even the upload dir.
    assert await asyncio.to_thread(os.listdir, tmp_path) == []


async def test_concurrent_saves_of_different_jobs_do_not_interfere(tmp_path: Path) -> None:
    storage = LocalStorageProvider(tmp_path)
    keys = [upload_key(uuid.uuid4(), "CSV") for _ in range(16)]

    await asyncio.gather(
        *(storage.save(key, f"id\n{index}\n".encode()) for index, key in enumerate(keys))
    )

    contents = await asyncio.gather(*(storage.read(key) for key in keys))
    assert contents == [f"id\n{index}\n".encode() for index in range(len(keys))]


def test_local_env_uses_local_storage_under_the_configured_dir(tmp_path: Path) -> None:
    provider = get_storage_provider(_settings(ENV="local", LOCAL_UPLOAD_DIR=tmp_path))

    assert isinstance(provider, LocalStorageProvider)
    assert provider.base_dir == tmp_path
    assert isinstance(provider, StorageProvider)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_deployed_envs_get_the_gcs_hook(env: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("K_SERVICE", raising=False)

    provider = get_storage_provider(_settings(ENV=env))

    assert isinstance(provider, GCSStorageProvider)
    assert isinstance(provider, StorageProvider)


@pytest.mark.parametrize("operation", ["save", "read", "delete"])
async def test_gcs_hook_is_not_implemented_yet(operation: str) -> None:
    provider = GCSStorageProvider()
    key = upload_key(JOB_ID, "CSV")

    with pytest.raises(NotImplementedError, match="GCS"):
        if operation == "save":
            await provider.save(key, b"x")
        elif operation == "read":
            await provider.read(key)
        else:
            await provider.delete(key)


def test_local_provider_never_writes_outside_its_base_dir(tmp_path: Path) -> None:
    storage = LocalStorageProvider(tmp_path / "uploads")

    assert storage.path_for(upload_key(JOB_ID, "CSV")).parent == tmp_path / "uploads"
    assert os.path.commonpath([storage.path_for(upload_key(JOB_ID, "XLSX")), tmp_path]) == str(
        tmp_path
    )
