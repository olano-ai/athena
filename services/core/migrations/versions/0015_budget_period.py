"""budget period fits a campaign id

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-07 21:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "budget", "period", type_=sa.String(40), existing_type=sa.String(20), existing_nullable=False
    )


def downgrade() -> None:
    op.alter_column(
        "budget", "period", type_=sa.String(20), existing_type=sa.String(40), existing_nullable=False
    )
