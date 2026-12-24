"""Always-on campaigns (ADR-0029): one plan a month on the same pipeline, without repeating itself.

A month is its own run linked to the campaign, so its costs and approvals stay separate. It reuses
the campaign's latest strategy (no strategy pick) and starts at the calendar for that month; the
concept planner sees the hooks of the last three months, and a deterministic word-overlap check
flags any post that is close to one of them. A worker starts next month's plan ten days before the
month begins; nothing is made before a person approves Gate 1 (or auto mode does, ADR-0034).
"""

from __future__ import annotations

import calendar
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.artifacts import NewArtifact, write_artifact
from athena.db.tables import Artifact, AuditEvent, Campaign, CampaignMonth, PipelineRun, Workspace
from athena.orchestration import engine

LEAD_DAYS = 10
SIMILAR = 0.6
WORKING = {"directing", "strategising", "calendaring", "planning", "humanising", "writing_posts", "producing"}


def month_range(month: str) -> tuple[date, date]:
    y, m = (int(x) for x in month.split("-"))
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def next_month(today: date) -> str:
    first = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
    return first.strftime("%Y-%m")


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def similarity(a: str, b: str) -> float:
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


def earlier_posts(db: Session, campaign_id: uuid.UUID, before: str, months: int = 3) -> list[tuple[str, str]]:
    """(month, "hook: angle") of the posts planned in the campaign's last ``months`` months."""
    from athena.steps.planning import latest_concepts

    rows = db.scalars(
        select(CampaignMonth)
        .where(CampaignMonth.campaign_id == campaign_id, CampaignMonth.month < before)
        .order_by(CampaignMonth.month.desc())
        .limit(months)
    ).all()
    out: list[tuple[str, str]] = []
    for row in rows:
        arts = list(
            db.scalars(
                select(Artifact)
                .where(Artifact.run_id == row.run_id, Artifact.kind == "Concept")
                .order_by(Artifact.created_at)
            )
        )
        out += [(row.month, f"{c.hook}: {c.angle}") for c in latest_concepts(arts)]
    return out


def start_month(db: Session, c: Campaign, ws: Workspace, month: str, actor: str) -> list[uuid.UUID]:
    """Plan one month with the campaign's latest strategy. Commits; returns the step runs to enqueue."""
    from athena.metering.ledger import check_workspace_month, month_key
    from athena.steps.planning import PlanRequest, planning_config

    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Give the month as YYYY-MM.")
    if db.get(CampaignMonth, (c.id, month)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{month} is already planned for this campaign.")
    current = db.get(PipelineRun, c.run_id) if c.run_id else None
    if current is not None and current.state in WORKING:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Athena is still working on this campaign. Wait for it."
        )
    strategy = None
    if current is not None:
        strategy = db.scalars(
            select(Artifact)
            .where(Artifact.run_id == current.id, Artifact.kind == "CampaignStrategy")
            .order_by(Artifact.created_at.desc())
            .limit(1)
        ).first()
    if strategy is None or c.brief_artifact_id is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Plan the campaign and pick its direction once before planning by month.",
        )
    estimate = round(planning_config().estimate_usd * 1_000_000)
    month_check = check_workspace_month(db, ws.id, month_key(datetime.now(UTC)), estimate)
    if not month_check.ok:
        raise HTTPException(status.HTTP_409_CONFLICT, month_check.refusal(ws.name))
    if c.mode != "always_on":
        c.mode = "always_on"
        if (
            current is not None
            and not db.scalars(select(CampaignMonth).where(CampaignMonth.campaign_id == c.id)).first()
        ):
            # The run that set the strategy counts as the first month of the series.
            req = db.scalars(
                select(Artifact).where(Artifact.run_id == current.id, Artifact.kind == "PlanRequest").limit(1)
            ).first()
            first = str(req.body.get("start", ""))[:7] if req else ""
            if first and first != month:
                db.add(CampaignMonth(campaign_id=c.id, month=first, run_id=current.id, started_by=actor))
    start, end = month_range(month)
    run_id, applied = engine.start_run(db, "campaign", workspace_id=ws.id, event="reuse")
    producer = actor if actor.startswith("auto:") else f"staff:{actor}"
    plan = PlanRequest(
        campaign_id=str(c.id),
        brief_artifact_id=str(c.brief_artifact_id),
        start=start.isoformat(),
        end=end.isoformat(),
        cadence={},
        requested_by=actor,
    )
    # ADR-0062: the confirmed alignment carries over, so each month's captions are checked against it.
    alignment = db.scalars(
        select(Artifact)
        .where(Artifact.run_id == strategy.run_id, Artifact.kind == "StrategyAlignment")
        .order_by(Artifact.created_at.desc())
        .limit(1)
    ).first()
    carried: list[tuple[str, dict[str, Any], dict[uuid.UUID, str]]] = [
        ("PlanRequest", plan.model_dump(mode="json"), {c.brief_artifact_id: "brief"}),
        ("CampaignStrategy", strategy.body, {strategy.artifact_id: "reused"}),
    ]
    if alignment is not None:
        carried.append(("StrategyAlignment", alignment.body, {alignment.artifact_id: "reused"}))
    # ADR-0061: the competitor findings the strategy was written from carry over too (ADR-0031).
    evidence = db.scalars(
        select(Artifact)
        .where(Artifact.run_id == strategy.run_id, Artifact.kind == "CompetitorEvidence")
        .order_by(Artifact.created_at.desc())
        .limit(1)
    ).first()
    if evidence is not None:
        carried.append(("CompetitorEvidence", evidence.body, {evidence.artifact_id: "reused"}))
    for kind, body, inputs in carried:
        write_artifact(
            db,
            NewArtifact(kind=kind, body=body, inputs=inputs),
            tenant_id=ws.tenant_id,
            producer=producer,
            workspace_id=ws.id,
            run_id=run_id,
        )
    db.add(CampaignMonth(campaign_id=c.id, month=month, run_id=run_id, started_by=actor))
    c.run_id = run_id
    c.updated_at = datetime.now(UTC)
    db.add(
        AuditEvent(
            actor=actor,
            action="campaign.month",
            target=str(c.id),
            detail={"month": month, "client": str(ws.id)},
        )
    )
    db.commit()
    return list(applied.all_step_run_ids())


def start_due(db: Session, now: datetime | None = None) -> tuple[list[uuid.UUID], list[str]]:
    """Start next month's plan for every always-on campaign, ``LEAD_DAYS`` before the month begins."""
    today = (now or datetime.now(UTC)).date()
    month = next_month(today)
    if (month_range(month)[0] - today).days > LEAD_DAYS:
        return [], []
    step_runs: list[uuid.UUID] = []
    done: list[str] = []
    for c in db.scalars(select(Campaign).where(Campaign.mode == "always_on", Campaign.deleted_at.is_(None))):
        if db.get(CampaignMonth, (c.id, month)) is not None:
            continue
        ws = db.get(Workspace, c.workspace_id)
        if ws is None or ws.archived:
            continue
        try:
            step_runs += start_month(db, c, ws, month, "auto:always-on")
        except HTTPException as e:
            db.rollback()
            done.append(f"{c.name}: {month} waits: {e.detail}")
            continue
        done.append(f"{c.name}: {month} plan started")
    return step_runs, done
