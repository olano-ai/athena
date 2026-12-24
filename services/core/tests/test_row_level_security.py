"""Row-level security (ADR-0019): a connection sees only its organisation's rows, and nothing
without the setting. Superusers bypass RLS, so the checks run as a plain role."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from athena.config import get_settings
from athena.db.engine import get_engine
from tests.test_clients import _new, client  # noqa: F401  (fixture)

ROLE = "athena_rls_probe"


@pytest.fixture
def plain_role() -> str:
    """A role RLS applies to: the test's own role when it is not a superuser (as in production,
    where FORCE makes the owner subject too), otherwise a throwaway role."""
    with get_engine().begin() as c:
        me, superuser = c.execute(
            text("select current_user, rolsuper from pg_roles where rolname = current_user")
        ).one()
        if not superuser:
            return str(me)
        c.execute(
            text(
                f"DO $$ BEGIN CREATE ROLE {ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS; "
                "EXCEPTION WHEN duplicate_object THEN NULL; END $$"
            )
        )
        c.execute(text(f"GRANT USAGE ON SCHEMA public TO {ROLE}"))
        c.execute(text(f"GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA public TO {ROLE}"))
    return ROLE


def _as(role: str, tenant: str | None, sql: str, **params: object) -> list[object]:
    with get_engine().connect() as c:
        tx = c.begin()
        try:
            if role != c.execute(text("select current_user")).scalar():
                c.execute(text(f"SET LOCAL ROLE {role}"))
            c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant or ""})
            return list(c.execute(text(sql), params).scalars())
        finally:
            tx.rollback()


def test_rows_are_kept_to_their_organisation(client: TestClient, plain_role: str) -> None:  # noqa: F811
    k = _new(client, "Isolated Bakery")
    mine = get_settings().tenant_id
    other = str(uuid.uuid4())
    find = "SELECT name FROM workspace WHERE id = :id"
    assert _as(plain_role, mine, find, id=k["id"]) == ["Isolated Bakery"]
    assert _as(plain_role, other, find, id=k["id"]) == []  # another organisation sees nothing
    assert _as(plain_role, None, find, id=k["id"]) == []  # no setting: nothing at all
    # Rows that only carry a workspace follow their workspace.
    assert _as(plain_role, other, "SELECT count(*) FROM upload WHERE workspace_id = :id", id=k["id"]) == [0]
    # Writing a row for another organisation is refused.
    with pytest.raises(Exception, match="row-level security"):
        _as(
            plain_role,
            mine,
            "INSERT INTO workspace (id, tenant_id, name, round_allowance, round_outcome, archived, "
            "client_review) VALUES (:id, :t, 'X', 2, 'billable', false, 'gate_2') RETURNING id",
            id=str(uuid.uuid4()),
            t=other,
        )


def test_the_app_connection_carries_the_organisation(client: TestClient) -> None:  # noqa: F811
    assert client.get("/api/health").json()["tenant"] == "ok"
    with get_engine().connect() as c:
        assert (
            c.execute(text("select current_setting('app.tenant_id', true)")).scalar()
            == get_settings().tenant_id
        )


# Tables with a tenant or workspace column that hold no client data of their own, with the reason.
NO_TENANT: dict[str, str] = {}


def test_every_table_with_tenant_data_has_a_policy() -> None:
    """ADR-0019's lint: a new table with tenant_id or workspace_id must declare a policy (or say why not)."""
    with get_engine().connect() as c:
        rows = c.execute(
            text(
                "SELECT DISTINCT c.relname, c.relrowsecurity, c.relforcerowsecurity "
                "FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relkind = 'r' AND NOT a.attisdropped "
                "AND a.attname IN ('tenant_id', 'workspace_id')"
            )
        ).all()
    missing = sorted(
        name for name, enabled, forced in rows if not (enabled and forced) and name not in NO_TENANT
    )
    assert missing == [], f"add a row-level security policy (migration) or a NO_TENANT reason: {missing}"
