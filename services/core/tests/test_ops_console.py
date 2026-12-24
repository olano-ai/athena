"""The operations console's queue, gate counts and estimate against actual (ADR-0044)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from athena.db.engine import get_sessionmaker
from athena.db.tables import Campaign, PipelineRun, RunEvent, UsageEvent, Workspace
from tests.test_clients import _new, client  # noqa: F401  (fixture)


def test_waiting_campaigns_are_counted_queued_and_their_estimate_shown(client: TestClient) -> None:  # noqa: F811
    k = _new(client, "Queue Bakery")
    with get_sessionmaker().begin() as s:
        ws = s.get(Workspace, uuid.UUID(k["id"]))
        assert ws is not None
        waiting = PipelineRun(
            tenant_id=ws.tenant_id, workspace_id=ws.id, kind="campaign", state="awaiting_gate_2"
        )
        making = PipelineRun(tenant_id=ws.tenant_id, workspace_id=ws.id, kind="campaign", state="producing")
        s.add_all([waiting, making])
        s.flush()
        waiting.updated_at = datetime.now(UTC) - timedelta(days=3)
        s.add_all(
            [
                Campaign(
                    workspace_id=ws.id,
                    name="National Day",
                    status="briefed",
                    created_by="t",
                    run_id=waiting.id,
                ),
                Campaign(
                    workspace_id=ws.id, name="Deepavali", status="briefed", created_by="t", run_id=making.id
                ),
                RunEvent(run_id=waiting.id, event="gate1_approved", data={"estimate_usd_micros": 1_200_000}),
                UsageEvent(
                    tenant_id=ws.tenant_id,
                    workspace_id=ws.id,
                    run_id=waiting.id,
                    provider="openai",
                    endpoint="images",
                    units=3,
                    unit_type="images",
                    cost_usd_micros=900_000,
                    funding_source="agency",
                    idempotency_key=f"t-{uuid.uuid4()}",
                ),
            ]
        )
    overview = client.get("/api/overview").json()
    row = next(r for r in overview["clients"] if r["id"] == k["id"])
    assert (
        row["gates_waiting"] == 1 and "1 campaign waiting for you" in row["needs"] and row["tone"] == "action"
    )
    assert overview["gates_waiting"] >= 1

    health = client.get("/api/ops/health").json()
    mine = [w for w in health["waiting"] if w["client_id"] == k["id"]]
    assert [(w["campaign"], w["state"], w["days"]) for w in mine] == [("National Day", "awaiting_gate_2", 3)]
    assert mine[0]["waiting_for"] == "check the finished posts at Gate 2"
    states = {(r["kind"], r["state"]) for r in health["runs_by_state"]}
    assert ("campaign", "producing") in states and ("campaign", "awaiting_gate_2") in states

    spend = client.get("/api/spend").json()
    camp = next(
        c
        for cl in spend["clients"]
        if cl["id"] == k["id"]
        for c in cl["campaigns"]
        if c["name"] == "National Day"
    )
    assert camp["estimate_usd"] == 1.2 and camp["spent_usd"] == 0.9
    other = next(
        c
        for cl in spend["clients"]
        if cl["id"] == k["id"]
        for c in cl["campaigns"]
        if c["name"] == "Deepavali"
    )
    assert other["estimate_usd"] is None  # not approved at Gate 1 yet
