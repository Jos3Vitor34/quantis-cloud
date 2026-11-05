"""create audit jobs and anomalies

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-02 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "audit_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("is_sample", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("file_format", sa.String(length=16), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'PENDING'"), nullable=False
        ),
        sa.Column("key_columns", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=True),
        sa.Column("column_count", sa.Integer(), nullable=True),
        sa.Column("anomaly_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("metadata_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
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
            "file_format IN ('CSV', 'XLSX')", name=op.f("ck_audit_jobs_file_format")
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED')",
            name=op.f("ck_audit_jobs_status"),
        ),
        sa.CheckConstraint(
            "file_size_bytes > 0", name=op.f("ck_audit_jobs_file_size_bytes_positive")
        ),
        sa.CheckConstraint("row_count >= 0", name=op.f("ck_audit_jobs_row_count_non_negative")),
        sa.CheckConstraint(
            "column_count >= 0", name=op.f("ck_audit_jobs_column_count_non_negative")
        ),
        sa.CheckConstraint(
            "anomaly_count >= 0", name=op.f("ck_audit_jobs_anomaly_count_non_negative")
        ),
        sa.CheckConstraint(
            "(is_sample AND user_id IS NULL) OR (NOT is_sample AND user_id IS NOT NULL)",
            name=op.f("ck_audit_jobs_sample_ownership"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_audit_jobs_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_jobs")),
    )
    op.create_index(op.f("ix_audit_jobs_user_id"), "audit_jobs", ["user_id"], unique=False)
    op.create_index(op.f("ix_audit_jobs_is_sample"), "audit_jobs", ["is_sample"], unique=False)
    op.create_index(op.f("ix_audit_jobs_status"), "audit_jobs", ["status"], unique=False)
    op.create_index(
        "ix_audit_jobs_user_created_at",
        "audit_jobs",
        ["user_id", sa.literal_column("created_at DESC")],
        unique=False,
    )

    op.create_table(
        "anomalies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("audit_job_id", sa.Uuid(), nullable=False),
        sa.Column("anomaly_type", sa.String(length=32), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("row_index", sa.Integer(), nullable=True),
        sa.Column("column_name", sa.String(length=255), nullable=True),
        sa.Column("observed_value", sa.Text(), nullable=False),
        sa.Column("expected_or_threshold", sa.Text(), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "anomaly_type IN ('BENFORD_VIOLATION', 'OUTLIER_IQR', 'OUTLIER_MODIFIED_ZSCORE', "
            "'DUPLICATE_EXACT', 'DUPLICATE_PARTIAL', 'FORMULA_INJECTION', 'MISSING_VALUE')",
            name=op.f("ck_anomalies_anomaly_type"),
        ),
        sa.CheckConstraint(
            "severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name=op.f("ck_anomalies_severity"),
        ),
        sa.CheckConstraint("row_index >= 1", name=op.f("ck_anomalies_row_index_positive")),
        sa.ForeignKeyConstraint(
            ["audit_job_id"],
            ["audit_jobs.id"],
            name=op.f("fk_anomalies_audit_job_id_audit_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_anomalies")),
    )
    op.create_index(op.f("ix_anomalies_audit_job_id"), "anomalies", ["audit_job_id"], unique=False)
    op.create_index(
        "ix_anomalies_job_type_severity",
        "anomalies",
        ["audit_job_id", "anomaly_type", "severity"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_anomalies_job_type_severity", table_name="anomalies")
    op.drop_index(op.f("ix_anomalies_audit_job_id"), table_name="anomalies")
    op.drop_table("anomalies")
    op.drop_index("ix_audit_jobs_user_created_at", table_name="audit_jobs")
    op.drop_index(op.f("ix_audit_jobs_status"), table_name="audit_jobs")
    op.drop_index(op.f("ix_audit_jobs_is_sample"), table_name="audit_jobs")
    op.drop_index(op.f("ix_audit_jobs_user_id"), table_name="audit_jobs")
    op.drop_table("audit_jobs")
