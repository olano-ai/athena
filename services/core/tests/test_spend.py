"""Spend and budgets (ADR-0044): the Spend view, setting budgets, the CSV report, campaign budgets."""

import uuid
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import Campaign, PipelineRun
from athena.metering.ledger import Usage, capture, check_campaign, month_key, set_budget
from tests.test_clients import _new, client  # noqa: F401  (fixture)


def _spend(
    workspace: str,
    cost: int,
    provider: str = "anthropic",
    endpoint: str = "llm/x",
    run: uuid.UUID | None = None,
) -> None:
    with get_sessionmaker().begin() as s:
        capture(
            s,
            Usage(
                idempotency_key=uuid.uuid4().hex,
                tenant_id=uuid.UUID(get_settings().tenant_id),
                workspace_id=uuid.UUID(workspace),
                run_id=run,
                provider=provider,
                endpoint=endpoint,
                units=1,
                unit_type="tokens",
                cost_usd_micros=cost,
                funding_source="agency",
            ),
        )


def test_spend_view_budgets_and_report(client: TestClient) -> None:  # noqa: F811
    a, b = _new(client, "Spend Bakery"), _new(client, "Spend Tutors")
    _spend(a["id"], 120_000)
    _spend(a["id"], 300_000, provider="google_ai", endpoint="image/gemini-3-pro-image")
    _spend(b["id"], 50_000)
    month = month_key(datetime.now(UTC))
    v = client.get("/api/spend").json()
    assert v["month"] == month
    rows = {c["name"]: c for c in v["clients"]}
    assert rows["Spend Bakery"]["spent_usd"] == 0.42 and rows["Spend Bakery"]["budget_usd"] is None
    assert [x["name"] for x in rows["Spend Bakery"]["by_provider"]] == ["google_ai", "anthropic"]
    steps = {x["name"]: x["spent_usd"] for x in rows["Spend Bakery"]["by_step"]}
    assert steps["Image generation"] == 0.3 and steps["Requests (briefs, assistant, suggestions)"] == 0.12

    r = client.put(
        f"/api/clients/{a['id']}/budget", json={"month": month, "amount_usd": 0.5, "soft_alert_pct": 80}
    )
    assert r.status_code == 200, r.text
    bakery = next(c for c in r.json()["clients"] if c["name"] == "Spend Bakery")
    assert bakery["budget_usd"] == 0.5 and bakery["over_soft_alert"] is True  # 0.42 of 0.50 is past 80 %
    cleared = client.put(f"/api/clients/{a['id']}/budget", json={"month": month, "amount_usd": None}).json()
    assert next(c for c in cleared["clients"] if c["name"] == "Spend Bakery")["budget_usd"] is None

    csv = client.get(f"/api/spend/report.csv?month={month}")
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    lines = csv.text.strip().splitlines()
    assert lines[0] == "month,client,work,provider,spend_usd"
    assert f"{month},Spend Bakery,Image generation,google_ai,0.3000" in lines


def test_campaign_budget_check() -> None:
    from athena.db.tables import Workspace

    with get_sessionmaker().begin() as s:
        ws = Workspace(tenant_id=uuid.UUID(get_settings().tenant_id), name="Budget Bakery")
        s.add(ws)
        s.flush()
        run = PipelineRun(tenant_id=ws.tenant_id, workspace_id=ws.id, kind="campaign", state="producing")
        s.add(run)
        s.flush()
        camp = Campaign(workspace_id=ws.id, name="X", status="briefed", created_by="t", run_id=run.id)
        s.add(camp)
        s.flush()
        ids = (ws.id, camp.id, run.id)
    _spend(str(ids[0]), 200_000, run=ids[2])
    with get_sessionmaker().begin() as s:
        assert check_campaign(s, *ids, 1_000_000).ok  # no budget: no limit
        set_budget(s, ids[0], "campaign", str(ids[1]), 500_000)
    with get_sessionmaker()() as s:
        check = check_campaign(s, *ids, 400_000)
        assert not check.ok and check.spent_usd_micros == 200_000
        assert check_campaign(s, *ids, 300_000).ok
