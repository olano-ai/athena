"""staff assigned to the clients they work on (ADR-0032, ADR-0019)

Revision ID: 0029
Revises: 0028
Create Date: 2026-11-08 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "staff_assignment",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("app_user.id", ondelete="CASCADE"), primary_key=True),
        sa.Column(
            "workspace_id", sa.Uuid(), sa.ForeignKey("workspace.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("created_by", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    visible = "EXISTS (SELECT 1 FROM workspace w WHERE w.id = staff_assignment.workspace_id)"
    op.execute("ALTER TABLE staff_assignment ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE staff_assignment FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_isolation ON staff_assignment USING ({visible}) WITH CHECK ({visible})")


def downgrade() -> None:
    op.drop_table("staff_assignment")
