"""Spend and budgets: the console's Spend view (ADR-0044, ADR-0020, ADR-0033).

Everything comes from ``usage_event``, in USD. Per client for a month: spend against the client-month
budget, split by provider and by step, and each campaign against its budget. Admins set budgets.
The monthly report is a CSV for the agency's own invoicing. Staff only.
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from athena import app_settings
from athena.api.deps import Admin, DbSession, SignedIn, actor_label
from athena.api.routes_clients import find_client, tenant_uuid
from athena.db.tables import (
    AuditEvent,
    Budget,
    Campaign,
    RevisionRound,
    RunEvent,
    StepRun,
    UsageEvent,
    Workspace,
)
from athena.metering.ledger import AGENCY_CAP_KEY, agency_cap, campaign_extra_spend, month_key, set_budget

router = APIRouter(prefix="/api", tags=["spend"])


class Line(BaseModel):
    name: str
    spent_usd: float


class CampaignSpend(BaseModel):
    id: str
    name: str
    spent_usd: float
    budget_usd: float | None = None
    estimate_usd: float | None = Field(default=None, description="The Gate 1 estimate a person approved.")
    rounds: int = 0  # ADR-0054: client revision rounds so far
    rounds_beyond: int = 0  # of them, beyond the client's included rounds


class ClientSpend(BaseModel):
    id: str
    name: str
    spent_usd: float
    budget_usd: float | None = None
    soft_alert_pct: int = 80
    over_soft_alert: bool = False
    by_provider: list[Line] = Field(default_factory=list[Line])
    by_step: list[Line] = Field(default_factory=list[Line])
    campaigns: list[CampaignSpend] = Field(default_factory=list[CampaignSpend])
    rounds: int = 0  # ADR-0054: revision rounds across the client's campaigns in the list
    rounds_beyond: int = 0


class AgencySpend(BaseModel):
    """The agency's own work, attributed to no client (ADR-0058): the assistant off a client page,
    studio pictures and videos, research for the agency."""

    spent_usd: float
    by_provider: list[Line] = Field(default_factory=list[Line])
    by_kind: list[Line] = Field(default_factory=list[Line])


class SpendView(BaseModel):
    month: str
    total_usd: float = Field(description="Spend attributed to clients.")
    budget_usd: float | None
    clients: list[ClientSpend]
    by_provider: list[Line]
    agency: AgencySpend
    all_usd: float = Field(description="Everything on the agency's keys: clients and the agency's own.")
    cap_usd: float | None = Field(default=None, description="The agency's own monthly cap, if set.")
    over_cap_alert: bool = False


class AgencyCapIn(BaseModel):
    amount_usd: float | None = Field(default=None, ge=0, le=1_000_000, description="null removes the cap.")


class BudgetIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    amount_usd: float | None = Field(default=None, ge=0, le=100_000)
    soft_alert_pct: int = Field(default=80, ge=10, le=100)


class CampaignBudgetIn(BaseModel):
    amount_usd: float | None = Field(default=None, ge=0, le=100_000)


def _bounds(month: str) -> tuple[datetime, datetime]:
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=UTC)
    end = (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )
    return start, end


def _usd(micros: int | None) -> float:
    return round((micros or 0) / 1e6, 4)


STEP_LABEL = {
    "brand.interpret": "Brand library",
    "social.analyse": "Brand library",
    "ingest.crawl": "Brand library",
    "brand.measure": "Brand library",
    "social.collect": "Competitors",
    "competitor.sites": "Competitors",
    "competitor.site": "Competitors",
    "competitor.suggest": "Competitors",
    "direct.propose": "Planning",
    "strategy.write": "Planning",
    "calendar.plan": "Planning",
    "plan.concepts": "Planning",
    "copy.write_posts": "Captions",
    "copy.humanise": "Captions",
    "spec.compile": "Art direction",
    "image.generate": "Image generation",
    "qa.check": "Checks",
}


def spend_rows(db: Session, month: str) -> list[tuple[uuid.UUID, str, str, str | None, int]]:
    """(workspace, provider, endpoint, step, cost) for the month's agency-funded calls."""
    start, end = _bounds(month)
    q = (
        select(
            UsageEvent.workspace_id,
            UsageEvent.provider,
            UsageEvent.endpoint,
            StepRun.step,
            UsageEvent.cost_usd_micros,
        )
        .outerjoin(StepRun, StepRun.id == UsageEvent.step_run_id)
        .where(
            UsageEvent.tenant_id == tenant_uuid(),
            UsageEvent.funding_source == "agency",
            UsageEvent.at >= start,
            UsageEvent.at < end,
            UsageEvent.workspace_id.is_not(None),
        )
    )
    return [(r[0], r[1], r[2], r[3], int(r[4])) for r in db.execute(q)]  # type: ignore[misc]


def agency_rows(db: Session, month: str) -> list[tuple[str, str, str | None, int]]:
    """(provider, endpoint, step, cost) for the month's agency-funded calls attributed to no client."""
    start, end = _bounds(month)
    q = (
        select(UsageEvent.provider, UsageEvent.endpoint, StepRun.step, UsageEvent.cost_usd_micros)
        .outerjoin(StepRun, StepRun.id == UsageEvent.step_run_id)
        .where(
            UsageEvent.tenant_id == tenant_uuid(),
            UsageEvent.funding_source == "agency",
            UsageEvent.at >= start,
            UsageEvent.at < end,
            UsageEvent.workspace_id.is_(None),
        )
    )
    return [(r[0], r[1], r[2], int(r[3])) for r in db.execute(q)]  # type: ignore[misc]


def _group(pairs: list[tuple[str, int]]) -> list[Line]:
    totals: dict[str, int] = {}
    for k, v in pairs:
        totals[k] = totals.get(k, 0) + v
    return [Line(name=k, spent_usd=_usd(v)) for k, v in sorted(totals.items(), key=lambda kv: -kv[1])]


def step_label(step: str | None, endpoint: str) -> str:
    if step:
        return STEP_LABEL.get(step, step)
    if endpoint.startswith("image/"):
        return "Image generation"
    if endpoint.startswith("video/"):
        return "Video generation"
    if endpoint in ("search", "extract"):
        return "Web search"
    return "Requests (briefs, assistant, suggestions)"


@router.get("/spend", response_model=SpendView)
def get_spend(
    db: DbSession, _: SignedIn, month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$")
) -> SpendView:
    month = month or month_key(datetime.now(UTC))
    rows = spend_rows(db, month)
    clients: list[ClientSpend] = []
    for ws in db.scalars(
        select(Workspace).where(Workspace.tenant_id == tenant_uuid()).order_by(Workspace.name)
    ):
        mine = [r for r in rows if r[0] == ws.id]
        budget = db.scalars(
            select(Budget).where(
                Budget.workspace_id == ws.id, Budget.scope == "workspace_month", Budget.period == month
            )
        ).first()
        spent = sum(r[4] for r in mine)
        camps: list[CampaignSpend] = []
        for c in db.scalars(
            select(Campaign).where(
                Campaign.workspace_id == ws.id, Campaign.deleted_at.is_(None), Campaign.run_id.is_not(None)
            )
        ):
            cs = int(
                db.scalar(
                    select(func.coalesce(func.sum(UsageEvent.cost_usd_micros), 0)).where(
                        UsageEvent.run_id == c.run_id
                    )
                )
                or 0
            ) + campaign_extra_spend(db, c.id, c.run_id)
            cb = db.scalar(
                select(Budget.amount_usd_micros).where(
                    Budget.workspace_id == ws.id, Budget.scope == "campaign", Budget.period == str(c.id)
                )
            )
            est = db.scalars(
                select(RunEvent.data)
                .where(RunEvent.run_id == c.run_id, RunEvent.event == "gate1_approved")
                .order_by(RunEvent.id.desc())
                .limit(1)
            ).first()
            estimate = (est or {}).get("estimate_usd_micros")
            numbers = list(db.scalars(select(RevisionRound.number).where(RevisionRound.campaign_id == c.id)))
            camps.append(
                CampaignSpend(
                    id=str(c.id),
                    name=c.name,
                    spent_usd=_usd(cs),
                    budget_usd=_usd(cb) if cb is not None else None,
                    estimate_usd=_usd(int(estimate)) if isinstance(estimate, int | float) else None,
                    rounds=len(numbers),
                    rounds_beyond=sum(1 for n in numbers if n > ws.round_allowance),
                )
            )
        clients.append(
            ClientSpend(
                id=str(ws.id),
                name=ws.name,
                spent_usd=_usd(spent),
                budget_usd=_usd(budget.amount_usd_micros) if budget else None,
                soft_alert_pct=budget.soft_alert_pct if budget else 80,
                over_soft_alert=bool(
                    budget and spent * 100 >= budget.amount_usd_micros * budget.soft_alert_pct
                ),
                by_provider=_group([(r[1], r[4]) for r in mine]),
                by_step=_group([(step_label(r[3], r[2]), r[4]) for r in mine]),
                campaigns=camps,
                rounds=sum(x.rounds for x in camps),
                rounds_beyond=sum(x.rounds_beyond for x in camps),
            )
        )
    budgets = [c.budget_usd for c in clients if c.budget_usd is not None]
    own = agency_rows(db, month)
    client_total = sum(r[4] for r in rows)
    own_total = sum(r[3] for r in own)
    cap = agency_cap(db)
    return SpendView(
        month=month,
        total_usd=_usd(client_total),
        budget_usd=round(sum(budgets), 2) if budgets else None,
        clients=clients,
        by_provider=_group([(r[1], r[4]) for r in rows] + [(r[0], r[3]) for r in own]),
        agency=AgencySpend(
            spent_usd=_usd(own_total),
            by_provider=_group([(r[0], r[3]) for r in own]),
            by_kind=_group([(step_label(r[2], r[1]), r[3]) for r in own]),
        ),
        all_usd=_usd(client_total + own_total),
        cap_usd=_usd(cap) if cap is not None else None,
        over_cap_alert=bool(cap and (client_total + own_total) * 100 >= cap * 80),
    )


@router.put("/spend/agency-cap", response_model=SpendView)
def put_agency_cap(body: AgencyCapIn, db: DbSession, who: Admin) -> SpendView:
    """The agency's own monthly cap on everything spent on its keys (ADR-0058). null removes it."""
    actor = actor_label(who)
    if body.amount_usd is None:
        app_settings.reset(db, AGENCY_CAP_KEY)
    else:
        app_settings.save(db, AGENCY_CAP_KEY, round(body.amount_usd * 1_000_000), actor)
    db.add(
        AuditEvent(
            actor=actor, action="spend.agency_cap", target="agency", detail={"amount_usd": body.amount_usd}
        )
    )
    db.flush()
    return get_spend(db, who, None)


@router.put("/clients/{client_id}/budget", response_model=SpendView)
def put_client_budget(client_id: str, body: BudgetIn, db: DbSession, who: Admin) -> SpendView:
    ws = find_client(db, client_id)
    micros = None if body.amount_usd is None else round(body.amount_usd * 1_000_000)
    set_budget(db, ws.id, "workspace_month", body.month, micros, body.soft_alert_pct)
    db.add(
        AuditEvent(
            actor=actor_label(who),
            action="budget.set",
            target=str(ws.id),
            detail={
                "month": body.month,
                "amount_usd": body.amount_usd,
                "soft_alert_pct": body.soft_alert_pct,
            },
        )
    )
    db.commit()
    return get_spend(db, who, body.month)  # type: ignore[arg-type]


@router.put("/campaigns/{campaign_id}/budget", response_model=SpendView)
def put_campaign_budget(campaign_id: str, body: CampaignBudgetIn, db: DbSession, who: Admin) -> SpendView:
    try:
        c = db.get(Campaign, uuid.UUID(campaign_id))
    except ValueError:
        c = None
    ws = db.get(Workspace, c.workspace_id) if c else None
    if c is None or ws is None or ws.tenant_id != tenant_uuid():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such campaign.")
    micros = None if body.amount_usd is None else round(body.amount_usd * 1_000_000)
    set_budget(db, ws.id, "campaign", str(c.id), micros)
    db.add(
        AuditEvent(
            actor=actor_label(who),
            action="budget.campaign",
            target=str(c.id),
            detail={"amount_usd": body.amount_usd},
        )
    )
    db.commit()
    return get_spend(db, who, None)  # type: ignore[arg-type]


@router.get("/spend/report.csv")
def spend_report(
    db: DbSession, _: SignedIn, month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$")
) -> Response:
    """The monthly cost-per-client report (ADR-0044): one line per client, step kind and provider."""
    month = month or month_key(datetime.now(UTC))
    names = {
        ws.id: ws.name for ws in db.scalars(select(Workspace).where(Workspace.tenant_id == tenant_uuid()))
    }
    totals: dict[tuple[str, str, str], int] = {}
    for wid, provider, endpoint, step, cost in spend_rows(db, month):
        key = (names.get(wid, str(wid)), step_label(step, endpoint), provider)
        totals[key] = totals.get(key, 0) + cost
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["month", "client", "work", "provider", "spend_usd"])
    for (client, work, provider), cost in sorted(totals.items()):
        w.writerow([month, client, work, provider, f"{cost / 1e6:.4f}"])
    return Response(
        out.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="athena-spend-{month}.csv"'},
    )
