"""Next steps by rule, and the companion's "not now" and "don't ask again" (ADR-0073)."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import PipelineRun, StepRun, Workspace
from tests.test_clients import _new, client  # noqa: F401  (fixture)


def _bare(client: TestClient, name: str) -> dict:  # type: ignore[type-arg]  # noqa: F811
    r = client.post("/api/clients", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


def _keys(client: TestClient, cid: str) -> list[str]:  # noqa: F811
    r = client.get("/api/suggestions", params={"client_id": cid})
    assert r.status_code == 200, r.text
    return [s["key"] for s in r.json()]


def test_a_new_client_is_walked_through_its_next_steps(client: TestClient) -> None:  # noqa: F811
    k = _bare(client, "Companion Bakery")
    first = client.get("/api/suggestions", params={"client_id": k["id"]}).json()
    assert [s["key"] for s in first] == ["client.links", "competitors.find"]
    # Each link opens the section it is about, not just the top of the client page.
    assert [s["href"].split("#")[1] for s in first] == ["details", "competitors"]
    assert first[0]["message"].startswith("Help me find Companion Bakery's website")
    client.patch(f"/api/clients/{k['id']}", json={"website_url": "https://companion.example"})
    assert _keys(client, k["id"]) == ["brand.build", "competitors.find"]  # links done: build the library
    client.put(
        f"/api/clients/{k['id']}/competitors",
        json={"competitors": [{"name": "Rival", "links": [{"url": "instagram.com/rival"}]}]},
    )
    assert "competitors.read" in _keys(client, k["id"])  # listed but never read


def test_a_stopped_run_comes_first_with_its_reason(client: TestClient) -> None:  # noqa: F811
    k = _new(client, "Stopped Bakery")
    with get_sessionmaker().begin() as s:
        ws = s.get_one(Workspace, uuid.UUID(k["id"]))
        run = PipelineRun(tenant_id=ws.tenant_id, workspace_id=ws.id, kind="competitors", state="failed")
        s.add(run)
        s.flush()
        s.add(
            StepRun(
                run_id=run.id,
                step="social.collect",
                status="failed",
                idempotency_key=f"t-{uuid.uuid4()}",
                error={"message": "Reading competitors' pages needs the Firecrawl key."},
            )
        )
    client.put(
        f"/api/clients/{k['id']}/competitors",
        json={"competitors": [{"name": "Rival", "links": [{"url": "instagram.com/rival"}]}]},
    )
    steps = client.get("/api/suggestions", params={"client_id": k["id"]}).json()
    assert steps[0]["key"] == "competitors.failed" and steps[0]["kind"] == "stopped"
    assert "Firecrawl key" in steps[0]["detail"]


def test_not_now_and_dont_ask_again_stick_for_this_person(client: TestClient) -> None:  # noqa: F811
    k = _bare(client, "Quiet Bakery")
    other = _bare(client, "Other Bakery")
    r = client.post(
        "/api/suggestions/dismiss", json={"key": "client.links", "client_id": k["id"], "mode": "later"}
    )
    assert r.status_code == 204
    assert "client.links" not in _keys(client, k["id"])
    assert "client.links" in _keys(client, other["id"])  # "not now" is for this client only
    client.post("/api/suggestions/dismiss", json={"key": "competitors.find", "mode": "never"})
    assert "competitors.find" not in _keys(client, k["id"])
    assert "competitors.find" not in _keys(client, other["id"])  # "don't ask again" is everywhere
    assert get_settings().tenant_id  # the signed-in admin owns these preferences
