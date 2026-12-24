"""campaign planning run

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-07 18:20:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("campaign", sa.Column("run_id", sa.Uuid(), nullable=True))
    op.create_foreign_key("campaign_run_id_fkey", "campaign", "pipeline_run", ["run_id"], ["id"])


def downgrade() -> None:
    op.drop_constraint("campaign_run_id_fkey", "campaign", type_="foreignkey")
    op.drop_column("campaign", "run_id")
