"""add executive report and export fields to audit jobs

Revision ID: 0003_exec_report_export
Revises: 0002
Create Date: 2026-11-06 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_exec_report_export"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "audit_jobs",
        sa.Column("executive_report", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "audit_jobs",
        sa.Column("executive_report_generated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "audit_jobs",
        sa.Column("export_storage_key", sa.String(length=512), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("audit_jobs", "export_storage_key")
    op.drop_column("audit_jobs", "executive_report_generated_at")
    op.drop_column("audit_jobs", "executive_report")
