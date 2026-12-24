"""Planning a briefed campaign: start the plan, then the strategy pick (ADR-0029, ADR-0016).

POST /api/campaigns/{id}/plan starts a ``campaign`` run from ``created`` on ``plan``: directions,
then a person picks at the strategy pick, then strategy, calendar, concepts and copy run to Gate 1.
The client-month budget check runs first with the planning estimate (ADR-0044).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.routes_campaigns import _campaign, _detail  # pyright: ignore[reportPrivateUsage]
from athena.artifacts import NewArtifact, write_artifact
from athena.competitors import evidence_for
from athena.db.tables import Artifact, AuditEvent, PipelineRun
from athena.metering.ledger import check_workspace_month, month_key
from athena.orchestration import engine
from athena.orchestration.definitions import get_machine
from athena.schemas.api import CampaignDetail, MonthStart, PickRequest, PlanStart, RerunRequest
from athena.schemas.brief import Brief
from athena.schemas.planning import (
    CampaignStrategy,
    ContentCalendar,
    CreativeDirections,
    StrategyAlignment,
    StrategyPick,
)
from athena.steps.planning import PlanRequest, planning_config

router = APIRouter(prefix="/api", tags=["campaigns"])

WORKING = {
    "researching",
    "aligning",
    "directing",
    "strategising",
    "calendaring",
    "restrategising",
    "recalendaring",
    "planning",
    "humanising",
    "writing_posts",
    "producing",
    "assembling",
    "exporting",
}
ISO = re.compile(r"\d{4}-\d{2}-\d{2}")
MAX_DAYS = 92


def _enqueue(ids: Iterable[uuid.UUID]) -> None:
    from athena.orchestration.queue import enqueue_step

    enqueue_step(ids)


enqueue: Callable[[Iterable[uuid.UUID]], None] = _enqueue  # tests replace this


def plan_dates(brief: Brief, body: PlanStart, today: date) -> tuple[date, date]:
    """The plan's dates: what staff gave, else the brief's ISO dates, else the next few weeks."""
    found = sorted(date.fromisoformat(m) for d in brief.dates for m in ISO.findall(d.date))
    weeks = planning_config().default_weeks
    start = body.start or (found[0] if found else today + timedelta(days=(7 - today.weekday()) % 7 or 7))
    end = body.end or (found[-1] if len(found) > 1 else start + timedelta(days=weeks * 7 - 1))
    if end < start:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The end date is before the start date.")
    if (end - start).days > MAX_DAYS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Plan at most {MAX_DAYS} days at a time, or plan it month by month (always-on).",
        )
    return start, end


@router.post(
    "/campaigns/{campaign_id}/plan", response_model=CampaignDetail, status_code=status.HTTP_202_ACCEPTED
)
def start_plan(campaign_id: str, body: PlanStart, db: DbSession, who: SignedIn) -> CampaignDetail:
    c, ws = _campaign(db, campaign_id)
    if c.status != "briefed" or c.brief_artifact_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Confirm the brief first.")
    if c.run_id is not None:
        old = db.get(PipelineRun, c.run_id)
        if old is not None and old.state in WORKING:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "A plan is being made for this campaign. Wait for it."
            )
        if old is not None and old.state not in get_machine("campaign").final:
            engine.apply_run_event(db, old.id, "cancel", data={"reason": "planned again"})
    estimate = round(planning_config().estimate_usd * 1_000_000)
    month_check = check_workspace_month(db, ws.id, month_key(datetime.now(UTC)), estimate)
    if not month_check.ok:
        raise HTTPException(status.HTTP_409_CONFLICT, month_check.refusal(ws.name))
    brief_art = db.get_one(Artifact, c.brief_artifact_id)
    brief = Brief.model_validate(brief_art.body)
    start, end = plan_dates(brief, body, datetime.now(UTC).date())
    evidence = evidence_for(db, ws.id, body.competitors, str(c.id))  # checked before anything is written
    run_id, applied = engine.start_run(
        db, "campaign", workspace_id=ws.id, event="research" if body.research else "plan"
    )
    actor = actor_label(who)
    req = PlanRequest(
        campaign_id=str(c.id),
        brief_artifact_id=str(c.brief_artifact_id),
        start=start.isoformat(),
        end=end.isoformat(),
        cadence={k: max(0, min(7, v)) for k, v in body.cadence.items()},
        requested_by=actor,
    )
    write_artifact(
        db,
        NewArtifact(
            kind="PlanRequest", body=req.model_dump(mode="json"), inputs={c.brief_artifact_id: "brief"}
        ),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
        run_id=run_id,
    )
    if evidence is not None:
        # ADR-0061/0031: the run reads these findings, not whatever the latest competitor read says.
        pinned, landscape_id = evidence
        write_artifact(
            db,
            NewArtifact(
                kind="CompetitorEvidence",
                body=pinned.model_dump(mode="json"),
                inputs={landscape_id: "competitor_landscape"},
            ),
            tenant_id=ws.tenant_id,
            producer=f"staff:{actor}",
            workspace_id=ws.id,
            run_id=run_id,
        )
    c.run_id = run_id
    c.updated_at = datetime.now(UTC)
    db.add(AuditEvent(actor=actor, action="campaign.plan", target=str(c.id), detail={"run": str(run_id)}))
    db.commit()
    enqueue(applied.all_step_run_ids())
    db.expire_all()  # steps may have moved the run on already
    return _detail(db, c, ws)


class AlignmentIn(BaseModel):
    """Confirm the alignment as written, or with the team's edits (a new version, ADR-0062)."""

    alignment: StrategyAlignment | None = None


@router.post("/campaigns/{campaign_id}/alignment", response_model=CampaignDetail)
def confirm_alignment(campaign_id: str, body: AlignmentIn, db: DbSession, who: SignedIn) -> CampaignDetail:
    c, ws = _campaign(db, campaign_id)
    run = db.get(PipelineRun, c.run_id) if c.run_id else None
    if run is None or run.state != "awaiting_alignment":
        raise HTTPException(status.HTTP_409_CONFLICT, "There is no alignment waiting to be confirmed.")
    actor = actor_label(who)
    if body.alignment is not None:
        old = db.scalars(
            select(Artifact)
            .where(Artifact.run_id == run.id, Artifact.kind == "StrategyAlignment")
            .order_by(Artifact.created_at.desc())
        ).first()
        edited = body.alignment.model_copy(update={"edited_by": actor})
        write_artifact(
            db,
            NewArtifact(
                kind="StrategyAlignment",
                body=edited.model_dump(mode="json"),
                lineage_id=old.lineage_id if old else None,
            ),
            tenant_id=ws.tenant_id,
            producer=f"staff:{actor}",
            workspace_id=ws.id,
            run_id=run.id,
        )
    applied = engine.apply_run_event(db, run.id, "alignment_confirmed", data={"by": actor})
    db.add(
        AuditEvent(
            actor=actor,
            action="campaign.alignment",
            target=str(c.id),
            detail={"edited": body.alignment is not None},
        )
    )
    db.commit()
    enqueue(applied.all_step_run_ids())
    db.expire_all()
    return _detail(db, c, ws)


EDITABLE = {
    "directions": ("CreativeDirections", CreativeDirections),
    "strategy": ("CampaignStrategy", CampaignStrategy),
    "calendar": ("ContentCalendar", ContentCalendar),
}
EDIT_STATES = {"awaiting_strategy_pick", "awaiting_gate_1"}
# Where each step can be edited: the directions only before one is picked, as the strategy is written
# from the pick.
STEP_EDIT_STATES = {
    "directions": {"awaiting_strategy_pick"},
    "strategy": EDIT_STATES,
    "calendar": EDIT_STATES,
}
# Steps whose versions can be listed and restored (ADR-0063), and when.
VERSIONED = {**EDITABLE, "alignment": ("StrategyAlignment", StrategyAlignment)}
RESTORE_STATES = {"alignment": {"awaiting_alignment"}, **STEP_EDIT_STATES}


class StepVersion(BaseModel):
    version: int
    by: str  # who or what made it: a person, or the step
    created_at: datetime
    body: dict[str, object]


def _versions(db: DbSession, run_id: uuid.UUID, kind: str) -> list[Artifact]:
    latest = db.scalars(
        select(Artifact)
        .where(Artifact.run_id == run_id, Artifact.kind == kind)
        .order_by(Artifact.created_at.desc())
    ).first()
    if latest is None:
        return []
    return list(
        db.scalars(
            select(Artifact).where(Artifact.lineage_id == latest.lineage_id).order_by(Artifact.version.desc())
        )
    )


def _by(producer: str) -> str:
    if producer.startswith("staff:"):
        return producer.removeprefix("staff:")
    if producer.startswith("step:"):
        return "Athena (" + producer.removeprefix("step:") + ")"
    return producer


@router.get("/campaigns/{campaign_id}/plan/{step}/versions", response_model=list[StepVersion])
def step_versions(campaign_id: str, step: str, db: DbSession, _: SignedIn) -> list[StepVersion]:
    """Every version of a plan step's output, newest first (ADR-0063)."""
    if step not in VERSIONED:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That step has no versions to show.")
    c, _ws = _campaign(db, campaign_id)
    if c.run_id is None:
        return []
    return [
        StepVersion(version=a.version, by=_by(a.producer), created_at=a.created_at, body=dict(a.body))
        for a in _versions(db, c.run_id, VERSIONED[step][0])
    ]


class RestoreIn(BaseModel):
    version: int = Field(ge=1)


@router.post("/campaigns/{campaign_id}/plan/{step}/restore", response_model=CampaignDetail)
def restore_version(
    campaign_id: str, step: str, body: RestoreIn, db: DbSession, who: SignedIn
) -> CampaignDetail:
    """Restore an earlier version: a new version that copies it, so nothing is lost (ADR-0063)."""
    if step not in VERSIONED:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That step has no versions to restore.")
    c, ws = _campaign(db, campaign_id)
    run = db.get(PipelineRun, c.run_id) if c.run_id else None
    if run is None or run.state not in RESTORE_STATES[step]:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This step cannot be changed at this point of the plan."
        )
    rows = _versions(db, run.id, VERSIONED[step][0])
    old = next((a for a in rows if a.version == body.version), None)
    if old is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such version.")
    actor = actor_label(who)
    write_artifact(
        db,
        NewArtifact(kind=old.kind, body=dict(old.body), lineage_id=old.lineage_id),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
        run_id=run.id,
    )
    db.add(
        AuditEvent(
            actor=actor,
            action=f"plan.restore_{step}",
            target=str(c.id),
            detail={"version": body.version, "was": rows[0].version},
        )
    )
    db.commit()
    db.expire_all()
    return _detail(db, c, ws)


@router.put("/campaigns/{campaign_id}/plan/{step}", response_model=CampaignDetail)
def edit_step(
    campaign_id: str, step: str, body: dict[str, object], db: DbSession, who: SignedIn
) -> CampaignDetail:
    """Hand-edit a plan step's output (ADR-0063): a new version by this person. The steps after it are
    marked out of date and keep their output until someone regenerates them (ADR-0031)."""
    if step not in EDITABLE:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Only the directions, the strategy and the calendar can be edited here.",
        )
    kind, model = EDITABLE[step]
    c, ws = _campaign(db, campaign_id)
    run = db.get(PipelineRun, c.run_id) if c.run_id else None
    if run is None or run.state not in STEP_EDIT_STATES[step]:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Edit the directions before one is picked."
            if step == "directions"
            else "Edit the plan while it waits at the strategy pick or Gate 1.",
        )
    old = db.scalars(
        select(Artifact)
        .where(Artifact.run_id == run.id, Artifact.kind == kind)
        .order_by(Artifact.created_at.desc())
    ).first()
    if old is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"This plan has no {step} yet.")
    try:
        new = model.model_validate(body)
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"That {step} is not complete: {exc}"
        ) from exc
    if isinstance(new, ContentCalendar):
        bad = [s.date for s in new.slots if not (new.start <= s.date <= new.end)]
        if bad or len({s.id for s in new.slots}) != len(new.slots) or not new.slots:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Every post needs its own id and a date inside the campaign's dates."
                if new.slots
                else "Keep at least one post in the calendar.",
            )
    actor = actor_label(who)
    write_artifact(
        db,
        NewArtifact(kind=kind, body=new.model_dump(mode="json"), lineage_id=old.lineage_id),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
        run_id=run.id,
    )
    db.add(
        AuditEvent(
            actor=actor,
            action=f"plan.edit_{step}",
            target=str(c.id),
            detail={"version_of": str(old.lineage_id)},
        )
    )
    db.commit()
    db.expire_all()
    return _detail(db, c, ws)


@router.post("/campaigns/{campaign_id}/strategy-pick", response_model=CampaignDetail)
def pick_strategy(campaign_id: str, body: PickRequest, db: DbSession, who: SignedIn) -> CampaignDetail:
    """The strategy pick (ADR-0029): a person chooses a direction, or a blend, with edits and ideas."""
    c, ws = _campaign(db, campaign_id)
    run = db.get(PipelineRun, c.run_id) if c.run_id else None
    if run is None or run.state != "awaiting_strategy_pick":
        raise HTTPException(status.HTTP_409_CONFLICT, "There are no directions to pick from right now.")
    actor = actor_label(who)
    pick = StrategyPick(**body.model_dump(), picked_by=actor)
    write_artifact(
        db,
        NewArtifact(kind="StrategyPick", body=pick.model_dump(mode="json")),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
        run_id=run.id,
    )
    applied = engine.apply_run_event(db, run.id, "direction_picked", data={"by": actor})
    db.add(
        AuditEvent(actor=actor, action="campaign.strategy_pick", target=str(c.id), detail=body.model_dump())
    )
    db.commit()
    enqueue(applied.all_step_run_ids())
    db.expire_all()  # steps may have moved the run on already
    return _detail(db, c, ws)


@router.post(
    "/campaigns/{campaign_id}/months", response_model=CampaignDetail, status_code=status.HTTP_202_ACCEPTED
)
def plan_month(campaign_id: str, body: MonthStart, db: DbSession, who: SignedIn) -> CampaignDetail:
    """Plan one month of an always-on campaign with its current strategy (ADR-0029)."""
    from athena.always_on import start_month

    c, ws = _campaign(db, campaign_id)
    step_ids = start_month(db, c, ws, body.month, actor_label(who))
    enqueue(step_ids)
    db.expire_all()
    return _detail(db, c, ws)


@router.post(
    "/campaigns/{campaign_id}/plan/rerun",
    response_model=CampaignDetail,
    status_code=status.HTTP_202_ACCEPTED,
)
def rerun_step(campaign_id: str, body: RerunRequest, db: DbSession, who: SignedIn) -> CampaignDetail:
    """Regenerate one plan step with the team's instructions (ADR-0063): it and the steps after it
    run again up to the next stop, from a copy of the earlier steps' outputs."""
    from athena.replan import RerunRefused, rerun

    c, ws = _campaign(db, campaign_id)
    try:
        step_ids = rerun(db, c, ws, body.step, body.instructions, actor_label(who), only=body.only)
    except RerunRefused as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    enqueue(step_ids)
    db.expire_all()  # steps may have moved the run on already
    return _detail(db, c, ws)
