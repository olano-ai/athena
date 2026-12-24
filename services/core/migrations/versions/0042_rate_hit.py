"""request limits shared by every container: one row per allowed request (ADR-0018)

Revision ID: 0042
Revises: 0041
Create Date: 2026-11-09 08:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0042"
down_revision: str | None = "0041"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # No tenant data: a bucket names an API key, a client link or a visitor's address.
    op.create_table(
        "rate_hit",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("bucket", sa.String(200), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_rate_hit_bucket_at", "rate_hit", ["bucket", "at"])


def downgrade() -> None:
    op.drop_index("ix_rate_hit_bucket_at", table_name="rate_hit")
    op.drop_table("rate_hit")
