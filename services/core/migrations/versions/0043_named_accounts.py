"""named accounts: a password per person, invite and reset links, no shared account (ADR-0080)

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-24 08:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0043"
down_revision: str | None = "0042"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("app_user", sa.Column("password_hash", sa.Text(), nullable=True))
    op.create_table(
        "account_link",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("app_user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("purpose", sa.String(10), nullable=False),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_account_link_user_id", "account_link", ["user_id"])
    # The development-stage shared account (ADR-0045) is retired: its sessions end, and the row goes
    # unless older records still point at it, in which case it stays, switched off, for the history.
    op.execute(
        """
        DELETE FROM staff_session WHERE user_id IN (SELECT id FROM app_user WHERE username = 'odysseus');
        DO $$
        BEGIN
            DELETE FROM app_user WHERE username = 'odysseus';
        EXCEPTION WHEN foreign_key_violation THEN
            UPDATE app_user SET is_active = false WHERE username = 'odysseus';
        END $$;
        """
    )


def downgrade() -> None:
    op.drop_index("ix_account_link_user_id", table_name="account_link")
    op.drop_table("account_link")
    op.drop_column("app_user", "password_hash")
