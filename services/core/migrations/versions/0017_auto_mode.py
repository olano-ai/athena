"""auto mode settings per client (ADR-0034)

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-07 23:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "workspace", sa.Column("auto_gate1", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.add_column(
        "workspace", sa.Column("auto_gate1_hours", sa.Integer(), nullable=False, server_default=sa.text("24"))
    )
    op.add_column(
        "workspace", sa.Column("auto_gate2", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    op.add_column(
        "workspace", sa.Column("auto_regenerate", sa.Boolean(), nullable=False, server_default=sa.false())
    )


def downgrade() -> None:
    for column in ("auto_regenerate", "auto_gate2", "auto_gate1_hours", "auto_gate1"):
        op.drop_column("workspace", column)
