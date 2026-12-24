"""Gate reminders by email (ADR-0016): at 2 and 7 days, once each, to the right people, metered."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from athena import reminders
from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import Campaign, PipelineRun, UsageEvent, Workspace
from athena.tools import email as mail
from tests.conftest import ADMIN
from tests.test_clients import _new, client  # noqa: F401  (fixture)


def test_a_waiting_gate_is_emailed_at_two_and_seven_days(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ATHENA_PUBLIC_URL", "https://athena.example")
    get_settings.cache_clear()
    seen: list[tuple[dict[str, str], dict[str, Any]]] = []

    def resend(request: httpx.Request) -> httpx.Response:
        seen.append((dict(request.headers), json.loads(request.content)))
        return httpx.Response(200, json={"id": f"em_{len(seen)}"})

    real_send = mail.send
    monkeypatch.setattr(
        mail, "send", lambda db, e, **kw: real_send(db, e, transport=httpx.MockTransport(resend), **kw)
    )
    k = _new(client, "Reminder Bakery")
    started = datetime.now(UTC)
    with get_sessionmaker().begin() as s:
        ws = s.get(Workspace, uuid.UUID(k["id"]))
        assert ws is not None
        run = PipelineRun(
            tenant_id=ws.tenant_id, workspace_id=ws.id, kind="campaign", state="awaiting_gate_1"
        )
        s.add(run)
        s.flush()
        camp = Campaign(
            workspace_id=ws.id, name="National Day", status="briefed", created_by="t", run_id=run.id
        )
        s.add(camp)
        s.flush()
        run_id, camp_id = run.id, camp.id
    with get_sessionmaker().begin() as s:
        s.get(PipelineRun, run_id).updated_at = started  # type: ignore[union-attr]

    def sweep(days: float) -> reminders.Sent:
        with get_sessionmaker()() as db:
            return reminders.sweep(db, now=started + timedelta(days=days))

    assert sweep(3) == reminders.Sent()  # no Resend key: nothing is sent, nothing fails
    monkeypatch.setenv("ATHENA_RESEND_API_KEY", "re_test_" + "x" * 20)
    monkeypatch.setenv("ATHENA_EMAIL_FROM", "Athena <athena@agency.example>")
    get_settings.cache_clear()
    assert sweep(1).sent == []  # one day is not yet a reminder
    assert sweep(2.5).sent == ["National Day (2 days)"]
    assert sweep(3).sent == []  # sent once, not every day
    assert sweep(8).sent == ["National Day (7 days)"]
    assert sweep(9).sent == []
    [(h1, first), (_h2, second)] = seen
    assert first["to"] == [ADMIN]  # the admin (ADR-0080: admins come from the team)
    assert first["from"] == "Athena <athena@agency.example>" and "2 days" in first["subject"]
    assert f"https://athena.example/campaigns/view/?id={camp_id}" in first["text"]
    assert "check the planned posts at Gate 1" in first["text"]
    assert h1["idempotency-key"].startswith(f"gate-reminder/{camp_id}/awaiting_gate_1/")
    assert "7 days" in second["subject"]
    with get_sessionmaker()() as db:
        metered = db.scalars(select(UsageEvent).where(UsageEvent.provider == "resend")).all()
        assert [m.unit_type for m in metered] == ["email", "email"] and all(
            m.cost_usd_micros == 900 for m in metered
        )
    # A decision moves the run on: a later wait at Gate 2 starts its own reminders.
    with get_sessionmaker().begin() as s:
        r = s.get(PipelineRun, run_id)
        assert r is not None
        r.state, r.updated_at = "awaiting_gate_2", started + timedelta(days=9)
    assert sweep(11.5).sent == ["National Day (2 days)"]
    get_settings.cache_clear()


def test_a_campaign_idle_for_thirty_days_is_archived_and_can_be_resumed(client: TestClient) -> None:  # noqa: F811
    """ADR-0016: gates never decide by themselves; a month-old wait is archived, nothing is lost."""
    k = _new(client, "Archive Bakery")
    started = datetime.now(UTC)
    with get_sessionmaker().begin() as s:
        ws = s.get(Workspace, uuid.UUID(k["id"]))
        assert ws is not None
        run = PipelineRun(
            tenant_id=ws.tenant_id, workspace_id=ws.id, kind="campaign", state="awaiting_gate_1"
        )
        s.add(run)
        s.flush()
        camp = Campaign(workspace_id=ws.id, name="Hari Raya", status="briefed", created_by="t", run_id=run.id)
        s.add(camp)
        s.flush()
        run_id, camp_id = run.id, camp.id
    with get_sessionmaker().begin() as s:
        s.get(PipelineRun, run_id).updated_at = started  # type: ignore[union-attr]
    assert client.post(f"/api/campaigns/{camp_id}/resume").status_code == 409  # not archived
    with get_sessionmaker()() as db:
        assert reminders.archive_idle(db, now=started + timedelta(days=29)) == []
        assert reminders.archive_idle(db, now=started + timedelta(days=31)) == [
            "Hari Raya (31 days at awaiting_gate_1)"
        ]
    with get_sessionmaker()() as db:
        r = db.get(PipelineRun, run_id)
        assert r is not None and r.state == "archived"
    back = client.post(f"/api/campaigns/{camp_id}/resume")
    assert back.status_code == 200, back.text
    with get_sessionmaker()() as db:
        r = db.get(PipelineRun, run_id)
        assert r is not None and r.state == "awaiting_gate_1"  # back where it was waiting


def test_a_budget_past_its_alert_share_is_emailed_once(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR-0044: the soft alert at 80 % goes to the stage holder and the admins, once per budget."""
    from athena.db.tables import AppUser
    from athena.metering.ledger import month_key, set_budget

    get_settings.cache_clear()
    seen: list[dict[str, Any]] = []

    def resend(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"id": f"em_{len(seen)}"})

    real_send = mail.send
    monkeypatch.setattr(
        mail, "send", lambda db, e, **kw: real_send(db, e, transport=httpx.MockTransport(resend), **kw)
    )
    k = _new(client, "Budget Bakery")
    now = datetime.now(UTC)
    email = f"sam{uuid.uuid4().hex[:6]}@agency.example"
    with get_sessionmaker().begin() as s:
        ws = s.get(Workspace, uuid.UUID(k["id"]))
        assert ws is not None
        u = AppUser(username=email, display_name="Sam", role="producer")
        s.add(u)
        s.flush()
        ws.stage_assignees = {"internal": [str(u.id)], "client": []}
        set_budget(s, ws.id, "workspace_month", month_key(now), 10_000_000)
        s.add(
            UsageEvent(
                tenant_id=ws.tenant_id,
                workspace_id=ws.id,
                provider="openai",
                endpoint="images",
                units=1,
                unit_type="images",
                cost_usd_micros=7_000_000,
                funding_source="agency",
                idempotency_key=f"t-{uuid.uuid4()}",
            )
        )
        ws_id, tenant = ws.id, ws.tenant_id

    def alerts() -> reminders.Sent:
        with get_sessionmaker()() as db:
            return reminders.budget_alerts(db, now=now)

    monkeypatch.setenv("ATHENA_RESEND_API_KEY", "re_test_" + "x" * 20)
    monkeypatch.setenv("ATHENA_EMAIL_FROM", "Athena <athena@agency.example>")
    get_settings.cache_clear()
    assert alerts().sent == []  # 70 %: below the alert
    with get_sessionmaker().begin() as s:
        s.add(
            UsageEvent(
                tenant_id=tenant,
                workspace_id=ws_id,
                provider="openai",
                endpoint="images",
                units=1,
                unit_type="images",
                cost_usd_micros=1_500_000,
                funding_source="agency",
                idempotency_key=f"t-{uuid.uuid4()}",
            )
        )
    assert alerts().sent == [f"Budget Bakery's budget for {now:%Y-%m}"]
    assert alerts().sent == []  # once per crossing
    [msg] = seen
    assert msg["to"] == sorted([ADMIN, email])
    assert "85 %" in msg["subject"] and "US$8.50" in msg["text"] and "/spend/" in msg["text"]
    get_settings.cache_clear()
