"""Auto mode (ADR-0034): Gate 1 after a grace period, Gate 2 picks, guardrails and the digest."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from athena.automode import POLICY, sweep
from athena.db.engine import get_sessionmaker
from athena.db.tables import Campaign, PipelineRun, Workspace
from athena.orchestration import runner
from tests.test_clients import client  # noqa: F401  (fixture)
from tests.test_planning import ByPrompt, _briefed, confirm_alignment, planner  # noqa: F401  (fixture)
from tests.test_production import _photo, _upload


def _run(ids: Iterable[uuid.UUID]) -> None:
    for i in list(ids):
        _run(runner.execute(i, worker_id="test").enqueue)


def _sweep(hours: float = 0) -> list[str]:
    with get_sessionmaker()() as db:
        out = sweep(db, datetime.now(UTC) + timedelta(hours=hours))
    _run(out.step_runs)
    return out.done + out.waiting


def test_auto_mode_clears_the_internal_stage_within_its_guardrails(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,  # noqa: F811
) -> None:
    k, camp = _briefed(client, "Auto Bakery")
    planner.photo_id = _upload(client, k["id"], _photo())
    url = f"/api/campaigns/{camp['id']}"
    client.post(f"{url}/plan", json={})
    confirm_alignment(client, url.rsplit("/", 1)[-1])
    plan = client.post(f"{url}/strategy-pick", json={"direction_index": 0}).json()["plan"]
    assert plan["state"] == "awaiting_gate_1"
    client.patch(f"/api/clients/{k['id']}", json={"client_review": "none"})

    assert _sweep(hours=48) == []  # off by default: nothing happens
    r = client.patch(
        f"/api/clients/{k['id']}", json={"auto_gate1": True, "auto_gate1_hours": 24, "auto_gate2": True}
    )
    assert r.json()["auto_gate1"] is True and r.json()["auto_gate1_hours"] == 24
    assert _sweep() == []  # within the grace period
    waiting = _sweep(hours=25)
    assert waiting == ["Crombolonis: the client's first campaign is reviewed by a person"]

    # Once the client has a campaign past Gate 1, the next one may be approved automatically.
    with get_sessionmaker().begin() as s:
        ws = s.get_one(Workspace, uuid.UUID(k["id"]))
        old = PipelineRun(tenant_id=ws.tenant_id, workspace_id=ws.id, kind="campaign", state="completed")
        s.add(old)
        s.flush()
        s.add(
            Campaign(workspace_id=ws.id, name="Last month", status="briefed", created_by="t", run_id=old.id)
        )
    done = _sweep(hours=25)
    assert done[0] == "Crombolonis: Gate 1 approved after 24 h", done
    assert client.get(url).json()["plan"]["state"] == "awaiting_gate_2"
    # The next sweep picks every post whose pictures are all made and pass, for a person to confirm.
    done = _sweep()
    assert any("picked at Gate 2 for you to confirm" in d for d in done), done
    plan = client.get(url).json()["plan"]
    picked = [v for v in plan["concepts"] if v["gate2"] == "approve"]
    assert picked and all(all(i["state"] == "ready" and i["qa_passed"] for i in v["items"]) for v in picked)
    assert plan["state"] != "completed"  # export stays with a person

    from sqlalchemy import select

    from athena.db.tables import Artifact

    with get_sessionmaker()() as s:
        decided = [
            a
            for a in s.scalars(select(Artifact).where(Artifact.kind == "GateDecision"))
            if a.body["by"] == POLICY
        ]
    assert decided and all(a.producer == POLICY for a in decided)

    digest = client.get(f"/api/clients/{k['id']}/auto-digest").json()
    assert [e["what"] for e in digest["events"]][-1] == "Approved Gate 1"
    assert digest["spent_estimate_usd"] > 0
    assert _sweep(hours=25) == []  # nothing left to do: idempotent


def test_auto_mode_confirms_the_alignment_after_the_grace_period(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,  # noqa: F811
) -> None:
    k, camp = _briefed(client, "Aligned Bakery")
    url = f"/api/campaigns/{camp['id']}"
    client.post(f"{url}/plan", json={})
    assert client.get(url).json()["plan"]["state"] == "awaiting_alignment"
    client.patch(f"/api/clients/{k['id']}", json={"auto_gate1": True, "auto_gate1_hours": 12})
    assert _sweep(hours=6) == []  # within the grace period
    assert _sweep(hours=13) == ["Crombolonis: the client's first alignment is confirmed by a person"]
    with get_sessionmaker().begin() as s:
        ws = s.get_one(Workspace, uuid.UUID(k["id"]))
        old = PipelineRun(tenant_id=ws.tenant_id, workspace_id=ws.id, kind="campaign", state="completed")
        s.add(old)
        s.flush()
        s.add(
            Campaign(workspace_id=ws.id, name="Last month", status="briefed", created_by="t", run_id=old.id)
        )
    assert _sweep(hours=13)[0] == "Crombolonis: alignment confirmed after 12 h"
    assert client.get(url).json()["plan"]["state"] == "awaiting_strategy_pick"
    digest = client.get(f"/api/clients/{k['id']}/auto-digest").json()
    assert "Confirmed the alignment" in [e["what"] for e in digest["events"]]
