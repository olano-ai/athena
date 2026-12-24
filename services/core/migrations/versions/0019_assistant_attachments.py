"""assistant attachments; assistant messages ordered by the moment they are written

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-07 23:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # now() is the transaction's start, so a question and its answer written in one transaction tied;
    # clock_timestamp() is the moment each row is written.
    op.alter_column("assistant_message", "created_at", server_default=sa.text("clock_timestamp()"))
    op.add_column("assistant_message", sa.Column("attachments", postgresql.JSONB()))
    op.create_table(
        "assistant_attachment",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("app_user.id"), nullable=False),
        sa.Column("blob_sha256", sa.LargeBinary(), sa.ForeignKey("blob.sha256"), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("mime", sa.String(120), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("text", sa.Text()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
    )
    op.create_index("ix_assistant_attachment_user", "assistant_attachment", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_assistant_attachment_user", table_name="assistant_attachment")
    op.drop_table("assistant_attachment")
    op.drop_column("assistant_message", "attachments")
    op.alter_column("assistant_message", "created_at", server_default=sa.text("now()"))
