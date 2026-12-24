"""the assistant's reply choices, and what each person told the companion (ADR-0073)

Revision ID: 0034
Revises: 0033
Create Date: 2026-11-08 18:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("assistant_message", sa.Column("choices", JSONB(), nullable=True))
    op.create_table(
        "assistant_preference",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("app_user.id"), nullable=False),
        sa.Column("key", sa.String(120), nullable=False),
        sa.Column("client_id", UUID(as_uuid=True), nullable=True),
        sa.Column("snooze_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("never", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_assistant_preference_user", "assistant_preference", ["user_id", "key"])


def downgrade() -> None:
    op.drop_index("ix_assistant_preference_user", table_name="assistant_preference")
    op.drop_table("assistant_preference")
    op.drop_column("assistant_message", "choices")
