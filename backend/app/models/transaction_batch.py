import uuid
from datetime import datetime
from typing import Literal, get_args

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    false,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.anomaly import AnomalySeverity
from app.models.base import Base, CreatedAtMixin, ProseLanguage, TimestampMixin, sql_in

BatchEvaluationStatus = Literal["QUEUED", "RUNNING", "COMPLETED", "FAILED"]
BatchEvaluationMode = Literal["INTELLIGENT", "DETERMINISTIC_FALLBACK"]
BatchRiskTier = Literal["LOW", "MODERATE", "ELEVATED", "CRITICAL"]
TransactionAnomalyCategory = Literal[
    "AMOUNT_OUTLIER",
    "DUPLICATE_TRANSACTION",
    "ROUND_NUMBER_SPIKE",
    "THRESHOLD_SPLITTING",
    "SUSPICIOUS_DESCRIPTION_OR_INJECTION",
]


class TransactionBatchEvaluation(TimestampMixin, Base):
    """A submitted batch of financial transactions and its risk assessment.

    `is_sample` marks a shared, read-only demo sample, which belongs to no user.
    """

    __tablename__ = "transaction_batch_evaluations"
    # Names below are the `constraint_name` part of the ck_%(table_name)s_... convention. They
    # are kept short: with this table name, PostgreSQL's 63-byte identifier limit leaves 30.
    __table_args__ = (
        CheckConstraint(sql_in("status", get_args(BatchEvaluationStatus)), name="status"),
        CheckConstraint(
            sql_in("evaluation_mode", get_args(BatchEvaluationMode)), name="evaluation_mode"
        ),
        CheckConstraint(sql_in("risk_tier", get_args(BatchRiskTier)), name="risk_tier"),
        CheckConstraint(
            "total_transactions >= 1 AND total_transactions <= 1000",
            name="total_transactions_bounds",
        ),
        CheckConstraint("total_monetary_volume >= 0.0", name="monetary_volume_non_negative"),
        CheckConstraint("total_anomalous_exposure >= 0.0", name="exposure_non_negative"),
        CheckConstraint(
            "batch_risk_score >= 0.0 AND batch_risk_score <= 100.0",
            name="batch_risk_score_bounds",
        ),
        CheckConstraint("anomaly_count >= 0", name="anomaly_count_non_negative"),
        CheckConstraint(sql_in("language", get_args(ProseLanguage)), name="language"),
        # Submitted batches belong to a user; shared samples belong to nobody.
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
    batch_name: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(
        String(32), default="COMPLETED", server_default=text("'COMPLETED'"), index=True
    )
    evaluation_mode: Mapped[str] = mapped_column(
        String(32),
        default="DETERMINISTIC_FALLBACK",
        server_default=text("'DETERMINISTIC_FALLBACK'"),
    )
    is_fallback: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    model_name: Mapped[str] = mapped_column(
        String(128),
        default="deterministic-fallback-v1",
        server_default=text("'deterministic-fallback-v1'"),
    )
    currency: Mapped[str] = mapped_column(String(8), default="USD", server_default=text("'USD'"))
    total_transactions: Mapped[int] = mapped_column(Integer)
    # Both sums are over abs(amount), rounded to 2 decimal places by the service.
    total_monetary_volume: Mapped[float] = mapped_column(
        Float, default=0.0, server_default=text("0.0")
    )
    total_anomalous_exposure: Mapped[float] = mapped_column(
        Float, default=0.0, server_default=text("0.0")
    )
    batch_risk_score: Mapped[float] = mapped_column(Float, default=0.0, server_default=text("0.0"))
    risk_tier: Mapped[str] = mapped_column(String(32), default="LOW", server_default=text("'LOW'"))
    anomaly_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    summary_narrative: Mapped[str] = mapped_column(Text, default="", server_default=text("''"))
    # Of the narrative and the model's explanations; what the rules engine writes is English.
    language: Mapped[str] = mapped_column(String(8), default="en", server_default=text("'en'"))
    # `{batch_id}.batch.json`: the raw transactions of a queued batch, until it is evaluated.
    storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True, default=None)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )

    # Async code must load this eagerly (`selectinload`). Unloaded children of a deleted batch
    # are left to ON DELETE CASCADE.
    anomalies: Mapped[list["FlaggedTransactionAnomaly"]] = relationship(
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="FlaggedTransactionAnomaly.row_index",
    )


class FlaggedTransactionAnomaly(CreatedAtMixin, Base):
    """One anomalous transaction of an evaluated batch."""

    __tablename__ = "flagged_transaction_anomalies"
    __table_args__ = (
        CheckConstraint(
            sql_in("anomaly_category", get_args(TransactionAnomalyCategory)),
            name="anomaly_category",
        ),
        CheckConstraint(sql_in("severity", get_args(AnomalySeverity)), name="severity"),
        CheckConstraint(
            "confidence_score >= 0.0 AND confidence_score <= 1.0",
            name="confidence_score_bounds",
        ),
        CheckConstraint("row_index >= 1", name="row_index_positive"),  # 1-based batch position
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    batch_evaluation_id: Mapped[uuid.UUID] = mapped_column(
        # Named explicitly: the fk_ convention would give an 82-character identifier.
        ForeignKey(
            "transaction_batch_evaluations.id",
            ondelete="CASCADE",
            name="fk_flagged_tx_anomalies_batch_evaluation_id",
        ),
        index=True,
    )
    # Stored formula-neutralized, like `counterparty`.
    transaction_id: Mapped[str] = mapped_column(String(128))
    row_index: Mapped[int] = mapped_column(Integer)
    anomaly_category: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(16))
    confidence_score: Mapped[float] = mapped_column(Float)
    amount: Mapped[float] = mapped_column(Float)
    counterparty: Mapped[str] = mapped_column(String(255))
    transaction_timestamp: Mapped[str] = mapped_column(String(64))
    audit_flags: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    explanation: Mapped[str] = mapped_column(Text)


# Tenant-scoped listing (GET /api/v1/batches): newest first per user.
Index(
    "ix_batch_evaluations_user_created_at",
    TransactionBatchEvaluation.user_id,
    TransactionBatchEvaluation.created_at.desc(),
)
# A batch's findings by severity, then by position in the batch.
Index(
    "ix_flagged_tx_batch_severity",
    FlaggedTransactionAnomaly.batch_evaluation_id,
    FlaggedTransactionAnomaly.severity,
    FlaggedTransactionAnomaly.row_index,
)
