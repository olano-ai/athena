"""always-on campaigns: a mode per campaign and one run per month (ADR-0029)

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-07 23:40:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "campaign", sa.Column("mode", sa.String(20), nullable=False, server_default=sa.text("'campaign'"))
    )
    op.create_table(
        "campaign_month",
        sa.Column("campaign_id", sa.Uuid(), sa.ForeignKey("campaign.id"), primary_key=True),
        sa.Column("month", sa.String(7), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("pipeline_run.id"), nullable=False),
        sa.Column("started_by", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("campaign_month")
    op.drop_column("campaign", "mode")
