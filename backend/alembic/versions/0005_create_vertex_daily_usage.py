"""create the daily count of Vertex AI attempts

Expand-only: the revision that is live while this runs does not know the table.

Revision ID: 0005_vertex_daily_usage
Revises: 0004_tx_batch_evaluations
Create Date: 2026-12-22 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_vertex_daily_usage"
down_revision: str | None = "0004_tx_batch_evaluations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "vertex_daily_usage",
        sa.Column("usage_date", sa.Date(), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "attempts >= 0", name=op.f("ck_vertex_daily_usage_attempts_non_negative")
        ),
        sa.PrimaryKeyConstraint("usage_date", name=op.f("pk_vertex_daily_usage")),
    )


def downgrade() -> None:
    op.drop_table("vertex_daily_usage")
