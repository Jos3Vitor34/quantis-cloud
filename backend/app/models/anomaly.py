import uuid
from typing import Any, Literal, get_args

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.audit_job import sql_in
from app.models.base import Base, CreatedAtMixin

AnomalyType = Literal[
    "BENFORD_VIOLATION",
    "OUTLIER_IQR",
    "OUTLIER_MODIFIED_ZSCORE",
    "DUPLICATE_EXACT",
    "DUPLICATE_PARTIAL",
    "FORMULA_INJECTION",
    "MISSING_VALUE",
]
AnomalySeverity = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]


class Anomaly(CreatedAtMixin, Base):
    """One deterministic finding of an audit; at most MAX_PERSISTED_ANOMALIES_PER_JOB per job."""

    __tablename__ = "anomalies"
    __table_args__ = (
        CheckConstraint(sql_in("anomaly_type", get_args(AnomalyType)), name="anomaly_type"),
        CheckConstraint(sql_in("severity", get_args(AnomalySeverity)), name="severity"),
        CheckConstraint("row_index >= 1", name="row_index_positive"),  # 1-based data rows
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    audit_job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("audit_jobs.id", ondelete="CASCADE"), index=True
    )
    anomaly_type: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(16))
    row_index: Mapped[int | None] = mapped_column(Integer, default=None)
    column_name: Mapped[str | None] = mapped_column(String(255), default=None)
    # Stored formula-neutralized: never starts with an unescaped =, +, - or @.
    observed_value: Mapped[str] = mapped_column(Text)
    expected_or_threshold: Mapped[str] = mapped_column(Text)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB, default=None)


# Filtered report queries (GET /api/v1/audits/{job_id}/report?anomaly_type=&severity=).
Index(
    "ix_anomalies_job_type_severity",
    Anomaly.audit_job_id,
    Anomaly.anomaly_type,
    Anomaly.severity,
)
