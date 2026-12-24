"""run engine: step leases and the Procrastinate job queue

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-07

Procrastinate's schema is applied from the pinned package version. When Procrastinate is upgraded,
add a migration that runs the package's own migration files for the versions crossed.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from procrastinate.schema import SchemaManager

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "step_run",
        sa.Column("queued_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.add_column("step_run", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("step_run", sa.Column("claimed_by", sa.String(length=120), nullable=True))
    op.create_index("ix_step_run_status_heartbeat", "step_run", ["status", "heartbeat_at"])
    op.create_index("ix_step_run_run_id", "step_run", ["run_id"])
    op.create_index("ix_work_item_run_id_state", "work_item", ["run_id", "state"])
    op.create_index("ix_run_event_run_id", "run_event", ["run_id", "id"])
    op.create_index("ix_usage_event_workspace_at", "usage_event", ["workspace_id", "at"])
    # Raw driver call: the schema contains ':' and '%' that SQLAlchemy's text() would misread.
    op.get_bind().exec_driver_sql(SchemaManager.get_schema().replace("%", "%%"))


def downgrade() -> None:
    op.get_bind().exec_driver_sql(
        """
        DO $$
        DECLARE r record;
        BEGIN
          FOR r IN SELECT tablename FROM pg_tables
                   WHERE schemaname = current_schema() AND tablename LIKE 'procrastinate%%' LOOP
            EXECUTE format('DROP TABLE IF EXISTS %%I CASCADE', r.tablename);
          END LOOP;
          FOR r IN SELECT p.oid::regprocedure AS sig FROM pg_proc p
                   JOIN pg_namespace n ON n.oid = p.pronamespace
                   WHERE n.nspname = current_schema() AND p.proname LIKE 'procrastinate%%' LOOP
            EXECUTE format('DROP FUNCTION IF EXISTS %%s CASCADE', r.sig);
          END LOOP;
          FOR r IN SELECT t.typname FROM pg_type t
                   JOIN pg_namespace n ON n.oid = t.typnamespace
                   WHERE n.nspname = current_schema() AND t.typname LIKE 'procrastinate%%'
                     AND t.typtype IN ('e', 'c') LOOP
            EXECUTE format('DROP TYPE IF EXISTS %%I CASCADE', r.typname);
          END LOOP;
        END $$;
        """
    )
    op.drop_index("ix_usage_event_workspace_at", table_name="usage_event")
    op.drop_index("ix_run_event_run_id", table_name="run_event")
    op.drop_index("ix_work_item_run_id_state", table_name="work_item")
    op.drop_index("ix_step_run_run_id", table_name="step_run")
    op.drop_index("ix_step_run_status_heartbeat", table_name="step_run")
    op.drop_column("step_run", "claimed_by")
    op.drop_column("step_run", "started_at")
    op.drop_column("step_run", "queued_at")
