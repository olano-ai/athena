"""a campaign can override what the client reviews (ADR-0042)

Revision ID: 0037
Revises: 0036
Create Date: 2026-11-08 23:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0037"
down_revision: str | None = "0036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("campaign", sa.Column("client_review", sa.String(20), nullable=True))


def downgrade() -> None:
    op.drop_column("campaign", "client_review")
