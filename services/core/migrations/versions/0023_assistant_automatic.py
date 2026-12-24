"""assistant messages the panel sent on its own (Auto mode's "carry on" after an applied change)

Revision ID: 0023
Revises: 0022
Create Date: 2026-11-08 01:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "assistant_message",
        sa.Column("automatic", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )


def downgrade() -> None:
    op.drop_column("assistant_message", "automatic")
