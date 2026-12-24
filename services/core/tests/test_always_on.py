"""Always-on campaigns (ADR-0029): one plan a month, the standing strategy, no repeats."""

from __future__ import annotations

from datetime import UTC, date, datetime

from fastapi.testclient import TestClient

from athena.always_on import month_range, next_month, similarity, start_due
from athena.db.engine import get_sessionmaker
from tests.test_automode import _run
from tests.test_clients import client  # noqa: F401  (fixture)
from tests.test_planning import ByPrompt, _briefed, confirm_alignment, planner  # noqa: F401  (fixture)
from tests.test_production import _photo, _upload


def test_month_helpers() -> None:
    assert month_range("2027-02") == (date(2027, 2, 1), date(2027, 2, 28))
    assert next_month(date(2026, 12, 25)) == "2027-01" and next_month(date(2027, 1, 31)) == "2027-02"
    assert similarity("27 layers of butter: craft", "27 layers of butter, craft") == 1.0
    assert similarity("Kouign Amann on us", "The 8am queue at Tiong Bahru") == 0.0


def test_a_campaign_plans_month_by_month_with_its_strategy(client: TestClient, planner: ByPrompt) -> None:  # noqa: F811
    k, camp = _briefed(client, "Monthly Bakery")
    planner.photo_id = _upload(client, k["id"], _photo())
    url = f"/api/campaigns/{camp['id']}"
    assert client.post(f"{url}/months", json={"month": "2027-01"}).status_code == 409  # no strategy yet
    client.post(f"{url}/plan", json={})
    confirm_alignment(client, url.rsplit("/", 1)[-1])
    client.post(f"{url}/strategy-pick", json={"direction_index": 0})
    lenses = sum(1 for q in planner.requests if "proposing one campaign direction" in q.system)

    assert client.post(f"{url}/months", json={"month": "January"}).status_code == 422
    r = client.post(f"{url}/months", json={"month": "2027-01"})
    assert r.status_code == 202, r.text
    c = r.json()
    assert c["mode"] == "always_on" and [m["month"] for m in c["months"]] == ["2027-01", "2026-12"]
    plan = c["plan"]
    assert plan["state"] == "awaiting_gate_1", plan["state"]
    assert plan["start"] == "2027-01-01" and plan["end"] == "2027-01-31"
    assert plan["directions"] is None  # no strategy pick this month: the standing strategy is reused
    assert plan["strategy"]["offer"].startswith("Buy 3")
    assert plan["alignment"]["avoid_emotions"] == ["guilt"]  # carried over, and its captions checked
    assert any("against the feelings the team agreed to avoid" in q.system for q in planner.requests[-6:])
    assert sum(1 for q in planner.requests if "proposing one campaign direction" in q.system) == lenses
    asked = [q for q in planner.requests if "You plan social media posts" in q.system][-1]
    assert (
        "Posts from the last months" in asked.messages[0].content and "2026-12" in asked.messages[0].content
    )
    notes = [n for v in plan["concepts"] for n in v["concept"]["notes"]]
    assert any(n.startswith("Close to a 2026-12 post") for n in notes)  # the fake repeats itself
    assert client.post(f"{url}/months", json={"month": "2027-01"}).status_code == 409  # already planned

    # Ten days before February, the worker starts February's plan by itself.
    with get_sessionmaker()() as db:
        step_runs, done = start_due(db, datetime(2027, 1, 25, tzinfo=UTC))
    _run(step_runs)
    assert "Crombolonis: 2027-02 plan started" in done
    months = [m["month"] for m in client.get(url).json()["months"]]
    assert months[:2] == ["2027-02", "2027-01"]
    with get_sessionmaker()() as db:
        assert start_due(db, datetime(2027, 1, 5, tzinfo=UTC)) == ([], [])  # too early for February
