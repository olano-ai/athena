"""ADR-0044 queue actions: what stopped is listed, and can be tried again, cancelled or marked handled."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from athena.api import routes_plan
from athena.artifacts import NewArtifact, write_artifact
from athena.db.engine import get_sessionmaker
from athena.db.tables import AuditEvent, Campaign, PipelineRun, StepRun, WorkItem, Workspace
from tests.test_clients import _new, client  # noqa: F401  (fixture)


def _campaign(ws_id: str, state: str, name: str) -> tuple[str, uuid.UUID]:
    with get_sessionmaker().begin() as s:
        ws = s.get(Workspace, uuid.UUID(ws_id))
        assert ws is not None
        run = PipelineRun(tenant_id=ws.tenant_id, workspace_id=ws.id, kind="campaign", state=state)
        s.add(run)
        s.flush()
        c = Campaign(workspace_id=ws.id, name=name, status="briefed", created_by="t", run_id=run.id)
        s.add(c)
        s.flush()
        return str(c.id), run.id


def _step(run_id: uuid.UUID, step: str, status: str, **kw: object) -> uuid.UUID:
    with get_sessionmaker().begin() as s:
        sr = StepRun(run_id=run_id, step=step, idempotency_key=uuid.uuid4().hex, status=status, **kw)
        s.add(sr)
        s.flush()
        return sr.id


def _mine(client: TestClient, run_id: uuid.UUID) -> list[dict[str, object]]:  # noqa: F811
    return [a for a in client.get("/api/ops/health").json()["attention"] if a["run_id"] == str(run_id)]


def test_a_stopped_plan_is_listed_tried_again_and_handled(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    queued: list[uuid.UUID] = []
    monkeypatch.setattr(routes_plan, "enqueue", lambda ids: queued.extend(ids))
    k = _new(client, "Stopped Bakery")
    camp_id, run_id = _campaign(k["id"], "failed", "Mid-Autumn")
    with get_sessionmaker().begin() as s:
        ws = s.get(Workspace, uuid.UUID(k["id"]))
        assert ws is not None
        write_artifact(
            s,
            NewArtifact(
                kind="PlanRequest",
                body={
                    "campaign_id": camp_id,
                    "brief_artifact_id": str(uuid.uuid4()),
                    "start": "2026-12-01",
                    "end": "2026-12-31",
                },
            ),
            tenant_id=ws.tenant_id,
            producer="t",
            workspace_id=ws.id,
            run_id=run_id,
        )
    _step(
        run_id,
        "research.run",
        "failed",
        error={"message": "The search provider timed out."},
        finished_at=datetime.now(UTC),
    )

    [row] = _mine(client, run_id)
    assert row["kind"] == "plan" and row["detail"] == "The search provider timed out."
    assert (
        row["can_retry"] and not row["can_cancel"] and row["href"].endswith("#plan-output")
    )  # failed is final

    assert client.post(f"/api/ops/runs/{run_id}/retry").status_code == 202
    with get_sessionmaker()() as s:
        camp = s.get(Campaign, uuid.UUID(camp_id))
        assert camp is not None and camp.run_id != run_id
    assert queued  # a new run from the research step, queued
    assert client.post(f"/api/ops/runs/{run_id}/retry").status_code == 409  # the old one is no longer current

    # A stopped plan whose step cannot be regenerated alone: only handled or cancelled.
    _, other = _campaign(k["id"], "failed", "Deepavali")
    _step(other, "copy.humanise", "failed", error={"message": "x"}, finished_at=datetime.now(UTC))
    [row] = _mine(client, other)
    assert not row["can_retry"]
    assert client.post("/api/ops/attention/handled", json={"key": row["key"]}).status_code == 204
    assert _mine(client, other) == []
    with get_sessionmaker().begin() as s:  # it changes again: it comes back
        run = s.get(PipelineRun, other)
        assert run is not None
        run.updated_at = datetime.now(UTC) + timedelta(minutes=1)
    assert len(_mine(client, other)) == 1


def test_a_failed_picture_is_listed_once_until_it_is_replaced(client: TestClient) -> None:  # noqa: F811
    k = _new(client, "Picture Bakery")
    _, run_id = _campaign(k["id"], "awaiting_gate_2", "Hari Raya")
    with get_sessionmaker().begin() as s:
        wi = WorkItem(run_id=run_id, kind="image", state="needs_attention")
        s.add(wi)
        s.flush()
        wi_id = wi.id
    _step(
        run_id,
        "image.generate",
        "failed",
        work_item_id=wi_id,
        error={"message": "The model refused."},
        finished_at=datetime.now(UTC),
    )
    [row] = _mine(client, run_id)
    assert (row["kind"], row["item_id"], row["can_retry"]) == ("picture", str(wi_id), True)
    assert row["detail"] == "The model refused."
    with get_sessionmaker().begin() as s:
        ws = s.get(Workspace, uuid.UUID(k["id"]))
        assert ws is not None
        write_artifact(
            s,
            NewArtifact(kind="PostRequest", body={"supersedes": str(wi_id)}),
            tenant_id=ws.tenant_id,
            producer="t",
            workspace_id=ws.id,
            run_id=run_id,
        )
    assert _mine(client, run_id) == []  # a newer version replaced it


def test_cancel_stops_a_stuck_run_but_never_finished_work(client: TestClient) -> None:  # noqa: F811
    k = _new(client, "Stuck Bakery")
    _, run_id = _campaign(k["id"], "planning", "Christmas")
    old = datetime.now(UTC) - timedelta(hours=1)
    _step(run_id, "plan.concepts", "running", started_at=old, heartbeat_at=old)
    [row] = _mine(client, run_id)
    assert row["kind"] == "stuck" and row["can_cancel"]
    assert client.post(f"/api/ops/runs/{run_id}/cancel").status_code == 204
    with get_sessionmaker()() as s:
        run = s.get(PipelineRun, run_id)
        assert run is not None and run.state == "cancelled"
        audit = s.scalars(
            select(AuditEvent).where(AuditEvent.action == "ops.run_cancel", AuditEvent.target == str(run_id))
        ).one()
        assert audit.detail == {"kind": "campaign", "was": "planning"}
    assert client.post(f"/api/ops/runs/{run_id}/cancel").status_code == 409

    _, done = _campaign(k["id"], "completed", "New Year")
    r = client.post(f"/api/ops/runs/{done}/cancel")
    assert r.status_code == 409 and "Reopen" in r.text
    assert client.post(f"/api/ops/runs/{uuid.uuid4()}/cancel").status_code == 404


def test_system_health_shows_models_whose_breaker_is_open(client: TestClient) -> None:  # noqa: F811
    from athena.llm import breaker

    for _ in range(breaker.THRESHOLD):
        breaker.record("openai", "some-model", ok=False, error="503 after 3 attempts")
    breaker.record("anthropic", "other-model", ok=False, error="timeout")
    rows = {b["provider"]: b for b in client.get("/api/ops/health").json()["breakers"]}
    assert rows["openai"]["state"] == "open" and rows["openai"]["until"] and rows["openai"]["failures"] == 3
    assert rows["openai"]["last_error"] == "503 after 3 attempts"
    assert rows["anthropic"]["state"] == "closed" and rows["anthropic"]["until"] is None


def test_the_run_inspector_shows_state_changes_and_every_step_attempt(client: TestClient) -> None:  # noqa: F811
    k = _new(client, "Inspect Bakery")
    camp_id, run_id = _campaign(k["id"], "aligning", "Gentle Monster Intelligent Wear")
    with get_sessionmaker().begin() as s:
        from athena.db.tables import RunEvent

        s.add(
            RunEvent(
                run_id=run_id, event="plan", from_state="created", to_state="aligning", data={"by": "Ada"}
            )
        )
    old = datetime.now(UTC) - timedelta(minutes=4)
    _step(
        run_id,
        "strategy.align",
        "running",
        attempt=1,
        started_at=old,
        heartbeat_at=old,
        claimed_by="backend:4",
        progress={
            "note": "",
            "log": [{"title": "Ask openai some-model", "status": "running", "note": "Waiting"}],
        },
    )
    assert any(r["id"] == str(run_id) for r in client.get("/api/ops/runs").json())
    v = client.get(f"/api/ops/runs/{run_id}").json()
    assert v["state"] == "aligning" and v["label"] == "Gentle Monster Intelligent Wear (Inspect Bakery)"
    assert [(e["event"], e["to_state"]) for e in v["events"]] == [("plan", "aligning")]
    [st] = v["steps"]
    assert (st["step"], st["status"], st["attempt"], st["claimed_by"]) == (
        "strategy.align",
        "running",
        1,
        "backend:4",
    )
    assert st["log"][0]["title"] == "Ask openai some-model" and v["stale_after_s"] > 0
    assert client.get(f"/api/ops/runs/{uuid.uuid4()}").status_code == 404


def test_clips_finished_by_the_reconciler_instead_of_the_webhook_raise_an_attention_row(
    client: TestClient,  # noqa: F811
) -> None:
    """ADR-0008: when the per-minute check completes more than a fifth of the week's clips, say so."""
    from athena.api.routes_ops import attention
    from athena.db.tables import RunEvent

    k = _new(client, "Late Clips Co")
    _, run_id = _campaign(k["id"], "rendering", "Clips")

    def clips(webhook: int, reconciler: int) -> None:
        with get_sessionmaker().begin() as s:
            s.execute(RunEvent.__table__.delete().where(RunEvent.event == "item.video_completed"))  # type: ignore[attr-defined]
            for via, n in (("webhook", webhook), ("reconciler", reconciler)):
                for _ in range(n):
                    s.add(RunEvent(run_id=run_id, event="item.video_completed", data={"via": via}))

    def rows() -> list[object]:
        with get_sessionmaker()() as s:
            return [a for a in attention(s, []) if a.kind == "delivery"]

    clips(webhook=9, reconciler=1)  # a tenth: the webhook is doing its job
    assert rows() == []
    clips(webhook=2, reconciler=3)  # too few to judge? five clips, 60 % by the reconciler: alert
    [row] = rows()
    assert row.key == "delivery:video" and "3 of the last 5" in row.detail  # type: ignore[attr-defined]
    clips(webhook=1, reconciler=2)  # three clips: not enough to say
    assert rows() == []
    clips(webhook=0, reconciler=0)
