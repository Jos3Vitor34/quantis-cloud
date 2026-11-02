import uuid
from datetime import datetime
from typing import Any, Literal, get_args

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    false,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

AuditFileFormat = Literal["CSV", "XLSX"]
AuditJobStatus = Literal["PENDING", "PROCESSING", "COMPLETED", "FAILED"]


def sql_in(column: str, values: tuple[str, ...]) -> str:
    """CHECK body restricting a VARCHAR column to a closed set of literals."""
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


class AuditJob(TimestampMixin, Base):
    """An uploaded spreadsheet's audit (or a shared, read-only demo sample: `is_sample`)."""

    __tablename__ = "audit_jobs"
    # Names below are the `constraint_name` part of the ck_%(table_name)s_... convention.
    __table_args__ = (
        CheckConstraint(sql_in("file_format", get_args(AuditFileFormat)), name="file_format"),
        CheckConstraint(sql_in("status", get_args(AuditJobStatus)), name="status"),
        CheckConstraint("file_size_bytes > 0", name="file_size_bytes_positive"),
        CheckConstraint("row_count >= 0", name="row_count_non_negative"),
        CheckConstraint("column_count >= 0", name="column_count_non_negative"),
        CheckConstraint("anomaly_count >= 0", name="anomaly_count_non_negative"),
        # Uploaded jobs belong to a user; shared samples belong to nobody (domain invariant).
        CheckConstraint(
            "(is_sample AND user_id IS NULL) OR (NOT is_sample AND user_id IS NOT NULL)",
            name="sample_ownership",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, default=None
    )
    is_sample: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), index=True
    )
    filename: Mapped[str] = mapped_column(String(255))
    file_format: Mapped[str] = mapped_column(String(16))
    file_size_bytes: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(
        String(32), default="PENDING", server_default=text("'PENDING'"), index=True
    )
    row_count: Mapped[int | None] = mapped_column(Integer, default=None)
    column_count: Mapped[int | None] = mapped_column(Integer, default=None)
    anomaly_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    metadata_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, default=None)
    error_message: Mapped[str | None] = mapped_column(Text, default=None)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


# Tenant-scoped listing (GET /api/v1/audits): newest first per user.
Index("ix_audit_jobs_user_created_at", AuditJob.user_id, AuditJob.created_at.desc())
