"""Auto mode (ADR-0034): what a person switched on for a client, done on a schedule, within budgets.

- Auto alignment (ADR-0062): where Auto Gate 1 is on, an alignment waiting longer than the same grace
  period is confirmed unchanged, except on the client's first campaign.
- Auto Gate 1: a planned campaign waiting at Gate 1 for longer than the grace period is approved
  as a person would, through the same budget checks. Never the client's first campaign, never a post
  whose copy checks still flag something, and never where the client reviews Gate 1.
- Auto pick at Gate 2: a post whose pictures are all made and pass every check is approved at the
  internal stage. Export and anything sent to the client stay with a person.
- Auto-regenerate: pictures a brand change left out of date are regenerated within the budgets.

Every decision is recorded with ``auto:<policy version>`` as its author, and an audit event.
Anything a budget or a guardrail stops waits for a person. Nothing is ever published.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.db.tables import Artifact, AuditEvent, Campaign, PipelineRun, Workspace

POLICY = "auto:1.0"


@dataclass
class Sweep:
    step_runs: list[uuid.UUID] = field(default_factory=list[uuid.UUID])
    done: list[str] = field(default_factory=list[str])
    waiting: list[str] = field(default_factory=list[str])


def _rows(db: Session, run_id: uuid.UUID, kind: str) -> list[Artifact]:
    return list(
        db.scalars(
            select(Artifact)
            .where(Artifact.run_id == run_id, Artifact.kind == kind)
            .order_by(Artifact.created_at)
        )
    )


def _first_campaign(db: Session, ws: Workspace, c: Campaign) -> bool:
    """True when the client has no other campaign that got past Gate 1: a person reviews the first."""
    for other in db.scalars(select(Campaign).where(Campaign.workspace_id == ws.id, Campaign.id != c.id)):
        run = db.get(PipelineRun, other.run_id) if other.run_id else None
        if run is not None and run.state in (
            "producing",
            "assembling",
            "awaiting_gate_2",
            "exporting",
            "completed",
        ):
            return False
    return True


def _note(db: Session, ws: Workspace, action: str, target: str, detail: dict[str, object]) -> None:
    db.add(AuditEvent(actor=POLICY, action=action, target=target, detail={"client": str(ws.id), **detail}))


def gate_one(db: Session, ws: Workspace, now: datetime, out: Sweep) -> None:
    from athena.api.routes_gates import gate_one as approve
    from athena.schemas.planning import PostCopy
    from athena.steps.export import latest_decisions, needs_client, review_depth

    if not ws.auto_gate1:
        return
    for c in db.scalars(select(Campaign).where(Campaign.workspace_id == ws.id, Campaign.run_id.is_not(None))):
        if needs_client(review_depth(c, ws), 1):
            continue  # the client sees this campaign's plan, so a person clears it (ADR-0042)
        run = db.get(PipelineRun, c.run_id)
        if run is None or run.state != "awaiting_gate_1":
            continue
        if now - run.updated_at < timedelta(hours=ws.auto_gate1_hours):
            continue
        if _first_campaign(db, ws, c):
            out.waiting.append(f"{c.name}: the client's first campaign is reviewed by a person")
            continue
        rejected = {
            k
            for k, d in latest_decisions(_rows(db, run.id, "GateDecision"), 1).items()
            if d.action == "reject"
        }
        flagged = [
            pc.concept_id
            for pc in (PostCopy.model_validate(a.body) for a in _rows(db, run.id, "PostCopy"))
            if pc.lint and pc.concept_id not in rejected
        ]
        if flagged:
            out.waiting.append(f"{c.name}: {len(set(flagged))} post(s) have copy checks to look at")
            continue
        try:
            out.step_runs += approve(db, c, ws, run, POLICY)
        except HTTPException as e:  # a budget or the client says no: it waits for a person
            db.rollback()
            out.waiting.append(f"{c.name}: {e.detail}")
            continue
        out.done.append(f"{c.name}: Gate 1 approved after {ws.auto_gate1_hours} h")


def alignment(db: Session, ws: Workspace, now: datetime, out: Sweep) -> None:
    from athena.orchestration import engine

    if not ws.auto_gate1:
        return
    for c in db.scalars(select(Campaign).where(Campaign.workspace_id == ws.id, Campaign.run_id.is_not(None))):
        run = db.get(PipelineRun, c.run_id)
        if run is None or run.state != "awaiting_alignment":
            continue
        if now - run.updated_at < timedelta(hours=ws.auto_gate1_hours):
            continue
        if _first_campaign(db, ws, c):
            out.waiting.append(f"{c.name}: the client's first alignment is confirmed by a person")
            continue
        applied = engine.apply_run_event(db, run.id, "alignment_confirmed", data={"by": POLICY})
        _note(db, ws, "auto.alignment", str(c.id), {"after_hours": ws.auto_gate1_hours})
        db.commit()
        out.step_runs += list(applied.all_step_run_ids())
        out.done.append(f"{c.name}: alignment confirmed after {ws.auto_gate1_hours} h")


def gate_two(db: Session, ws: Workspace, out: Sweep) -> None:
    from athena.api.plan_view import _items  # pyright: ignore[reportPrivateUsage]
    from athena.api.routes_gates import _write  # pyright: ignore[reportPrivateUsage]
    from athena.schemas.planning import GateDecision
    from athena.steps.export import latest_decisions
    from athena.steps.planning import latest_concepts

    if not ws.auto_gate2:
        return
    for c in db.scalars(select(Campaign).where(Campaign.workspace_id == ws.id, Campaign.run_id.is_not(None))):
        run = db.get(PipelineRun, c.run_id)
        if run is None or run.state != "awaiting_gate_2":
            continue
        decided = latest_decisions(_rows(db, run.id, "GateDecision"), 2)
        gate1 = latest_decisions(_rows(db, run.id, "GateDecision"), 1)
        items = _items(db, run.id, ws)
        picked = 0
        for k in latest_concepts(_rows(db, run.id, "Concept")):
            if k.id in decided or (k.id in gate1 and gate1[k.id].action == "reject"):
                continue
            mine = [i for i in items.get(k.id, []) if i.language == "en"]
            if not mine or not all(i.state == "ready" and i.qa_passed and not i.out_of_date for i in mine):
                continue
            decision = GateDecision(
                gate=2, concept_id=k.id, action="approve", comment="Every check passed.", by=POLICY
            )
            _write(db, ws, run, "GateDecision", decision.model_dump(mode="json"), POLICY)
            picked += 1
        if picked:
            _note(db, ws, "auto.gate2", str(c.id), {"posts": picked})
            db.commit()
            out.done.append(f"{c.name}: {picked} post(s) picked at Gate 2 for you to confirm")


def regenerate(db: Session, ws: Workspace, out: Sweep) -> None:
    from athena import impact
    from athena.api.routes_impact import regenerate_chosen

    if not ws.auto_regenerate:
        return
    analysis = impact.analyse(db, ws)
    chosen = analysis.open()
    if not chosen:
        return
    try:
        out.step_runs += regenerate_chosen(db, ws, analysis, chosen, POLICY, every=True)
    except HTTPException as e:
        db.rollback()
        out.waiting.append(f"{ws.name}: out-of-date pictures wait: {e.detail}")
        return
    out.done.append(f"{ws.name}: {len(chosen)} out-of-date picture(s) regenerated")


def sweep(db: Session, now: datetime | None = None) -> Sweep:
    now = now or datetime.now(UTC)
    out = Sweep()
    for ws in db.scalars(
        select(Workspace).where(
            Workspace.archived.is_(False),
            Workspace.auto_gate1 | Workspace.auto_gate2 | Workspace.auto_regenerate,
        )
    ):
        alignment(db, ws, now, out)
        gate_one(db, ws, now, out)
        gate_two(db, ws, out)
        regenerate(db, ws, out)
    return out
