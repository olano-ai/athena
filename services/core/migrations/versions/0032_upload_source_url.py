"""where an imported photo came from (ADR-0069)

Revision ID: 0032
Revises: 0031
Create Date: 2026-11-08 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("upload", sa.Column("source_url", sa.String(2000), nullable=True))


def downgrade() -> None:
    op.drop_column("upload", "source_url")
