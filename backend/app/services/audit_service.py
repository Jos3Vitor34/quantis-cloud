"""Audit job lifecycle: creating jobs from uploads (US1) and auditing them in the background (US2).

The worker (`process_audit_job`) takes only the job id: everything else, including the caller's
`key_columns`, is read from the job row. It runs after the upload response, so it opens its own
session (research.md section 1) and never reuses the request's.
"""

import asyncio
import logging
import uuid
import weakref
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import cast

from fastapi import UploadFile
from sqlalchemy import null, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_sessionmaker
from app.models import Anomaly, AuditJob, User
from app.models.audit_job import AuditFileFormat
from app.models.base import utcnow
from app.services import statistical_engine
from app.services.file_validator import max_upload_bytes, validate_uploaded_spreadsheet
from app.services.storage_service import StorageProvider, get_storage_provider, upload_key

logger = logging.getLogger(__name__)

INTERNAL_FAILURE_MESSAGE = (
    "The audit could not be completed because of an internal error. Try again later."
)
MISSING_UPLOAD_MESSAGE = "The uploaded file is no longer available. Upload it again."

# asyncio primitives bind to one event loop, so keep one semaphore per running loop.
_worker_slots: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)


def parse_key_columns(raw: str | None) -> list[str] | None:
    """Split the comma-separated form field into trimmed, non-empty names; None if none remain."""
    names = [name.strip() for name in (raw or "").split(",")]
    return [name for name in names if name] or None


async def create_audit_job(
    session: AsyncSession,
    *,
    user: User,
    upload: UploadFile,
    storage: StorageProvider,
    settings: Settings,
    key_columns: str | None = None,
) -> AuditJob:
    """Validate the upload against the user's tier, store it, and record a PENDING job.

    `key_columns` (the raw comma-separated form field) is saved on the job, so the background
    worker needs only the job id. Raises 413 `AUDIT_FILE_TOO_LARGE` or 422 `AUDIT_FILE_INVALID`
    before anything is stored.
    """
    validated = await validate_uploaded_spreadsheet(
        upload,
        max_bytes=max_upload_bytes(settings, is_demo=user.is_demo),
        max_uncompressed_bytes=settings.MAX_XLSX_UNCOMPRESSED_BYTES,
    )
    job = AuditJob(
        id=uuid.uuid4(),
        user_id=user.id,
        is_sample=False,
        filename=validated.filename,
        file_format=validated.file_format,
        file_size_bytes=validated.size_bytes,
        status="PENDING",
        key_columns=parse_key_columns(key_columns),
    )
    # The file is written first so a committed job always has its upload; if the insert
    # fails, the orphaned file is removed again.
    key = upload_key(job.id, validated.file_format)
    await storage.save(key, validated.content)
    try:
        session.add(job)
        await session.commit()
    except BaseException:
        await storage.delete(key)
        raise
    return job


@asynccontextmanager
async def worker_slot() -> AsyncIterator[None]:
    """Hold one of `AUDIT_WORKER_CONCURRENCY` slots, bounding the spreadsheets held in memory."""
    loop = asyncio.get_running_loop()
    slots = _worker_slots.get(loop)
    if slots is None:
        slots = _worker_slots[loop] = asyncio.Semaphore(get_settings().AUDIT_WORKER_CONCURRENCY)
    async with slots:
        yield


async def process_audit_job(job_id: uuid.UUID) -> None:
    """Audit one PENDING job and record COMPLETED or FAILED; the upload is always removed.

    Idempotent: only a PENDING job is claimed, so a repeated or concurrent delivery of the
    same id does nothing. Never raises for a failed audit; the reason goes on the job.
    """
    settings = get_settings()
    storage = get_storage_provider(settings)
    async with get_sessionmaker()() as session:
        job = await _claim(session, job_id)
        if job is None:
            logger.info("Audit job %s is not pending; skipped", job_id)
            return
        # The CHECK constraint on audit_jobs.file_format guarantees one of the literals.
        file_format = cast(AuditFileFormat, job.file_format)
        key = upload_key(job.id, file_format)
        try:
            await _audit(session, job, file_format, storage, key, settings)
        except statistical_engine.SpreadsheetAuditError as exc:
            await _fail(session, job_id, str(exc))
        except FileNotFoundError:
            await _fail(session, job_id, MISSING_UPLOAD_MESSAGE)
        except Exception:
            logger.exception("Audit job %s failed unexpectedly", job_id)
            await _fail(session, job_id, INTERNAL_FAILURE_MESSAGE)
        finally:
            try:
                await storage.delete(key)
            except Exception:
                logger.exception("Could not delete the upload of audit job %s", job_id)


async def _claim(session: AsyncSession, job_id: uuid.UUID) -> AuditJob | None:
    """PENDING -> PROCESSING in one conditional UPDATE, so only one worker wins the job."""
    claimed = await session.scalar(
        update(AuditJob)
        .where(AuditJob.id == job_id, AuditJob.status == "PENDING")
        .values(status="PROCESSING")
        .returning(AuditJob.id)
    )
    await session.commit()
    if claimed is None:
        return None
    return await session.get(AuditJob, job_id)


async def _audit(
    session: AsyncSession,
    job: AuditJob,
    file_format: AuditFileFormat,
    storage: StorageProvider,
    key: str,
    settings: Settings,
) -> None:
    owner = await session.get(User, job.user_id) if job.user_id is not None else None
    is_demo = owner is not None and owner.is_demo
    async with worker_slot():
        content = await storage.read(key)
        # pandas/openpyxl work is CPU-bound; keep it off the event loop.
        outcome = await asyncio.to_thread(
            statistical_engine.audit_spreadsheet,
            content,
            file_format,
            max_rows=settings.MAX_ROWS_DEMO if is_demo else settings.MAX_ROWS_STANDARD,
            is_demo=is_demo,
            key_columns=job.key_columns,
            max_persisted_anomalies=settings.MAX_PERSISTED_ANOMALIES_PER_JOB,
        )
    job.status = "COMPLETED"
    job.row_count = outcome.row_count
    job.column_count = outcome.column_count
    job.anomaly_count = outcome.total_anomalies  # exact, before the persistence cap
    job.metadata_summary = outcome.metadata_summary.model_dump(mode="json")
    job.error_message = None
    job.completed_at = utcnow()
    session.add_all(
        Anomaly(
            audit_job_id=job.id,
            anomaly_type=finding.anomaly_type,
            severity=finding.severity,
            row_index=finding.row_index,
            column_name=finding.column_name,
            observed_value=finding.observed_value,
            expected_or_threshold=finding.expected_or_threshold,
            details=finding.details,
        )
        for finding in outcome.anomalies
    )
    await session.commit()


async def _fail(session: AsyncSession, job_id: uuid.UUID, message: str) -> None:
    """Record FAILED with a user-safe message (any half-written results are rolled back)."""
    try:
        await session.rollback()
        await session.execute(
            update(AuditJob)
            .where(AuditJob.id == job_id)
            .values(
                status="FAILED",
                error_message=message,
                completed_at=utcnow(),
                row_count=None,
                column_count=None,
                anomaly_count=0,
                metadata_summary=null(),
            )
        )
        await session.commit()
    except Exception:
        logger.exception("Could not mark audit job %s as failed", job_id)
