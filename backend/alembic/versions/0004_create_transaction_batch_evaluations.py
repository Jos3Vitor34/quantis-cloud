"""create transaction batch evaluations and flagged transaction anomalies

Revision ID: 0004_tx_batch_evaluations
Revises: 0003_exec_report_export
Create Date: 2026-11-11 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_tx_batch_evaluations"
down_revision: str | None = "0003_exec_report_export"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BATCHES = "transaction_batch_evaluations"
FLAGGED = "flagged_transaction_anomalies"


def upgrade() -> None:
    op.create_table(
        BATCHES,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("is_sample", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("batch_name", sa.String(length=255), nullable=False),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'COMPLETED'"), nullable=False
        ),
        sa.Column(
            "evaluation_mode",
            sa.String(length=32),
            server_default=sa.text("'DETERMINISTIC_FALLBACK'"),
            nullable=False,
        ),
        sa.Column("is_fallback", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "model_name",
            sa.String(length=128),
            server_default=sa.text("'deterministic-fallback-v1'"),
            nullable=False,
        ),
        sa.Column("currency", sa.String(length=8), server_default=sa.text("'USD'"), nullable=False),
        sa.Column("total_transactions", sa.Integer(), nullable=False),
        sa.Column(
            "total_monetary_volume", sa.Float(), server_default=sa.text("0.0"), nullable=False
        ),
        sa.Column(
            "total_anomalous_exposure", sa.Float(), server_default=sa.text("0.0"), nullable=False
        ),
        sa.Column("batch_risk_score", sa.Float(), server_default=sa.text("0.0"), nullable=False),
        sa.Column(
            "risk_tier", sa.String(length=32), server_default=sa.text("'LOW'"), nullable=False
        ),
        sa.Column("anomaly_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("summary_narrative", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'RUNNING', 'COMPLETED', 'FAILED')",
            name=op.f("ck_transaction_batch_evaluations_status"),
        ),
        sa.CheckConstraint(
            "evaluation_mode IN ('INTELLIGENT', 'DETERMINISTIC_FALLBACK')",
            name=op.f("ck_transaction_batch_evaluations_evaluation_mode"),
        ),
        sa.CheckConstraint(
            "risk_tier IN ('LOW', 'MODERATE', 'ELEVATED', 'CRITICAL')",
            name=op.f("ck_transaction_batch_evaluations_risk_tier"),
        ),
        sa.CheckConstraint(
            "total_transactions >= 1 AND total_transactions <= 1000",
            name=op.f("ck_transaction_batch_evaluations_total_transactions_bounds"),
        ),
        sa.CheckConstraint(
            "total_monetary_volume >= 0.0",
            name=op.f("ck_transaction_batch_evaluations_monetary_volume_non_negative"),
        ),
        sa.CheckConstraint(
            "total_anomalous_exposure >= 0.0",
            name=op.f("ck_transaction_batch_evaluations_exposure_non_negative"),
        ),
        sa.CheckConstraint(
            "batch_risk_score >= 0.0 AND batch_risk_score <= 100.0",
            name=op.f("ck_transaction_batch_evaluations_batch_risk_score_bounds"),
        ),
        sa.CheckConstraint(
            "anomaly_count >= 0",
            name=op.f("ck_transaction_batch_evaluations_anomaly_count_non_negative"),
        ),
        sa.CheckConstraint(
            "(is_sample AND user_id IS NULL) OR (NOT is_sample AND user_id IS NOT NULL)",
            name=op.f("ck_transaction_batch_evaluations_sample_ownership"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_transaction_batch_evaluations_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transaction_batch_evaluations")),
    )
    op.create_index(
        op.f("ix_transaction_batch_evaluations_user_id"), BATCHES, ["user_id"], unique=False
    )
    op.create_index(
        op.f("ix_transaction_batch_evaluations_is_sample"), BATCHES, ["is_sample"], unique=False
    )
    op.create_index(
        op.f("ix_transaction_batch_evaluations_status"), BATCHES, ["status"], unique=False
    )
    op.create_index(
        "ix_batch_evaluations_user_created_at",
        BATCHES,
        ["user_id", sa.literal_column("created_at DESC")],
        unique=False,
    )

    op.create_table(
        FLAGGED,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_evaluation_id", sa.Uuid(), nullable=False),
        sa.Column("transaction_id", sa.String(length=128), nullable=False),
        sa.Column("row_index", sa.Integer(), nullable=False),
        sa.Column("anomaly_category", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("counterparty", sa.String(length=255), nullable=False),
        sa.Column("transaction_timestamp", sa.String(length=64), nullable=False),
        sa.Column(
            "audit_flags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "anomaly_category IN ('AMOUNT_OUTLIER', 'DUPLICATE_TRANSACTION', "
            "'ROUND_NUMBER_SPIKE', 'THRESHOLD_SPLITTING', "
            "'SUSPICIOUS_DESCRIPTION_OR_INJECTION')",
            name=op.f("ck_flagged_transaction_anomalies_anomaly_category"),
        ),
        sa.CheckConstraint(
            "severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name=op.f("ck_flagged_transaction_anomalies_severity"),
        ),
        sa.CheckConstraint(
            "confidence_score >= 0.0 AND confidence_score <= 1.0",
            name=op.f("ck_flagged_transaction_anomalies_confidence_score_bounds"),
        ),
        sa.CheckConstraint(
            "row_index >= 1", name=op.f("ck_flagged_transaction_anomalies_row_index_positive")
        ),
        sa.ForeignKeyConstraint(
            ["batch_evaluation_id"],
            ["transaction_batch_evaluations.id"],
            name="fk_flagged_tx_anomalies_batch_evaluation_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_flagged_transaction_anomalies")),
    )
    op.create_index(
        op.f("ix_flagged_transaction_anomalies_batch_evaluation_id"),
        FLAGGED,
        ["batch_evaluation_id"],
        unique=False,
    )
    op.create_index(
        "ix_flagged_tx_batch_severity",
        FLAGGED,
        ["batch_evaluation_id", "severity", "row_index"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_flagged_tx_batch_severity", table_name=FLAGGED)
    op.drop_index(op.f("ix_flagged_transaction_anomalies_batch_evaluation_id"), table_name=FLAGGED)
    op.drop_table(FLAGGED)
    op.drop_index("ix_batch_evaluations_user_created_at", table_name=BATCHES)
    op.drop_index(op.f("ix_transaction_batch_evaluations_status"), table_name=BATCHES)
    op.drop_index(op.f("ix_transaction_batch_evaluations_is_sample"), table_name=BATCHES)
    op.drop_index(op.f("ix_transaction_batch_evaluations_user_id"), table_name=BATCHES)
    op.drop_table(BATCHES)
