"""Audit job lifecycle: creating jobs from uploads (US1); processing and queries follow."""

import uuid

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import AuditJob, User
from app.services.file_validator import max_upload_bytes, validate_uploaded_spreadsheet
from app.services.storage_service import StorageProvider, upload_key


async def create_audit_job(
    session: AsyncSession,
    *,
    user: User,
    upload: UploadFile,
    storage: StorageProvider,
    settings: Settings,
) -> AuditJob:
    """Validate the upload against the user's tier, store it, and record a PENDING job.

    Raises 413 `AUDIT_FILE_TOO_LARGE` or 422 `AUDIT_FILE_INVALID` before anything is stored.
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
