"""ADR-0042: who holds each review stage of a client's work, and where that shows."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from athena import reminders
from athena.artifacts import NewArtifact, write_artifact
from athena.assignees import ANYONE, holder
from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import AppUser, Campaign, PipelineRun, Workspace
from tests.conftest import ADMIN
from tests.test_clients import _new, client  # noqa: F401  (fixture)


def _user(name: str, email: str, active: bool = True) -> str:
    with get_sessionmaker().begin() as s:
        u = AppUser(username=email, display_name=name, role="producer", is_active=active)
        s.add(u)
        s.flush()
        return str(u.id)


def _waiting(ws_id: str, state: str = "awaiting_gate_2") -> tuple[uuid.UUID, uuid.UUID]:
    with get_sessionmaker().begin() as s:
        ws = s.get(Workspace, uuid.UUID(ws_id))
        assert ws is not None
        run = PipelineRun(tenant_id=ws.tenant_id, workspace_id=ws.id, kind="campaign", state=state)
        s.add(run)
        s.flush()
        camp = Campaign(
            workspace_id=ws.id, name="Lunar New Year", status="briefed", created_by="t", run_id=run.id
        )
        s.add(camp)
        s.flush()
        run.updated_at = datetime.now(UTC) - timedelta(days=3)
        return camp.id, run.id


def test_stage_assignees_are_saved_checked_and_shown(client: TestClient) -> None:  # noqa: F811
    k = _new(client, "Holder Bakery")
    sam = _user("Sam", f"sam{uuid.uuid4().hex[:6]}@agency.example")
    gone = _user("Gone", f"gone{uuid.uuid4().hex[:6]}@agency.example", active=False)
    people = {p["id"]: p["display_name"] for p in client.get("/api/team/people").json()}
    assert people[sam] == "Sam" and gone not in people
    assert client.get(f"/api/clients/{k['id']}").json()["stage_assignees"] == {"internal": [], "client": []}

    bad = client.patch(f"/api/clients/{k['id']}", json={"stage_assignees": {"internal": [gone]}})
    assert bad.status_code == 422 and "team list" in bad.text
    nonsense = client.patch(f"/api/clients/{k['id']}", json={"stage_assignees": {"internal": ["nope"]}})
    assert nonsense.status_code == 422

    ok = client.patch(
        f"/api/clients/{k['id']}", json={"stage_assignees": {"internal": [sam, sam], "client": []}}
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["stage_assignees"] == {"internal": [sam], "client": []}

    camp_id, _ = _waiting(k["id"])
    detail = client.get(f"/api/campaigns/{camp_id}").json()
    assert detail["waiting_on"] == "Sam" and detail["waiting_stage"] == "internal"
    health = client.get("/api/ops/health").json()
    [row] = [w for w in health["waiting"] if w["client_id"] == k["id"]]
    assert row["holder"] == "Sam" and row["stage"] == "internal"


def test_the_client_stage_is_held_by_whoever_chases_the_client(client: TestClient) -> None:  # noqa: F811
    k = _new(client, "Chase Bakery")
    sam = _user("Sam", f"sam{uuid.uuid4().hex[:6]}@agency.example")
    _, run_id = _waiting(k["id"])
    with get_sessionmaker()() as s:
        ws = s.get(Workspace, uuid.UUID(k["id"]))
        run = s.get(PipelineRun, run_id)
        assert ws is not None and run is not None
        ws.client_review = "gate_2"
        assert holder(s, ws, run).label == ANYONE
        for cid in ("c1", "c2"):
            write_artifact(
                s,
                NewArtifact(kind="Concept", body={"id": cid}),
                tenant_id=ws.tenant_id,
                producer="t",
                run_id=run.id,
            )
        decide = NewArtifact(kind="GateDecision", body={"gate": 2, "concept_id": "c1", "action": "approve"})
        write_artifact(s, decide, tenant_id=ws.tenant_id, producer="t", run_id=run.id)
        assert holder(s, ws, run).stage == "internal"  # c2 still needs the team
        decide = NewArtifact(kind="GateDecision", body={"gate": 2, "concept_id": "c2", "action": "reject"})
        write_artifact(s, decide, tenant_id=ws.tenant_id, producer="t", run_id=run.id)
        ws.stage_assignees = {"internal": [], "client": [sam]}
        h = holder(s, ws, run)
        assert (h.stage, h.label) == ("client", "Sam")
        s.rollback()  # the stand-in concepts are not real plans; keep them out of other tests


def test_reminders_go_to_the_stage_holder_and_the_admins(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get_settings.cache_clear()
    k = _new(client, "Remind Holder Bakery")
    email = f"sam{uuid.uuid4().hex[:6]}@agency.example"
    sam = _user("Sam", email)
    _, run_id = _waiting(k["id"])
    with get_sessionmaker()() as db:
        ws = db.get(Workspace, uuid.UUID(k["id"]))
        run = db.get(PipelineRun, run_id)
        assert ws is not None and run is not None
        assert reminders.recipients(db, ws, run) == [ADMIN]
        ws.stage_assignees = {"internal": [sam], "client": []}
        assert reminders.recipients(db, ws, run) == sorted([ADMIN, email])


def test_a_campaign_can_choose_what_the_client_reviews(client: TestClient) -> None:  # noqa: F811
    """ADR-0042: the client's setting is the default; one campaign can override it, and back."""
    from sqlalchemy import select

    from athena.db.tables import AuditEvent
    from athena.steps.export import needs_client, review_depth

    k = _new(client, "Override Bakery")
    camp_id, _ = _waiting(k["id"], "awaiting_gate_1")
    detail = client.get(f"/api/campaigns/{camp_id}").json()
    assert detail["review_override"] is None

    r = client.put(f"/api/campaigns/{camp_id}/client-review", json={"client_review": "gate_1_and_2"})
    assert r.status_code == 200 and r.json()["review_override"] == "gate_1_and_2"
    with get_sessionmaker()() as s:
        c = s.get(Campaign, camp_id)
        ws = s.get(Workspace, uuid.UUID(k["id"]))
        assert c is not None and ws is not None
        assert ws.client_review == "gate_2" and needs_client(review_depth(c, ws), 1)
        audit = s.scalars(
            select(AuditEvent).where(
                AuditEvent.action == "campaign.client_review", AuditEvent.target == str(camp_id)
            )
        ).one()
        assert audit.detail == {"from": None, "to": "gate_1_and_2", "client_default": "gate_2"}

    assert (
        client.put(f"/api/campaigns/{camp_id}/client-review", json={"client_review": "weekly"}).status_code
        == 422
    )
    back = client.put(f"/api/campaigns/{camp_id}/client-review", json={"client_review": None})
    assert back.json()["review_override"] is None


def test_a_round_can_be_split_into_its_own_round(client: TestClient) -> None:  # noqa: F811
    """ADR-0054: a round's scope is a set of posts, and a set can be split later."""
    from athena.db.tables import RevisionRound

    k = _new(client, "Split Bakery")
    with get_sessionmaker().begin() as s:
        ws = s.get(Workspace, uuid.UUID(k["id"]))
        assert ws is not None
        ws.round_allowance = 1
        camp = Campaign(workspace_id=ws.id, name="Split", status="briefed", created_by="t")
        s.add(camp)
        s.flush()
        s.add(
            RevisionRound(
                campaign_id=camp.id,
                number=1,
                concept_ids=["a", "b", "c"],
                feedback=[{"concept_id": "a", "quote": "x"}, {"concept_id": "b", "quote": "y"}],
                outcome="within",
                status="open",
                opened_by="t",
            )
        )
        camp_id = camp.id
    url = f"/api/campaigns/{camp_id}/rounds"
    assert client.post(f"{url}/1/split", json={"concept_ids": ["a", "b", "c"]}).status_code == 422
    assert client.post(f"{url}/1/split", json={"concept_ids": ["z"]}).status_code == 422
    assert client.post(f"{url}/9/split", json={"concept_ids": ["a"]}).status_code == 404
    r = client.post(f"{url}/1/split", json={"concept_ids": ["b"], "outcome": "include"})
    assert r.status_code == 200, r.text
    with get_sessionmaker()() as s:
        rounds = {
            x.number: x for x in s.query(RevisionRound).filter(RevisionRound.campaign_id == camp_id).all()
        }
        assert rounds[1].concept_ids == ["a", "c"] and rounds[1].feedback == [
            {"concept_id": "a", "quote": "x"}
        ]
        assert rounds[2].concept_ids == ["b"] and rounds[2].feedback == [{"concept_id": "b", "quote": "y"}]
        assert rounds[2].outcome == "include" and rounds[2].status == "open"  # beyond the allowance of 1
    client.post(f"{url}/1/close")
    assert client.post(f"{url}/1/split", json={"concept_ids": ["a"]}).status_code == 409
    # The console counts rounds per campaign and per client, and those beyond the included ones.
    with get_sessionmaker().begin() as s:
        ws = s.get(Workspace, uuid.UUID(k["id"]))
        camp = s.get(Campaign, camp_id)
        assert ws is not None and camp is not None
        run = PipelineRun(
            tenant_id=ws.tenant_id, workspace_id=ws.id, kind="campaign", state="awaiting_gate_2"
        )
        s.add(run)
        s.flush()
        camp.run_id = run.id
    [row] = [x for x in client.get("/api/spend").json()["clients"] if x["id"] == k["id"]]
    assert (row["rounds"], row["rounds_beyond"]) == (2, 1)
    assert (row["campaigns"][0]["rounds"], row["campaigns"][0]["rounds_beyond"]) == (2, 1)
