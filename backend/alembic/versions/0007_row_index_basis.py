"""add the row numbering of a job's findings: the data row (old) or the row of the sheet

Expand-only: the revision that is live while this runs inserts without the new column, and its
findings do have the old numbering.

Revision ID: 0007_row_index_basis
Revises: 0006_session_security
Create Date: 2026-12-24 17:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_row_index_basis"
down_revision: str | None = "0006_session_security"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "audit_jobs",
        sa.Column(
            "row_index_basis",
            sa.String(length=16),
            server_default=sa.text("'DATA_ROW'"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_audit_jobs_row_index_basis"),
        "audit_jobs",
        "row_index_basis IN ('DATA_ROW', 'PHYSICAL')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_audit_jobs_row_index_basis"), "audit_jobs", type_="check")
    op.drop_column("audit_jobs", "row_index_basis")
