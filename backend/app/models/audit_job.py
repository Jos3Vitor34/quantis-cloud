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

from app.models.base import Base, TimestampMixin, sql_in

AuditFileFormat = Literal["CSV", "XLSX"]
AuditJobStatus = Literal["PENDING", "PROCESSING", "COMPLETED", "FAILED"]
# What the `row_index` of a job's findings counts: data rows from 1 (jobs from before 0007), or the
# rows of the sheet as Excel numbers them.
AuditRowIndexBasis = Literal["DATA_ROW", "PHYSICAL"]


class AuditJob(TimestampMixin, Base):
    """An uploaded spreadsheet's audit (or a shared, read-only demo sample: `is_sample`)."""

    __tablename__ = "audit_jobs"
    # Names below are the `constraint_name` part of the ck_%(table_name)s_... convention.
    __table_args__ = (
        CheckConstraint(sql_in("file_format", get_args(AuditFileFormat)), name="file_format"),
        CheckConstraint(sql_in("status", get_args(AuditJobStatus)), name="status"),
        CheckConstraint(
            sql_in("row_index_basis", get_args(AuditRowIndexBasis)), name="row_index_basis"
        ),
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
    # Caller-supplied partial-duplicate keys, kept on the row so the worker needs only the job
    # id. `none_as_null`: an absent list is SQL NULL, not the JSON value `null`.
    key_columns: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True), default=None)
    row_count: Mapped[int | None] = mapped_column(Integer, default=None)
    column_count: Mapped[int | None] = mapped_column(Integer, default=None)
    anomaly_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    # Internal. The default stays the old numbering: only what writes the findings knows better.
    row_index_basis: Mapped[str] = mapped_column(
        String(16), default="DATA_ROW", server_default=text("'DATA_ROW'")
    )
    metadata_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, default=None)
    error_message: Mapped[str | None] = mapped_column(Text, default=None)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    # Feature 003. The cached ExecutiveReportResponse, (re)written on generation; deferred on
    # the list, status and report queries, which never show it.
    executive_report: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True, default=None
    )
    # The same report in Portuguese. Loaded only by the query that asks for it: it is not in the
    # workbook, so writing it changes neither column below.
    executive_report_pt_br: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True, default=None, deferred=True
    )
    executive_report_generated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    # Storage key of the cached highlighted workbook (`{job_id}.export.xlsx`).
    export_storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True, default=None)


# Tenant-scoped listing (GET /api/v1/audits): newest first per user.
Index("ix_audit_jobs_user_created_at", AuditJob.user_id, AuditJob.created_at.desc())
