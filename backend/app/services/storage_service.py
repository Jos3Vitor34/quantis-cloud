"""Where validated uploads wait for the background audit.

`ENV=local` keeps them under `LOCAL_UPLOAD_DIR`; staging/production are meant to use a GCS
bucket (research.md section 1), which is only a hook for now. Object keys are always
server-generated from the job id and format (`upload_key`), never from the client's filename.
"""

import asyncio
import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Protocol, runtime_checkable

from app.core.config import Settings
from app.models.audit_job import AuditFileFormat

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_KEY_PATTERN = re.compile(rf"{_UUID}\.(csv|xlsx|export\.xlsx)")


def upload_key(job_id: uuid.UUID, file_format: AuditFileFormat) -> str:
    return f"{job_id}.{file_format.lower()}"


def export_key(job_id: uuid.UUID) -> str:
    """Where the job's highlighted Excel workbook is cached (feature 003)."""
    return f"{job_id}.export.xlsx"


def _check_key(key: str) -> str:
    if not _KEY_PATTERN.fullmatch(key):
        raise ValueError(f"invalid storage key: {key!r}")
    return key


@runtime_checkable
class StorageProvider(Protocol):
    async def save(self, key: str, data: bytes) -> None: ...

    async def read(self, key: str) -> bytes: ...

    async def delete(self, key: str) -> None:
        """Remove the object; a missing object is not an error."""
        ...


class LocalStorageProvider:
    """Files under `base_dir`; blocking I/O runs in worker threads."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir

    def path_for(self, key: str) -> Path:
        return self.base_dir / _check_key(key)

    async def save(self, key: str, data: bytes) -> None:
        await asyncio.to_thread(self._save, self.path_for(key), data)

    async def read(self, key: str) -> bytes:
        return await asyncio.to_thread(self.path_for(key).read_bytes)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self.path_for(key).unlink, missing_ok=True)

    def _save(self, target: Path, data: bytes) -> None:
        self.base_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        # mkstemp creates the file 0600; the rename makes the upload appear whole or not at all.
        fd, temp_name = tempfile.mkstemp(dir=self.base_dir, prefix=".", suffix=".part")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.replace(temp_name, target)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise


class GCSStorageProvider:
    """Hook for the staging/production GCS bucket (`GCS_UPLOAD_BUCKET`); not implemented yet."""

    _MESSAGE = "GCS upload storage is not implemented yet; only ENV=local storage is available"

    async def save(self, key: str, data: bytes) -> None:
        raise NotImplementedError(self._MESSAGE)

    async def read(self, key: str) -> bytes:
        raise NotImplementedError(self._MESSAGE)

    async def delete(self, key: str) -> None:
        raise NotImplementedError(self._MESSAGE)


def get_storage_provider(settings: Settings) -> StorageProvider:
    if settings.ENV == "local":
        return LocalStorageProvider(settings.LOCAL_UPLOAD_DIR)
    return GCSStorageProvider()
