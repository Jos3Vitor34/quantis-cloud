"""add the Portuguese executive report of a job and the language of a batch's prose

Expand-only: the revision that is live while this runs neither reads nor writes the columns, and
what it inserts is written in English.

Revision ID: 0008_ai_language
Revises: 0007_row_index_basis
Create Date: 2026-12-24 20:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008_ai_language"
down_revision: str | None = "0007_row_index_basis"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "audit_jobs",
        sa.Column(
            "executive_report_pt_br",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
    )
    op.add_column(
        "transaction_batch_evaluations",
        sa.Column(
            "language",
            sa.String(length=8),
            server_default=sa.text("'en'"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_transaction_batch_evaluations_language"),
        "transaction_batch_evaluations",
        "language IN ('en', 'pt-BR')",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_transaction_batch_evaluations_language"),
        "transaction_batch_evaluations",
        type_="check",
    )
    op.drop_column("transaction_batch_evaluations", "language")
    op.drop_column("audit_jobs", "executive_report_pt_br")
