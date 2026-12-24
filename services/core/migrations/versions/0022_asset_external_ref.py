"""reserve asset_external_ref: our asset ids to ad-platform creative ids (ADR-0026)

Nothing writes to it yet. It is reserved now so performance data pulled later (Meta, Google, CSV)
can be joined back to asset → spec → prompt version → model without a data migration.

Revision ID: 0022
Revises: 0021
Create Date: 2026-11-08 07:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "asset_external_ref",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("artifact_id", sa.Uuid(), sa.ForeignKey("artifact.artifact_id"), nullable=False),
        sa.Column("platform", sa.String(40), nullable=False),  # meta | google | tiktok | csv
        sa.Column("external_id", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("platform", "external_id", name="uq_asset_external_ref"),
    )


def downgrade() -> None:
    op.drop_table("asset_external_ref")
