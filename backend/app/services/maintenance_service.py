"""Serverless lifecycle maintenance (Feature 005): recovery of stranded work and pruning.

`run_maintenance_sweep` is called by `POST /api/v1/internal/maintenance/sweep`, which Cloud
Scheduler invokes with an OIDC token. Every step selects by a strict age cutoff, so a sweep is
idempotent: a second sweep in a row finds nothing left to do.
"""

import asyncio
import logging
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

from sqlalchemy import delete, or_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import AuditJob, RefreshToken, TransactionBatchEvaluation, User
from app.models.audit_job import AuditFileFormat
from app.schemas.maintenance import MaintenanceSweepResponse
from app.services.storage_service import (
    LocalStorageProvider,
    StorageProvider,
    batch_key,
    is_storage_key,
    upload_key,
)

logger = logging.getLogger(__name__)

AUDIT_RECOVERY_MESSAGE = "Audit job timed out and was marked failed by system recovery."
BATCH_RECOVERY_MESSAGE = "Batch evaluation timed out and was marked failed by system recovery."
# An upload's staging file lives for the length of one write; an hour-old one was abandoned.
PART_FILE_MAX_AGE = timedelta(hours=1)
_PART_SUFFIX = ".part"


async def run_maintenance_sweep(
    session: AsyncSession,
    storage: StorageProvider,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> MaintenanceSweepResponse:
    """Run every maintenance step once and report what each one changed.

    Each database step commits on its own, and a file is deleted only after the row that
    referred to it is committed. A file that cannot be deleted is logged, never raised.
    """
    now = now or datetime.now(UTC)
    recovered_audit_jobs = await _recover_stranded_audit_jobs(
        session,
        storage,
        cutoff=now - timedelta(minutes=settings.STALE_AUDIT_JOB_TIMEOUT_MINUTES),
        now=now,
    )
    recovered_batches = await _recover_stranded_batches(
        session,
        storage,
        cutoff=now - timedelta(minutes=settings.STALE_BATCH_EVALUATION_TIMEOUT_MINUTES),
        now=now,
    )
    # Before the token step, so a deleted demo user's tokens go with it (ON DELETE CASCADE)
    # and are not counted as pruned tokens.
    deleted_demo_users = await _delete_expired_demo_users(
        session, cutoff=now - timedelta(hours=settings.DEMO_USER_RETENTION_HOURS)
    )
    deleted_refresh_tokens = await _delete_stale_refresh_tokens(
        session, cutoff=now - timedelta(days=settings.REFRESH_TOKEN_RETENTION_DAYS)
    )
    deleted_local_files = await sweep_local_storage(
        storage, now=now, retention=timedelta(hours=settings.LOCAL_STORAGE_RETENTION_HOURS)
    )
    counters = {
        "recovered_audit_jobs": recovered_audit_jobs,
        "recovered_batch_evaluations": recovered_batches,
        "deleted_demo_users": deleted_demo_users,
        "deleted_refresh_tokens": deleted_refresh_tokens,
        "deleted_local_files": deleted_local_files,
    }
    # Cloud Scheduler does not record response bodies: this line is the sweep's only trace.
    logger.info(
        "Maintenance sweep completed: %s",
        " ".join(f"{name}={count}" for name, count in counters.items()),
        extra={"event": "maintenance_sweep_completed", **counters},
    )
    return MaintenanceSweepResponse(**counters, executed_at=datetime.now(UTC))


async def _recover_stranded_audit_jobs(
    session: AsyncSession, storage: StorageProvider, *, cutoff: datetime, now: datetime
) -> int:
    rows = (
        await session.execute(
            update(AuditJob)
            .where(AuditJob.status.in_(("PENDING", "PROCESSING")), AuditJob.updated_at < cutoff)
            .values(status="FAILED", error_message=AUDIT_RECOVERY_MESSAGE, completed_at=now)
            .returning(AuditJob.id, AuditJob.file_format)
            .execution_options(synchronize_session=False)
        )
    ).all()
    await session.commit()
    await _delete_files(
        storage, [upload_key(job_id, cast(AuditFileFormat, fmt)) for job_id, fmt in rows]
    )
    if rows:
        logger.warning("Maintenance sweep recovered %d stranded audit job(s)", len(rows))
    return len(rows)


async def _recover_stranded_batches(
    session: AsyncSession, storage: StorageProvider, *, cutoff: datetime, now: datetime
) -> int:
    # RETURNING shows the cleared `storage_key`, but a payload is always stored under
    # `batch_key(id)` (create_batch_evaluation), so the id is enough to delete it.
    rows = (
        await session.execute(
            update(TransactionBatchEvaluation)
            .where(
                TransactionBatchEvaluation.status.in_(("QUEUED", "RUNNING")),
                TransactionBatchEvaluation.updated_at < cutoff,
            )
            .values(
                status="FAILED",
                error_message=BATCH_RECOVERY_MESSAGE,
                storage_key=None,
                completed_at=now,
            )
            .returning(TransactionBatchEvaluation.id)
            .execution_options(synchronize_session=False)
        )
    ).all()
    await session.commit()
    await _delete_files(storage, [batch_key(batch_id) for (batch_id,) in rows])
    if rows:
        logger.warning("Maintenance sweep recovered %d stranded batch evaluation(s)", len(rows))
    return len(rows)


async def _delete_expired_demo_users(session: AsyncSession, *, cutoff: datetime) -> int:
    # Their refresh tokens, audit jobs (and anomalies) and batches (and flagged transactions)
    # go too, by ON DELETE CASCADE. Shared samples belong to no user and are never matched.
    deleted = (
        await session.execute(
            delete(User)
            .where(User.is_demo.is_(True), User.created_at < cutoff)
            .returning(User.id)
            .execution_options(synchronize_session=False)
        )
    ).all()
    await session.commit()
    return len(deleted)


async def _delete_stale_refresh_tokens(session: AsyncSession, *, cutoff: datetime) -> int:
    deleted = (
        await session.execute(
            delete(RefreshToken)
            .where(or_(RefreshToken.expires_at < cutoff, RefreshToken.revoked_at < cutoff))
            .returning(RefreshToken.id)
            .execution_options(synchronize_session=False)
        )
    ).all()
    await session.commit()
    return len(deleted)


async def _delete_files(storage: StorageProvider, keys: list[str]) -> None:
    for key in keys:
        try:
            await storage.delete(key)
        except OSError:
            logger.warning("Maintenance sweep could not delete %s", key, exc_info=True)


async def sweep_local_storage(
    storage: StorageProvider, *, now: datetime, retention: timedelta
) -> int:
    """Delete abandoned staging files and expired artifacts; the number of files deleted.

    Only `LocalStorageProvider` is swept (GCS objects expire through the bucket's lifecycle
    rule). Only the app's own files are candidates: `*.part` staging files older than one
    hour, and upload, export and batch keys older than `retention`. Ages come from the file's
    modification time, so a sweep is safe beside another instance's writes.
    """
    if not isinstance(storage, LocalStorageProvider):
        return 0
    return await asyncio.to_thread(
        _sweep_directory,
        storage.base_dir,
        part_cutoff=(now - PART_FILE_MAX_AGE).timestamp(),
        artifact_cutoff=(now - retention).timestamp(),
    )


def _sweep_directory(base_dir: Path, *, part_cutoff: float, artifact_cutoff: float) -> int:
    try:
        entries = list(os.scandir(base_dir))
    except FileNotFoundError:
        return 0
    deleted = 0
    for entry in entries:
        if entry.name.endswith(_PART_SUFFIX):
            cutoff = part_cutoff
        elif is_storage_key(entry.name):
            cutoff = artifact_cutoff
        else:
            continue
        try:
            if not entry.is_file(follow_symlinks=False):
                continue
            if entry.stat(follow_symlinks=False).st_mtime >= cutoff:
                continue
            os.unlink(entry.path)
        except FileNotFoundError:
            continue  # Deleted meanwhile (by the worker, or by another instance's sweep).
        except OSError:
            logger.warning("Maintenance sweep could not delete %s", entry.path, exc_info=True)
            continue
        deleted += 1
    return deleted
