"""assistant threads: titles, deletion, and the context each answer used

Revision ID: 0027
Revises: 0026
Create Date: 2026-11-08 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("assistant_thread", sa.Column("title", sa.String(120), nullable=True))
    op.add_column("assistant_thread", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_assistant_thread_user", "assistant_thread", ["user_id", "updated_at"])
    op.add_column("assistant_message", sa.Column("input_tokens", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("assistant_message", "input_tokens")
    op.drop_index("ix_assistant_thread_user", table_name="assistant_thread")
    op.drop_column("assistant_thread", "deleted_at")
    op.drop_column("assistant_thread", "title")
