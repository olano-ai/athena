"""a client's publishing connection: Facebook Page and Instagram account, token encrypted (ADR-0043)

Revision ID: 0030
Revises: 0029
Create Date: 2026-11-08 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "channel_connection",
        sa.Column(
            "workspace_id", sa.Uuid(), sa.ForeignKey("workspace.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("provider", sa.String(20), primary_key=True),  # meta
        sa.Column("page_id", sa.String(40), nullable=False),
        sa.Column("ig_user_id", sa.String(40)),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("token_sealed", sa.LargeBinary(), nullable=False),
        sa.Column("token_suffix", sa.String(4), nullable=False),
        sa.Column("created_by", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
    )
    visible = "EXISTS (SELECT 1 FROM workspace w WHERE w.id = channel_connection.workspace_id)"
    op.execute("ALTER TABLE channel_connection ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE channel_connection FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON channel_connection USING ({visible}) WITH CHECK ({visible})"
    )


def downgrade() -> None:
    op.drop_table("channel_connection")
