"""whether providers may train on a client's material (ADR-0059)

Revision ID: 0031
Revises: 0030
Create Date: 2026-11-08 16:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "workspace",
        sa.Column("provider_training", sa.String(12), nullable=False, server_default="allowed"),
    )
    op.create_check_constraint(
        "ck_workspace_provider_training", "workspace", "provider_training IN ('allowed', 'forbidden')"
    )


def downgrade() -> None:
    op.drop_constraint("ck_workspace_provider_training", "workspace", type_="check")
    op.drop_column("workspace", "provider_training")
