"""Regenerate one plan step (ADR-0063): a new run that starts at that step.

The current run's outputs from the steps before it are copied into the new run (same bodies, with the
originals as inputs), so the step reads exactly what it read before, plus the team's instructions in a
``StepNotes`` artifact. The new run then goes forward on its own to the next stop: the strategy pick
or Gate 1. The old run is cancelled if it can still move, so its history and spend stay as they were.

Regenerating is offered while the plan waits for a person (the strategy pick, Gate 1) or after it
stopped on an error. Once Gate 1 is approved and pictures exist, planning again is the way back.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.artifacts import NewArtifact, write_artifact
from athena.db.tables import Artifact, AuditEvent, Campaign, PipelineRun, Workspace
from athena.metering.ledger import check_workspace_month, month_key
from athena.orchestration import engine
from athena.orchestration.definitions import get_machine
from athena.schemas.api import RerunOption
from athena.schemas.planning import StepNotes
from athena.steps.planning import planning_config


@dataclass(frozen=True)
class Rerun:
    key: str
    label: str
    step: str  # the backend step that does the work
    needs: tuple[str, ...]  # artifact kinds the step reads that an earlier step wrote
    copy: tuple[str, ...]  # artifact kinds copied into the new run
    later: tuple[str, ...] = ()  # "this step only" (ADR-0063): the later output kept, marked out of date


_BASE = ("PlanRequest", "CompetitorEvidence")  # ADR-0061: the pinned findings stay
# What a Gate 1 plan holds after the calendar: kept when only an earlier step runs again.
_LATER_THAN_CALENDAR = ("Concept", "PostCopy", "GateDecision", "LocalisedCopy")
_LATER_THAN_STRATEGY = ("ContentCalendar", *_LATER_THAN_CALENDAR)
_LATER_THAN_RESEARCH = (
    "StrategyAlignment",
    "DirectionDraft",
    "CreativeDirections",
    "StrategyPick",
    "CampaignStrategy",
    *_LATER_THAN_STRATEGY,
)
RERUNS: tuple[Rerun, ...] = (
    Rerun("research", "Research", "research.run", ("PlanRequest",), _BASE, later=_LATER_THAN_RESEARCH),
    Rerun("alignment", "Alignment", "strategy.align", ("PlanRequest",), (*_BASE, "ResearchBrief")),
    Rerun(
        "directions",
        "Creative directions",
        "direct.propose",
        ("PlanRequest",),
        (*_BASE, "ResearchBrief", "StrategyAlignment"),
    ),
    Rerun(
        "strategy",
        "Strategy",
        "strategy.write",
        ("CreativeDirections", "StrategyPick"),
        (
            *_BASE,
            "ResearchBrief",
            "StrategyAlignment",
            "DirectionDraft",
            "CreativeDirections",
            "StrategyPick",
        ),
        later=_LATER_THAN_STRATEGY,
    ),
    Rerun(
        "calendar",
        "Calendar",
        "calendar.plan",
        ("CampaignStrategy",),
        (
            *_BASE,
            "ResearchBrief",
            "StrategyAlignment",
            "DirectionDraft",
            "CreativeDirections",
            "StrategyPick",
            "CampaignStrategy",
        ),
        later=_LATER_THAN_CALENDAR,
    ),
    Rerun(
        "posts",
        "Posts",
        "plan.concepts",
        ("CampaignStrategy", "ContentCalendar"),
        (
            *_BASE,
            "ResearchBrief",
            "StrategyAlignment",
            "DirectionDraft",
            "CreativeDirections",
            "StrategyPick",
            "CampaignStrategy",
            "ContentCalendar",
        ),
        later=("Concept", "PostCopy", "GateDecision", "LocalisedCopy"),
    ),
    Rerun(
        "captions",
        "Captions",
        "copy.write_posts",
        ("CampaignStrategy", "Concept"),
        (
            *_BASE,
            "ResearchBrief",
            "StrategyAlignment",
            "DirectionDraft",
            "CreativeDirections",
            "StrategyPick",
            "CampaignStrategy",
            "ContentCalendar",
            "Concept",
        ),
    ),
)
BY_KEY = {r.key: r for r in RERUNS}
# Every run-level planning step in order, for showing earlier runs' steps before a regenerated one.
STEP_ORDER = (
    "research.run",
    "strategy.align",
    "direct.propose",
    "strategy.write",
    "calendar.plan",
    "plan.concepts",
    "copy.humanise",
    "copy.write_posts",
)
# Where a plan may be regenerated from: waiting for a person, or stopped.
FROM_STATES = frozenset({"awaiting_alignment", "awaiting_strategy_pick", "awaiting_gate_1", "failed"})


def _kinds(db: Session, run_id: uuid.UUID) -> set[str]:
    return set(db.scalars(select(Artifact.kind).where(Artifact.run_id == run_id).distinct()))


def options(db: Session, run: PipelineRun) -> list[RerunOption]:
    """What can be regenerated from this run now, with what it may cost, or why not."""
    have = _kinds(db, run.id)
    prices = planning_config().rerun_usd
    out: list[RerunOption] = []
    for r in RERUNS:
        reason = ""
        if run.state not in FROM_STATES:
            reason = (
                "Wait for the step that is running."
                if run.state not in ("awaiting_gate_2", "completed", "cancelled")
                else "Pictures exist for this plan; plan again to start over."
            )
        elif missing := [k for k in r.needs if k not in have]:
            reason = "Needs an earlier step first." if "PlanRequest" not in missing else "No plan yet."
        out.append(
            RerunOption(
                key=r.key,
                label=r.label,
                step=r.step,
                allowed=not reason,
                reason=reason,
                estimate_usd=prices.get(r.key, 0.0),
                only=bool(r.later) and run.state == "awaiting_gate_1",
            )
        )
    return out


class RerunRefused(Exception):
    pass


def rerun(
    db: Session, c: Campaign, ws: Workspace, key: str, instructions: str, actor: str, *, only: bool = False
) -> list[uuid.UUID]:
    """Start the new run at step ``key``. Returns the step runs to enqueue; the caller commits."""
    spec = BY_KEY.get(key)
    if spec is None:
        raise RerunRefused(f"There is no step called {key!r}.")
    old = db.get(PipelineRun, c.run_id) if c.run_id else None
    if old is None:
        raise RerunRefused("There is no plan to regenerate yet.")
    option = next(o for o in options(db, old) if o.key == key)
    if not option.allowed:
        raise RerunRefused(option.reason)
    if only and not option.only:
        raise RerunRefused(
            "Only the research, the strategy, the calendar or the posts can run alone, and only at Gate 1."
        )
    estimate = round(option.estimate_usd * 1_000_000)
    month_check = check_workspace_month(db, ws.id, month_key(datetime.now(UTC)), estimate)
    if not month_check.ok:
        raise RerunRefused(month_check.refusal(ws.name))
    if old.state not in get_machine("campaign").final:
        engine.apply_run_event(db, old.id, "cancel", data={"reason": f"regenerate {key}"})
    event = f"only_{key}" if only else f"rerun_{key}"
    run_id, applied = engine.start_run(db, "campaign", workspace_id=ws.id, event=event)
    kinds = (*spec.copy, *spec.later) if only else spec.copy
    rows = db.scalars(
        select(Artifact)
        .where(Artifact.run_id == old.id, Artifact.kind.in_(kinds))
        .order_by(Artifact.created_at)
    )
    producer = f"staff:{actor}"
    for a in list(rows):
        write_artifact(
            db,
            NewArtifact(kind=a.kind, body=dict(a.body), inputs={a.artifact_id: "copied"}),
            tenant_id=ws.tenant_id,
            producer=producer,
            workspace_id=ws.id,
            run_id=run_id,
        )
    notes = StepNotes(step=key, instructions=instructions.strip()[:1500], by=actor, from_run=str(old.id))
    write_artifact(
        db,
        NewArtifact(kind="StepNotes", body=notes.model_dump(mode="json")),
        tenant_id=ws.tenant_id,
        producer=producer,
        workspace_id=ws.id,
        run_id=run_id,
    )
    c.run_id = run_id
    c.updated_at = datetime.now(UTC)
    db.add(
        AuditEvent(
            actor=actor,
            action="campaign.regenerate",
            target=str(c.id),
            detail={
                "step": key,
                "from_run": str(old.id),
                "run": str(run_id),
                "instructions": notes.instructions,
                "only": only,
            },
        )
    )
    return list(applied.all_step_run_ids())
