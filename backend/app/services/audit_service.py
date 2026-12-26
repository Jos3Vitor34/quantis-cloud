"""Audit job lifecycle: creating jobs from uploads (US1), auditing them in the background (US2),
and reading them back with tenant isolation (US3).

The worker (`process_audit_job`) takes only the job id: everything else, including the caller's
`key_columns`, is read from the job row. It runs after the upload response, so it opens its own
session (research.md section 1) and never reuses the request's.
"""

import asyncio
import logging
import uuid
import weakref
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, cast

from fastapi import UploadFile, status
from sqlalchemy import ColumnElement, case, func, null, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import InstrumentedAttribute, defer, undefer

from app.core.config import Settings, get_settings
from app.core.database import get_sessionmaker
from app.core.exceptions import AppError, ErrorCode
from app.models import Anomaly, AuditJob, User
from app.models.anomaly import AnomalySeverity, AnomalyType
from app.models.audit_job import AuditFileFormat
from app.models.base import ProseLanguage, utcnow
from app.schemas.audit import (
    AnomalyResponse,
    AuditJobResponse,
    AuditMetadataSummary,
    AuditReportResponse,
)
from app.services import demo_seed, statistical_engine
from app.services.file_validator import max_upload_bytes, validate_uploaded_spreadsheet
from app.services.storage_service import (
    StorageProvider,
    discard,
    get_storage_provider,
    storage_unavailable,
    upload_key,
)

logger = logging.getLogger(__name__)

INTERNAL_FAILURE_MESSAGE = (
    "The audit could not be completed because of an internal error. Try again later."
)
MISSING_UPLOAD_MESSAGE = "The uploaded file is no longer available. Upload it again."
INTERRUPTED_MESSAGE = "The audit was interrupted. Upload the spreadsheet again."
DISPATCH_FAILURE_MESSAGE = (
    "The audit could not be queued for processing. Upload the spreadsheet again later."
)

# asyncio primitives bind to one event loop, so keep one semaphore per running loop.
_worker_slots: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)


async def fail_undispatched_job(
    session: AsyncSession, job: AuditJob, storage: StorageProvider
) -> AuditJob:
    """The job could not be handed to the worker (e.g. Cloud Tasks refused the task).

    Nothing would ever run it, so it is FAILED at once with a user-safe message instead of
    staying PENDING forever, and its upload is removed.

    The dispatch can also fail after the task was created (a lost reply). A job that has left
    PENDING therefore belongs to its worker: it and its upload are left alone, and the stored row
    is returned as it is.
    """
    won = await session.scalar(
        update(AuditJob)
        .where(AuditJob.id == job.id, AuditJob.status == "PENDING")
        .values(status="FAILED", error_message=DISPATCH_FAILURE_MESSAGE, completed_at=utcnow())
        .returning(AuditJob.id)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    if won is None:
        logger.warning("Audit job %s had already started; its dispatch error is ignored", job.id)
    else:
        try:
            await storage.delete(upload_key(job.id, cast(AuditFileFormat, job.file_format)))
        except Exception:
            logger.exception("Could not delete the upload of undispatched audit job %s", job.id)
    stored = await session.scalar(
        select(AuditJob).where(AuditJob.id == job.id).execution_options(populate_existing=True)
    )
    return stored or job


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
    before anything is stored, and 503 `STORAGE_UNAVAILABLE` when it cannot be stored.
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
    try:
        await storage.save(key, validated.content)
    except OSError as exc:
        raise storage_unavailable(exc) from exc
    try:
        session.add(job)
        await session.commit()
    except BaseException:
        await discard(storage, key)
        raise
    return job


# --- Reading jobs and reports (US3) -------------------------------------------------------------

JOB_NOT_FOUND_DETAIL = "Audit job not found."
# The engine's persistence order (statistical_engine._rank_key), so a report page lists the
# same findings first that the engine kept first. COLLATE "C" compares by code point, as Python
# does; the database's default collation would order "a" before "B".
_SEVERITY_ORDER = case(
    {severity: rank for rank, severity in enumerate(("CRITICAL", "HIGH", "MEDIUM", "LOW"))},
    value=Anomaly.severity,
)
REPORT_ORDER = (
    _SEVERITY_ORDER.asc(),
    Anomaly.row_index.asc().nulls_first(),
    Anomaly.column_name.collate("C").asc().nulls_first(),
    Anomaly.anomaly_type.collate("C").asc(),
    Anomaly.id.asc(),
)


# Large JSONB that AuditJobResponse never shows; only the report reads metadata_summary, and
# only the executive report endpoint (feature 003) and the export read executive_report. Its
# Portuguese version is deferred by the model itself.
_NOT_IN_JOB_RESPONSE = (
    defer(AuditJob.metadata_summary),
    defer(AuditJob.key_columns),
    defer(AuditJob.executive_report),
)


# The executive report is saved once per language.
REPORT_COLUMNS: dict[ProseLanguage, InstrumentedAttribute[dict[str, Any] | None]] = {
    "en": AuditJob.executive_report,
    "pt-BR": AuditJob.executive_report_pt_br,
}


def _visible_to(user: User) -> ColumnElement[bool]:
    """Jobs the user may read: their own, plus the shared samples for demo sessions (FR-010)."""
    owned = AuditJob.user_id == user.id
    return or_(owned, AuditJob.is_sample.is_(True)) if user.is_demo else owned


async def list_user_audit_jobs(session: AsyncSession, user: User) -> list[AuditJob]:
    """The user's jobs (and, for demo sessions, the sample audits), newest first."""
    if user.is_demo:
        await demo_seed.ensure_demo_sample_audits(session)
    jobs = await session.scalars(
        select(AuditJob)
        .options(*_NOT_IN_JOB_RESPONSE)
        .where(_visible_to(user))
        .order_by(AuditJob.created_at.desc(), AuditJob.id.desc())
    )
    return list(jobs)


async def get_audit_job_for_user(
    session: AsyncSession,
    user: User,
    job_id: uuid.UUID,
    *,
    with_summary: bool = False,
    with_report: ProseLanguage | None = None,
) -> AuditJob:
    """The job, or 404 `AUDIT_JOB_NOT_FOUND` whether it is missing or someone else's.

    `metadata_summary` (and `key_columns`) are loaded only `with_summary`, and the executive
    report only in the language of `with_report`; reading them otherwise would need a lazy load,
    which an AsyncSession refuses.
    """
    if user.is_demo:
        await demo_seed.ensure_demo_sample_audits(session)
    query = select(AuditJob).where(AuditJob.id == job_id, _visible_to(user))
    if not with_summary:
        query = query.options(defer(AuditJob.metadata_summary), defer(AuditJob.key_columns))
    for language, column in REPORT_COLUMNS.items():
        query = query.options(undefer(column) if language == with_report else defer(column))
    job = await session.scalar(query)
    if job is None:
        raise AppError(
            ErrorCode.AUDIT_JOB_NOT_FOUND,
            JOB_NOT_FOUND_DETAIL,
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return job


async def get_audit_report_for_user(
    session: AsyncSession,
    user: User,
    job_id: uuid.UUID,
    *,
    anomaly_type: AnomalyType | None = None,
    severity: AnomalySeverity | None = None,
    limit: int,
    offset: int,
) -> AuditReportResponse:
    """The job, its whole-dataset summary, and one page of its persisted findings.

    `total_anomalies` counts the persisted findings that match the filters; the summary keeps
    the exact totals of the whole dataset.
    """
    job = await get_audit_job_for_user(session, user, job_id, with_summary=True)
    filters = [Anomaly.audit_job_id == job.id]
    if anomaly_type is not None:
        filters.append(Anomaly.anomaly_type == anomaly_type)
    if severity is not None:
        filters.append(Anomaly.severity == severity)

    total = await session.scalar(select(func.count()).select_from(Anomaly).where(*filters)) or 0
    page: Sequence[Anomaly] = []
    # Past the last finding the page is empty; an offset beyond BIGINT would be a query error.
    if offset < total:
        query = select(Anomaly).where(*filters).order_by(*REPORT_ORDER)
        page = (await session.scalars(query.limit(limit).offset(offset))).all()
    summary = job.metadata_summary
    return AuditReportResponse(
        job=AuditJobResponse.model_validate(job),
        metadata_summary=None if summary is None else AuditMetadataSummary.model_validate(summary),
        anomalies=[AnomalyResponse.model_validate(anomaly) for anomaly in page],
        total_anomalies=total,
        limit=limit,
        offset=offset,
    )


# --- Background audit (US2) ---------------------------------------------------------------------


@asynccontextmanager
async def worker_slot() -> AsyncIterator[None]:
    """Hold one of `AUDIT_WORKER_CONCURRENCY` slots, bounding the spreadsheets held in memory."""
    loop = asyncio.get_running_loop()
    slots = _worker_slots.get(loop)
    if slots is None:
        slots = _worker_slots[loop] = asyncio.Semaphore(get_settings().AUDIT_WORKER_CONCURRENCY)
    async with slots:
        yield


@dataclass(frozen=True, slots=True)
class _ClaimedJob:
    """What the audit needs from the job row, read while the job is claimed."""

    id: uuid.UUID
    file_format: AuditFileFormat
    key_columns: list[str] | None
    is_demo: bool

    @property
    def upload_key(self) -> str:
        return upload_key(self.id, self.file_format)


async def process_audit_job(job_id: uuid.UUID, *, raise_on_claim_error: bool = False) -> None:
    """Audit one PENDING job and record COMPLETED or FAILED.

    A COMPLETED job keeps its upload, which the feature 003 export reads again; a FAILED or
    cancelled one has it removed. The first terminal state wins (domain.md section 2.9): if the
    maintenance sweep failed the job meanwhile, or its demo user was deleted, the result is
    dropped.

    Idempotent: only a PENDING job is claimed, so a repeated or concurrent delivery of the same
    id does nothing. The worker slot is taken before the claim, so a queued job stays PENDING,
    and no database connection is held while the file is read or the engine runs. It never
    raises for a failed audit (the reason goes on the job); a cancelled audit is marked FAILED
    and the cancellation is re-raised.

    A claim that fails (e.g. the database is unreachable) leaves the job PENDING. It is only
    logged by default (a background task has nobody to tell); with `raise_on_claim_error` it is
    re-raised, so the Cloud Tasks worker endpoint answers 5xx and the queue retries the delivery.
    """
    settings = get_settings()
    storage = get_storage_provider(settings)
    async with worker_slot():
        try:
            sessions = get_sessionmaker()
            job = await _claim(sessions, job_id)
        except Exception:
            # Nothing was changed; the job stays PENDING and its upload is kept.
            logger.exception("Could not claim audit job %s", job_id)
            if raise_on_claim_error:
                raise
            return
        if job is None:
            logger.info("Audit job %s is not pending; skipped", job_id)
            return
        completed = False
        try:
            content = await storage.read(job.upload_key)
            # The engine is CPU-bound pure Python/numpy; keep it off the event loop.
            outcome = await asyncio.to_thread(
                statistical_engine.audit_spreadsheet,
                content,
                job.file_format,
                max_rows=settings.MAX_ROWS_DEMO if job.is_demo else settings.MAX_ROWS_STANDARD,
                is_demo=job.is_demo,
                max_columns=(
                    settings.MAX_COLUMNS_DEMO if job.is_demo else settings.MAX_COLUMNS_STANDARD
                ),
                key_columns=job.key_columns,
                max_persisted_anomalies=settings.MAX_PERSISTED_ANOMALIES_PER_JOB,
            )
            del content
            completed = await _complete(sessions, job.id, outcome)
        except statistical_engine.SpreadsheetAuditError as exc:
            await _fail(sessions, job.id, str(exc))
        except FileNotFoundError:
            await _fail(sessions, job.id, MISSING_UPLOAD_MESSAGE)
        except asyncio.CancelledError:
            # Shutdown or scale-in: leave a terminal state instead of PROCESSING forever.
            await asyncio.shield(_fail(sessions, job.id, INTERRUPTED_MESSAGE))
            raise
        except Exception:
            logger.exception("Audit job %s failed unexpectedly", job_id)
            await _fail(sessions, job.id, INTERNAL_FAILURE_MESSAGE)
        finally:
            # An error can also arrive just after the result was committed, so the row decides.
            if not completed and await _upload_is_unused(sessions, job.id):
                try:
                    await storage.delete(job.upload_key)
                except Exception:
                    logger.exception("Could not delete the upload of audit job %s", job_id)


async def _claim(
    sessions: async_sessionmaker[AsyncSession], job_id: uuid.UUID
) -> _ClaimedJob | None:
    """PENDING -> PROCESSING in one conditional UPDATE, so only one worker wins the job.

    The session is closed before returning, which gives its connection back to the pool.
    """
    async with sessions() as session:
        row = (
            await session.execute(
                update(AuditJob)
                .where(AuditJob.id == job_id, AuditJob.status == "PENDING")
                .values(status="PROCESSING")
                .returning(
                    AuditJob.id, AuditJob.file_format, AuditJob.key_columns, AuditJob.user_id
                )
            )
        ).one_or_none()
        if row is None:
            await session.commit()
            return None
        owner = await session.get(User, row.user_id) if row.user_id is not None else None
        await session.commit()
    return _ClaimedJob(
        id=row.id,
        # The CHECK constraint on audit_jobs.file_format guarantees one of the literals.
        file_format=cast(AuditFileFormat, row.file_format),
        key_columns=row.key_columns,
        is_demo=owner is not None and owner.is_demo,
    )


async def _complete(
    sessions: async_sessionmaker[AsyncSession],
    job_id: uuid.UUID,
    outcome: statistical_engine.AuditOutcome,
) -> bool:
    """PROCESSING -> COMPLETED with the findings; False if the job left PROCESSING meanwhile.

    The conditional UPDATE comes first: it locks the row until the commit, so neither the sweep
    nor a deletion can come between it and the findings.
    """
    async with sessions() as session:
        won = await session.scalar(
            update(AuditJob)
            .where(AuditJob.id == job_id, AuditJob.status == "PROCESSING")
            .values(
                status="COMPLETED",
                row_count=outcome.row_count,
                column_count=outcome.column_count,
                anomaly_count=outcome.total_anomalies,  # exact, before the persistence cap
                row_index_basis="PHYSICAL",  # what the engine's findings count
                metadata_summary=outcome.metadata_summary.model_dump(mode="json"),
                error_message=None,
                completed_at=utcnow(),
            )
            .returning(AuditJob.id)
        )
        if won is None:
            logger.warning("Audit job %s ended before its late result, which is dropped", job_id)
            return False
        session.add_all(
            Anomaly(
                audit_job_id=job_id,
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
    return True


async def _fail(
    sessions: async_sessionmaker[AsyncSession], job_id: uuid.UUID, message: str
) -> None:
    """PROCESSING -> FAILED with a user-safe message, in a fresh session (nothing half-written).

    A job that already reached a terminal state keeps it.
    """
    try:
        async with sessions() as session:
            won = await session.scalar(
                update(AuditJob)
                .where(AuditJob.id == job_id, AuditJob.status == "PROCESSING")
                .values(
                    status="FAILED",
                    error_message=message,
                    completed_at=utcnow(),
                    row_count=None,
                    column_count=None,
                    anomaly_count=0,
                    metadata_summary=null(),
                )
                .returning(AuditJob.id)
            )
            await session.commit()
        if won is None:
            logger.warning("Audit job %s had already ended; its state is kept", job_id)
    except Exception:
        logger.exception("Could not mark audit job %s as failed", job_id)


async def _upload_is_unused(sessions: async_sessionmaker[AsyncSession], job_id: uuid.UUID) -> bool:
    """Whether the job is FAILED or gone. When in doubt the upload stays: a COMPLETED job needs
    it for the export, and the sweep deletes the file of a job it recovers.
    """
    try:
        async with sessions() as session:
            job_status = await session.scalar(select(AuditJob.status).where(AuditJob.id == job_id))
    except Exception:
        logger.exception("Could not read the state of audit job %s; its upload is kept", job_id)
        return False
    return job_status in (None, "FAILED")
