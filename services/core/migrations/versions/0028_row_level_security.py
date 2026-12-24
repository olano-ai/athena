"""row-level security on tenant data (ADR-0019)

Every table that holds a tenant's data gets a policy: rows with ``tenant_id`` must match the
connection's ``app.tenant_id`` setting; rows that only carry ``workspace_id`` must belong to a
workspace the connection can see. FORCE applies the policies to the table owner too, so the app's
own role is checked; a missing setting matches nothing. Superusers and roles with BYPASSRLS (ops)
are not affected. Tables reached only through these (work items, step runs, provenance, ...) are
covered by their parents; login and session tables hold no tenant data.

Revision ID: 0028
Revises: 0027
Create Date: 2026-11-08 08:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT_TABLES = (
    "workspace",
    "artifact",
    "blob",
    "pipeline_run",
    "usage_event",
    "provider_credential",
    "assistant_thread",
    "assistant_attachment",
    "app_setting",  # settings chosen in the console (ADR-0057)
    "studio_job",  # studio pictures and videos (ADR-0058)
)
WORKSPACE_TABLES = ("upload", "campaign", "brand_library", "budget")
CURRENT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    for t in TENANT_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {t} USING (tenant_id = {CURRENT}) "
            f"WITH CHECK (tenant_id = {CURRENT})"
        )
    for t in WORKSPACE_TABLES:
        visible = f"EXISTS (SELECT 1 FROM workspace w WHERE w.id = {t}.workspace_id)"
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_isolation ON {t} USING ({visible}) WITH CHECK ({visible})")


def downgrade() -> None:
    for t in (*TENANT_TABLES, *WORKSPACE_TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {t}")
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} DISABLE ROW LEVEL SECURITY")
