"""spend attributed to a campaign; studio jobs (images and videos made outside a post, ADR-0058)

Revision ID: 0025
Revises: 0024
Create Date: 2026-11-08 06:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("usage_event", sa.Column("campaign_id", sa.Uuid(), sa.ForeignKey("campaign.id")))
    op.create_index("ix_usage_event_campaign", "usage_event", ["campaign_id"])
    op.create_table(
        "studio_job",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("app_user.id"), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("model_ref", sa.String(120), nullable=False),
        sa.Column("params", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspace.id")),
        sa.Column("campaign_id", sa.Uuid(), sa.ForeignKey("campaign.id")),
        sa.Column("request_id", sa.String(200)),
        sa.Column("status_url", sa.Text()),
        sa.Column("result_id", sa.Uuid(), sa.ForeignKey("assistant_attachment.id")),
        sa.Column("estimate_usd_micros", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("cost_usd_micros", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("error", sa.Text()),
        sa.Column("created_by", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_studio_job_user", "studio_job", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_studio_job_user", table_name="studio_job")
    op.drop_table("studio_job")
    op.drop_index("ix_usage_event_campaign", table_name="usage_event")
    op.drop_column("usage_event", "campaign_id")
