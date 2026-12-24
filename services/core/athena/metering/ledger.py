"""Usage ledger (ADR-0020, ADR-0044): every metered external call is captured once, in USD micros.

``capture`` is idempotent on its key, so a step that is retried after a crash records each paid
call exactly once, provided it reuses the same call key (``StepContext.call_key``) and the provider
honours it or the step does not repeat a call it has already captured.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from athena.db.tables import Budget, UsageEvent

# ADR-0028: every generation call names who pays. There is no default and no silent switch.
# agency: Athena pays (USD). client: a client-connected account (not built). person_higgsfield: the
# signed-in person's own Higgsfield plan through MCP, in plan credits, never USD (ADR-0074).
FundingSource = Literal["agency", "client", "person_higgsfield"]


@dataclass(frozen=True)
class Usage:
    idempotency_key: str
    tenant_id: uuid.UUID
    provider: str
    endpoint: str
    units: int
    unit_type: str
    cost_usd_micros: int
    funding_source: FundingSource
    workspace_id: uuid.UUID | None = None
    run_id: uuid.UUID | None = None
    step_run_id: uuid.UUID | None = None
    campaign_id: uuid.UUID | None = None


def capture(session: Session, usage: Usage) -> bool:
    """Record one metered call. Returns False when the key was already captured (a retry)."""
    if usage.cost_usd_micros < 0 or usage.units < 0:
        raise ValueError("usage cannot be negative")
    stmt = (
        insert(UsageEvent)
        .values(
            idempotency_key=usage.idempotency_key,
            tenant_id=usage.tenant_id,
            workspace_id=usage.workspace_id,
            run_id=usage.run_id,
            step_run_id=usage.step_run_id,
            campaign_id=usage.campaign_id,
            provider=usage.provider,
            endpoint=usage.endpoint,
            units=usage.units,
            unit_type=usage.unit_type,
            cost_usd_micros=usage.cost_usd_micros,
            funding_source=usage.funding_source,
        )
        .on_conflict_do_nothing(index_elements=[UsageEvent.idempotency_key])
        .returning(UsageEvent.id)
    )
    captured = session.execute(stmt).first() is not None
    from opentelemetry import trace  # ADR-0021: each metered call shows on the step's trace

    trace.get_current_span().add_event(
        "usage",
        {
            "provider": usage.provider,
            "endpoint": usage.endpoint,
            "units": usage.units,
            "unit_type": usage.unit_type,
            "cost_usd_micros": usage.cost_usd_micros,
            "funding_source": usage.funding_source,
            "captured": captured,
        },
    )
    return captured


def month_key(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m")


def workspace_month_spend(session: Session, workspace_id: uuid.UUID, month: str) -> int:
    """Agency-funded spend for one client workspace in a calendar month (UTC), in USD micros."""
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=UTC)
    end = (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )
    total = session.scalar(
        select(func.coalesce(func.sum(UsageEvent.cost_usd_micros), 0)).where(
            UsageEvent.workspace_id == workspace_id,
            UsageEvent.funding_source == "agency",
            UsageEvent.at >= start,
            UsageEvent.at < end,
        )
    )
    return int(total or 0)


@dataclass(frozen=True)
class BudgetCheck:
    ok: bool
    spent_usd_micros: int
    estimate_usd_micros: int
    budget_usd_micros: int | None
    soft_alert: bool
    # Which limit this is (ADR-0058): the client's month, a campaign, or the agency's own monthly cap.
    scope: str = "client"

    def refusal(self, client_name: str = "The client") -> str:
        """What staff read when the check fails: names the limit that was hit."""
        if self.scope == "agency":
            return (
                f"This would pass the agency's own spending cap for the month "
                f"(US${(self.budget_usd_micros or 0) / 1e6:.2f}; US${self.spent_usd_micros / 1e6:.2f} spent, "
                f"this needs up to US${self.estimate_usd_micros / 1e6:.2f}). Nothing was spent. "
                "An admin can raise or remove the cap on the Spend page."
            )
        if self.scope == "campaign":
            return "The campaign's budget is used up. Nothing was spent."
        return f"{client_name}'s budget for this month is used up. Nothing was spent."

    @property
    def remaining_usd_micros(self) -> int | None:
        if self.budget_usd_micros is None:
            return None
        return self.budget_usd_micros - self.spent_usd_micros


AGENCY_CAP_KEY = "spend.agency_month_cap_usd_micros"


def tenant_month_spend(session: Session, tenant_id: uuid.UUID, month: str) -> int:
    """Everything on the agency's own keys in a calendar month (UTC): every client and none."""
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=UTC)
    end = (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )
    total = session.scalar(
        select(func.coalesce(func.sum(UsageEvent.cost_usd_micros), 0)).where(
            UsageEvent.tenant_id == tenant_id,
            UsageEvent.funding_source == "agency",
            UsageEvent.at >= start,
            UsageEvent.at < end,
        )
    )
    return int(total or 0)


def agency_cap(session: Session) -> int | None:
    """The agency's optional monthly cap on its own spend, in USD micros (ADR-0058). None: no cap."""
    from athena.app_settings import saved

    row = saved(session, AGENCY_CAP_KEY)
    return int(row.value) if row is not None and row.value is not None else None


def check_agency_month(session: Session, month: str, estimate_usd_micros: int) -> BudgetCheck:
    """The agency's own cap: all its spend this month plus the estimate. Passes when no cap is set."""
    from athena.config import get_settings

    cap = agency_cap(session)
    spent = tenant_month_spend(session, uuid.UUID(get_settings().tenant_id), month)
    if cap is None:
        return BudgetCheck(True, spent, estimate_usd_micros, None, False, "agency")
    after = spent + estimate_usd_micros
    return BudgetCheck(after <= cap, spent, estimate_usd_micros, cap, after * 100 >= cap * 80, "agency")


def check_workspace_month(
    session: Session, workspace_id: uuid.UUID, month: str, estimate_usd_micros: int
) -> BudgetCheck:
    """The client-month budget check every spend-heavy step passes first (ADR-0044), and then the
    agency's own cap (ADR-0058). The first limit that fails is returned, so its message names it.

    No budget row means no limit has been set: the check passes and the console shows it as unset.
    """
    client = _client_month(session, workspace_id, month, estimate_usd_micros)
    if not client.ok:
        return client
    agency = check_agency_month(session, month, estimate_usd_micros)
    return agency if not agency.ok else client


def _client_month(
    session: Session, workspace_id: uuid.UUID, month: str, estimate_usd_micros: int
) -> BudgetCheck:
    spent = workspace_month_spend(session, workspace_id, month)
    budget = session.scalars(
        select(Budget).where(
            Budget.workspace_id == workspace_id, Budget.scope == "workspace_month", Budget.period == month
        )
    ).first()
    if budget is None:
        return BudgetCheck(True, spent, estimate_usd_micros, None, False)
    after = spent + estimate_usd_micros
    return BudgetCheck(
        ok=after <= budget.amount_usd_micros,
        spent_usd_micros=spent,
        estimate_usd_micros=estimate_usd_micros,
        budget_usd_micros=budget.amount_usd_micros,
        soft_alert=after * 100 >= budget.amount_usd_micros * budget.soft_alert_pct,
    )


def run_spend(session: Session, run_id: uuid.UUID) -> int:
    """Agency-funded spend of one run (a campaign's plan and its production), in USD micros."""
    total = session.scalar(
        select(func.coalesce(func.sum(UsageEvent.cost_usd_micros), 0)).where(
            UsageEvent.run_id == run_id, UsageEvent.funding_source == "agency"
        )
    )
    return int(total or 0)


def campaign_extra_spend(session: Session, campaign_id: uuid.UUID, run_id: uuid.UUID | None) -> int:
    """Spend attributed to a campaign outside its run, e.g. studio pictures and videos (ADR-0058)."""
    q = select(func.coalesce(func.sum(UsageEvent.cost_usd_micros), 0)).where(
        UsageEvent.campaign_id == campaign_id, UsageEvent.funding_source == "agency"
    )
    if run_id is not None:
        q = q.where((UsageEvent.run_id.is_(None)) | (UsageEvent.run_id != run_id))
    return int(session.scalar(q) or 0)


def check_campaign(
    session: Session,
    workspace_id: uuid.UUID,
    campaign_id: uuid.UUID,
    run_id: uuid.UUID | None,
    estimate_usd_micros: int,
) -> BudgetCheck:
    """The campaign budget check (ADR-0044): its run's spend, and spend attributed to the campaign
    outside the run (ADR-0058), plus the estimate, against its budget."""
    spent = (run_spend(session, run_id) if run_id else 0) + campaign_extra_spend(session, campaign_id, run_id)
    budget = session.scalars(
        select(Budget).where(
            Budget.workspace_id == workspace_id, Budget.scope == "campaign", Budget.period == str(campaign_id)
        )
    ).first()
    if budget is None:
        return BudgetCheck(True, spent, estimate_usd_micros, None, False, "campaign")
    after = spent + estimate_usd_micros
    return BudgetCheck(
        ok=after <= budget.amount_usd_micros,
        spent_usd_micros=spent,
        estimate_usd_micros=estimate_usd_micros,
        budget_usd_micros=budget.amount_usd_micros,
        soft_alert=after * 100 >= budget.amount_usd_micros * budget.soft_alert_pct,
        scope="campaign",
    )


def set_budget(
    session: Session,
    workspace_id: uuid.UUID,
    scope: str,
    period: str,
    amount_usd_micros: int | None,
    soft_alert_pct: int = 80,
) -> None:
    """Create, change or remove (None) a budget. Budgets are settings, so they are edited in place."""
    row = session.scalars(
        select(Budget).where(
            Budget.workspace_id == workspace_id, Budget.scope == scope, Budget.period == period
        )
    ).first()
    if amount_usd_micros is None:
        if row is not None:
            session.delete(row)
        return
    if row is None:
        row = Budget(
            workspace_id=workspace_id, scope=scope, period=period, amount_usd_micros=amount_usd_micros
        )
        session.add(row)
    row.amount_usd_micros, row.soft_alert_pct = amount_usd_micros, soft_alert_pct
