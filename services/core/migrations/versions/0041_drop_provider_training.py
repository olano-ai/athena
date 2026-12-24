"""drop the per-client provider training switch (ADR-0077 supersedes ADR-0059's switch)

Revision ID: 0041
Revises: 0040
Create Date: 2026-11-09 07:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0041"
down_revision: str | None = "0040"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_workspace_provider_training", "workspace", type_="check")
    op.drop_column("workspace", "provider_training")


def downgrade() -> None:
    op.add_column(
        "workspace",
        sa.Column("provider_training", sa.String(12), nullable=False, server_default="allowed"),
    )
    op.create_check_constraint(
        "ck_workspace_provider_training", "workspace", "provider_training IN ('allowed', 'forbidden')"
    )
