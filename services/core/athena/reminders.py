"""Gate reminders (ADR-0016): an email when a campaign has waited for a person 2 and 7 days.

Gates never time out into a decision; a reminder only says what is waiting and links to it. Each
reminder goes once per campaign, waiting state and threshold: an audit event records it, and the
email's idempotency key stops a retried sweep from sending it twice. It goes to the admins in the
staff allow-list and to whoever holds the stage (ADR-0042), or, with nobody named, to staff
assigned to that client (ADR-0032); never to the client.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.assignees import assigned, holder
from athena.config import get_settings
from athena.db.tables import (
    AppUser,
    AuditEvent,
    Budget,
    Campaign,
    PipelineRun,
    RunEvent,
    StaffAssignment,
    Workspace,
)
from athena.metering.ledger import check_campaign, check_workspace_month, month_key
from athena.orchestration import engine
from athena.suggestions import _WAITING  # pyright: ignore[reportPrivateUsage]
from athena.tools import email as mail

ACTION = "gate.reminder"


@dataclass
class Sent:
    sent: list[str] = field(default_factory=list[str])
    skipped: list[str] = field(default_factory=list[str])


def thresholds() -> list[int]:
    return sorted({int(d) for d in get_settings().reminder_after_days.split(",") if d.strip()})


def _admins(db: Session) -> set[str]:
    """The active admins' email addresses (ADR-0080: the Team page is the list of people)."""
    rows = db.scalars(select(AppUser).where(AppUser.role == "admin", AppUser.is_active.is_(True)))
    return {u.username.lower() for u in rows if "@" in u.username}


def recipients(db: Session, ws: Workspace, run: PipelineRun | None = None) -> list[str]:
    """Admins, plus whoever holds the stage (ADR-0042) or, with nobody named, staff on the client."""
    admins = _admins(db)
    named = holder(db, ws, run).users if run is not None else []
    if named:
        return sorted(admins | {u.username.lower() for u in named if "@" in u.username})
    assigned = {
        u.username.lower()
        for u in db.scalars(
            select(AppUser)
            .join(StaffAssignment, StaffAssignment.user_id == AppUser.id)
            .where(StaffAssignment.workspace_id == ws.id, AppUser.is_active.is_(True))
        )
        if "@" in u.username
    }
    return sorted(admins | assigned)


def _link(campaign_id: uuid.UUID) -> str:
    base = get_settings().public_url.rstrip("/")
    return f"{base}/campaigns/view/?id={campaign_id}" if base else f"/campaigns/view/?id={campaign_id}"


def due(db: Session, now: datetime) -> list[tuple[Campaign, Workspace, PipelineRun, int]]:
    """Campaigns waiting for a person past a threshold whose reminder has not gone yet."""
    out: list[tuple[Campaign, Workspace, PipelineRun, int]] = []
    for c, run in db.execute(
        select(Campaign, PipelineRun)
        .join(PipelineRun, PipelineRun.id == Campaign.run_id)
        .where(Campaign.deleted_at.is_(None), PipelineRun.state.in_(list(_WAITING)))
    ).tuples():
        ws = db.get(Workspace, c.workspace_id)
        if ws is None or ws.archived:
            continue
        waited = (now - run.updated_at).days
        passed = [d for d in thresholds() if waited >= d]
        if not passed:
            continue
        since = run.updated_at.isoformat()
        done = {
            int(e.detail.get("days", 0))
            for e in db.scalars(
                select(AuditEvent).where(AuditEvent.action == ACTION, AuditEvent.target == str(c.id))
            )
            if e.detail and e.detail.get("state") == run.state and e.detail.get("since") == since
        }
        todo = [d for d in passed if d not in done]
        if todo:
            out.append((c, ws, run, max(todo)))  # one email, for the longest wait not yet sent
    return out


def sweep(db: Session, now: datetime | None = None) -> Sent:
    """Send the reminders that are due (the worker, once a day). Without a Resend key, nothing."""
    now = now or datetime.now(UTC)
    result = Sent()
    if not mail.has_key(db):
        return result
    for c, ws, run, days in due(db, now):
        to = recipients(db, ws, run)
        if not to:
            result.skipped.append(f"{c.name}: nobody to tell")
            continue
        since = run.updated_at.isoformat()
        waiting = _WAITING[run.state]
        message = mail.Email(
            to=to,
            subject=f"{ws.name}: {c.name} has waited {days} days for you",
            text=(
                f"{c.name} for {ws.name} has been waiting {days} days for someone to {waiting}.\n\n"
                f"Open it: {_link(c.id)}\n\n"
                "Nothing moves on until a person decides; Athena never decides a gate by itself.\n"
                "Athena"
            ),
            key=f"gate-reminder/{c.id}/{run.state}/{since}/{days}",
        )
        try:
            mail.send(db, message, tenant_id=run.tenant_id, workspace_id=ws.id, campaign_id=c.id)
        except mail.EmailError as exc:
            result.skipped.append(f"{c.name}: {exc}")
            continue
        db.add(
            AuditEvent(
                actor="athena",
                action=ACTION,
                target=str(c.id),
                detail={"state": run.state, "since": since, "days": days, "to": len(to)},
            )
        )
        db.commit()
        result.sent.append(f"{c.name} ({days} days)")
    return result


RESUME = {
    "awaiting_alignment": "resume_alignment",
    "awaiting_strategy_pick": "resume_strategy_pick",
    "awaiting_gate_1": "resume_gate_1",
    "awaiting_gate_2": "resume_gate_2",
}


def archive_idle(db: Session, now: datetime | None = None) -> list[str]:
    """ADR-0016: a campaign that has waited for a person past ``archive_after_days`` is archived.

    Its artifacts stay; the campaign page offers Resume, which puts it back where it was waiting.
    """
    now = now or datetime.now(UTC)
    days = get_settings().archive_after_days
    done: list[str] = []
    for c, run in db.execute(
        select(Campaign, PipelineRun)
        .join(PipelineRun, PipelineRun.id == Campaign.run_id)
        .where(Campaign.deleted_at.is_(None), PipelineRun.state.in_(list(RESUME)))
    ).tuples():
        waited = (now - run.updated_at).days
        if waited < days:
            continue
        was = run.state
        engine.apply_run_event(db, run.id, "idle_timeout", data={"waited_days": waited, "by": "athena"})
        db.commit()
        done.append(f"{c.name} ({waited} days at {was})")
    return done


def resume_event(db: Session, run_id: object) -> str | None:
    """The event that puts an archived run back where it was waiting, from its archive event."""
    last = db.scalars(
        select(RunEvent)
        .where(RunEvent.run_id == run_id, RunEvent.event == "idle_timeout")
        .order_by(RunEvent.id.desc())
        .limit(1)
    ).first()
    return RESUME.get(last.from_state or "") if last else None


# --- ADR-0044: the soft budget alert, once per threshold crossing ---------------------------------

BUDGET_ALERT = "budget.soft_alert"


def _budget_people(db: Session, ws: Workspace) -> list[str]:
    """The client's internal stage holders (ADR-0042) and the admins; with nobody named, its staff."""
    admins = _admins(db)
    named = [u.username.lower() for u in assigned(db, ws, "internal") if "@" in u.username]
    if named:
        return sorted(admins | set(named))
    return recipients(db, ws)


def budget_alerts(db: Session, now: datetime | None = None) -> Sent:
    """Email once when a client's month or a campaign passes its budget's alert share (80 % unless
    changed). Without a Resend key, nothing; the Spend page shows the same warning either way."""
    now = now or datetime.now(UTC)
    result = Sent()
    if not mail.has_key(db):
        return result
    month = month_key(now)
    for b in db.scalars(select(Budget).where(Budget.scope.in_(("workspace_month", "campaign")))):
        ws = db.get(Workspace, b.workspace_id)
        if ws is None or ws.archived:
            continue
        if b.scope == "workspace_month":
            if b.period != month:
                continue
            check = check_workspace_month(db, ws.id, month, 0)
            what, link = f"{ws.name}'s budget for {month}", "/spend/"
        else:
            try:
                camp = db.get(Campaign, uuid.UUID(b.period))
            except ValueError:
                camp = None
            if camp is None or camp.deleted_at is not None:
                continue
            check = check_campaign(db, ws.id, camp.id, camp.run_id, 0)
            what, link = f"the budget for {camp.name} ({ws.name})", f"/campaigns/view/?id={camp.id}"
        if not check.soft_alert or check.budget_usd_micros is None:
            continue
        key = f"{b.id}:{b.amount_usd_micros}:{b.soft_alert_pct}"  # a raised budget can alert again
        if db.scalars(
            select(AuditEvent).where(AuditEvent.action == BUDGET_ALERT, AuditEvent.target == key)
        ).first():
            continue
        to = _budget_people(db, ws)
        if not to:
            result.skipped.append(f"{what}: nobody to tell")
            continue
        spent, budget = check.spent_usd_micros / 1e6, check.budget_usd_micros / 1e6
        base = get_settings().public_url.rstrip("/")
        message = mail.Email(
            to=to,
            subject=f"{ws.name}: {round(100 * spent / budget)} % of {what.split(' (')[0]} is spent",
            text=(
                f"US${spent:.2f} of {what} (US${budget:.2f}) is spent, "
                f"past the {b.soft_alert_pct} % alert.\n\n"
                f"Open it: {base}{link}\n\n"
                "Work stops before it would pass the budget; an admin can raise it on the Spend page.\n"
                "Athena"
            ),
            key=f"budget-alert/{key}",
        )
        try:
            mail.send(db, message, tenant_id=ws.tenant_id, workspace_id=ws.id)
        except mail.EmailError as exc:
            result.skipped.append(f"{what}: {exc}")
            continue
        db.add(
            AuditEvent(
                actor="athena", action=BUDGET_ALERT, target=key, detail={"spent_usd": spent, "to": len(to)}
            )
        )
        db.commit()
        result.sent.append(what)
    return result
