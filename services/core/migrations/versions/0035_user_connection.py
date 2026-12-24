"""each person's own provider account, connected by OAuth (ADR-0074)

Revision ID: 0035
Revises: 0034
Create Date: 2026-11-08 19:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_connection",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("app_user.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("provider", sa.String(30), primary_key=True),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("state", sa.String(80), nullable=True),
        sa.Column("verifier_sealed", sa.LargeBinary(), nullable=True),
        sa.Column("client_id", sa.String(300), nullable=False),
        sa.Column("token_endpoint", sa.String(500), nullable=False),
        sa.Column("access_sealed", sa.LargeBinary(), nullable=True),
        sa.Column("refresh_sealed", sa.LargeBinary(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("account_label", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_user_connection_state", "user_connection", ["state"])


def downgrade() -> None:
    op.drop_index("ix_user_connection_state", table_name="user_connection")
    op.drop_table("user_connection")
