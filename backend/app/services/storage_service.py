"""Where uploads and batch payloads wait for their worker, and where exports are cached.

`ENV=local` keeps them under `LOCAL_UPLOAD_DIR`; staging/production use the `GCS_UPLOAD_BUCKET`
bucket (research.md section 4), whose objects are only ever handed out as short-lived V4 signed
URLs. Object keys are always server-generated from the job or batch id (`upload_key`,
`export_key`, `batch_key`), never from the client's filename.
"""

import asyncio
import contextlib
import logging
import os
import re
import tempfile
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import google.auth
from fastapi import status
from google.api_core.exceptions import GoogleAPIError, NotFound
from google.auth.credentials import Signing
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.cloud.storage import Client
from google.cloud.storage.exceptions import DataCorruption, InvalidResponse
from google.cloud.storage.retry import DEFAULT_RETRY

from app.core.config import Settings
from app.core.exceptions import AppError, ErrorCode
from app.models.audit_job import AuditFileFormat

logger = logging.getLogger(__name__)

STORAGE_UNAVAILABLE_DETAIL = (
    "File storage is temporarily unavailable. Please try again in a moment."
)
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_KEY_PATTERN = re.compile(rf"{_UUID}\.(csv|xlsx|export\.xlsx|batch\.json)")


def upload_key(job_id: uuid.UUID, file_format: AuditFileFormat) -> str:
    return f"{job_id}.{file_format.lower()}"


def export_key(job_id: uuid.UUID) -> str:
    """Where the job's highlighted Excel workbook is cached (feature 003)."""
    return f"{job_id}.export.xlsx"


def batch_key(batch_id: uuid.UUID) -> str:
    """Where a transaction batch's JSON payload waits for its evaluation (feature 004)."""
    return f"{batch_id}.batch.json"


def is_storage_key(name: str) -> bool:
    """Whether `name` is a key this app stores (an upload, an export or a batch payload)."""
    return _KEY_PATTERN.fullmatch(name) is not None


def storage_unavailable(exc: OSError) -> AppError:
    """The 503 for a request that cannot go on without the storage; the reason is only logged."""
    logger.error("The file storage failed: %s", exc, exc_info=exc)
    return AppError(
        ErrorCode.STORAGE_UNAVAILABLE,
        STORAGE_UNAVAILABLE_DETAIL,
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
    )


async def discard(storage: "StorageProvider", key: str) -> None:
    """Delete a file whose row was not saved, without hiding the error that is on its way."""
    try:
        await storage.delete(key)
    except OSError:
        logger.warning("Could not delete %s, which no row refers to", key, exc_info=True)


def _check_key(key: str) -> str:
    if not is_storage_key(key):
        raise ValueError(f"invalid storage key: {key!r}")
    return key


@runtime_checkable
class StorageProvider(Protocol):
    """Every operation raises `OSError` when the storage fails, whatever the storage is.

    A missing object is `FileNotFoundError`, which callers handle apart from an outage.
    """

    async def save(self, key: str, data: bytes) -> None: ...

    async def read(self, key: str) -> bytes: ...

    async def delete(self, key: str) -> None:
        """Remove the object; a missing object is not an error."""
        ...

    async def signed_download_url(
        self, key: str, *, download_filename: str, expires_seconds: int = 60
    ) -> tuple[str, datetime] | None:
        """A time-limited GET URL for the object and its UTC expiry, or None if not supported.

        Raises `FileNotFoundError` when the object does not exist.
        """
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

    async def signed_download_url(
        self, key: str, *, download_filename: str, expires_seconds: int = 60
    ) -> tuple[str, datetime] | None:
        """Local files are served by the API itself (200 with the bytes), never signed."""
        _check_key(key)
        return None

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


_CLOUD_PLATFORM_SCOPE = "https://www.googleapis.com/auth/cloud-platform"
_XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# Quoted inside `attachment; filename="..."`: no quote, backslash or control character.
_DOWNLOAD_FILENAME = re.compile(r'[^"\\\x00-\x1f\x7f]+')
# One HTTP transport for credential refreshes, reusing its connections.
_AUTH_REQUEST = Request()
# The client's own 120 s is as long as the page waits, so the visitor would never read our answer.
# One attempt has 30 s to connect and send the whole body, and GCS may then stay silent for 10 s;
# no new attempt starts after 20 s. So an outage is reported in about 30 s.
_SEND_TIMEOUT_SECONDS = 30
_ANSWER_TIMEOUT_SECONDS = 10
_RETRY = DEFAULT_RETRY.with_timeout(20)
# The client calls IAM signBlob with limits of its own, so the signature as a whole gets one.
_SIGNING_TIMEOUT_SECONDS = 30
# `GoogleAPIError` is the parent of what the API answers and of `RetryError`, the end of an outage.
_GCS_ERRORS = (GoogleAPIError, GoogleAuthError, InvalidResponse, DataCorruption)


@contextlib.contextmanager
def _failures_as_os_error(action: str, key: str) -> Iterator[None]:
    try:
        yield
    except _GCS_ERRORS as exc:
        raise OSError(f"Could not {action} {key} in GCS: {exc}") from exc


def _limits() -> dict[str, Any]:
    return {"timeout": (_SEND_TIMEOUT_SECONDS, _ANSWER_TIMEOUT_SECONDS), "retry": _RETRY}


def _check_download_filename(filename: str) -> str:
    if not _DOWNLOAD_FILENAME.fullmatch(filename):
        raise ValueError(f"invalid download filename: {filename!r}")
    return filename


def _media_type(key: str) -> str:
    if key.endswith(".json"):
        return "application/json"
    return "text/csv" if key.endswith(".csv") else _XLSX_MEDIA_TYPE


class GCSStorageProvider:
    """Objects in one GCS bucket; the blocking client calls run in worker threads.

    The client and credentials come from Application Default Credentials on first use, so
    building the provider needs neither. On Cloud Run those credentials have no private key, so
    URLs are signed through the IAM `signBlob` API (the runtime service account needs
    `roles/iam.serviceAccountTokenCreator` on itself; plan.md, Cloud Infrastructure).
    """

    def __init__(self, bucket_name: str, *, client: Any = None, credentials: Any = None) -> None:
        if not bucket_name:
            raise ValueError("GCS_UPLOAD_BUCKET must be set when ENV is staging or production")
        self.bucket_name = bucket_name
        self._client = client
        self._credentials = credentials

    def _blob(self, key: str) -> Any:
        """Runs in a worker thread: the first call looks up Application Default Credentials."""
        if self._client is None:
            if self._credentials is None:
                self._credentials, _ = google.auth.default(scopes=[_CLOUD_PLATFORM_SCOPE])
            self._client = Client(credentials=self._credentials)
        return self._client.bucket(self.bucket_name).blob(key)

    async def save(self, key: str, data: bytes) -> None:
        await asyncio.to_thread(self._save, _check_key(key), data)

    async def read(self, key: str) -> bytes:
        return await asyncio.to_thread(self._read, _check_key(key))

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._delete, _check_key(key))

    async def signed_download_url(
        self, key: str, *, download_filename: str, expires_seconds: int = 60
    ) -> tuple[str, datetime] | None:
        _check_key(key)
        _check_download_filename(download_filename)
        # Its `TimeoutError` is an `OSError`, as this class promises; the thread ends by itself.
        async with asyncio.timeout(_SIGNING_TIMEOUT_SECONDS):
            return await asyncio.to_thread(self._sign, key, download_filename, expires_seconds)

    def _save(self, key: str, data: bytes) -> None:
        with _failures_as_os_error("store", key):
            self._blob(key).upload_from_string(data, content_type=_media_type(key), **_limits())

    def _read(self, key: str) -> bytes:
        with _failures_as_os_error("read", key):
            try:
                data: bytes = self._blob(key).download_as_bytes(**_limits())
            except NotFound as exc:
                raise FileNotFoundError(key) from exc
        return data

    def _delete(self, key: str) -> None:
        with _failures_as_os_error("delete", key), contextlib.suppress(NotFound):
            self._blob(key).delete(**_limits())

    def _sign(self, key: str, download_filename: str, expires_seconds: int) -> tuple[str, datetime]:
        with _failures_as_os_error("sign the download URL of", key):
            return self._sign_blob(key, download_filename, expires_seconds)

    def _sign_blob(
        self, key: str, download_filename: str, expires_seconds: int
    ) -> tuple[str, datetime]:
        blob = self._blob(key)
        # Checks existence without downloading: the workbook never passes through the API.
        if not blob.exists(**_limits()):
            raise FileNotFoundError(key)
        lifetime = timedelta(seconds=expires_seconds)
        expires_at = datetime.now(UTC) + lifetime
        url: str = blob.generate_signed_url(
            version="v4",
            method="GET",
            expiration=lifetime,
            response_disposition=f'attachment; filename="{download_filename}"',
            **self._signing_identity(),
        )
        return url, expires_at

    def _signing_identity(self) -> dict[str, str]:
        """Nothing for a service account key; else the account and token for IAM signBlob."""
        credentials = self._credentials
        if credentials is None or isinstance(credentials, Signing):
            return {}
        if not credentials.valid:
            # The metadata server reports the real account email only after a refresh.
            credentials.refresh(_AUTH_REQUEST)
        email = getattr(credentials, "service_account_email", None)
        if not email or email == "default":
            raise OSError(
                "Signing download URLs needs service account credentials "
                "(a key file, or the Cloud Run metadata server)"
            )
        return {"service_account_email": email, "access_token": credentials.token}


@lru_cache(maxsize=4)
def _gcs_provider(bucket_name: str) -> GCSStorageProvider:
    """One provider, and so one GCS client and credential refresh cycle, per bucket."""
    return GCSStorageProvider(bucket_name)


def get_storage_provider(settings: Settings) -> StorageProvider:
    if settings.ENV == "local":
        return LocalStorageProvider(settings.LOCAL_UPLOAD_DIR)
    return _gcs_provider(settings.GCS_UPLOAD_BUCKET)
