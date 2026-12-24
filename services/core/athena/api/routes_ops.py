"""System health for the operations console (ADR-0021, ADR-0044): read from the system of record.

Step failure rates and timings by step, steps that look stuck, and provider errors, over the last
hours. No customer content is returned: step names, counts, durations and error classes only.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from athena.api.deps import Admin, DbSession, SignedIn, actor_label
from athena.api.routes_clients import tenant_uuid
from athena.assignees import holder
from athena.db.tables import (
    Artifact,
    AuditEvent,
    Campaign,
    PipelineRun,
    RunEvent,
    StepRun,
    WorkItem,
    Workspace,
)
from athena.orchestration import engine
from athena.orchestration.definitions import get_machine
from athena.suggestions import _WAITING  # pyright: ignore[reportPrivateUsage]

router = APIRouter(prefix="/api", tags=["ops"])
STUCK_AFTER = timedelta(minutes=15)
CLOSED = ("completed", "cancelled", "ready", "published")  # runs that are finished, not in the queue


class StepHealth(BaseModel):
    step: str
    runs: int
    failed: int
    failure_rate: float
    avg_wait_s: float  # queued → started
    avg_run_s: float  # started → finished
    last_error: str | None = None


class StuckStep(BaseModel):
    step_run_id: str
    run_id: str
    step: str
    status: str
    since: datetime


class RunCount(BaseModel):
    kind: str
    state: str
    runs: int


class WaitingRun(BaseModel):
    """A campaign waiting for a person (ADR-0016, ADR-0044): the queue view's main list."""

    campaign_id: str
    campaign: str
    client_id: str
    client: str
    state: str
    waiting_for: str
    stage: str = "internal"  # ADR-0042: the team's stage or the client's
    holder: str = "Anyone at the agency"  # who holds it now
    since: datetime
    days: int


class BreakerView(BaseModel):
    """ADR-0006, ADR-0044: an AI model with recent outage faults, and whether Athena is skipping it."""

    provider: str
    model: str
    state: Literal["closed", "open", "half_open"]
    failures: int  # in a row
    until: datetime | None = None  # while open: when one call is let through again
    last_error: str | None = None


class Attention(BaseModel):
    """Something that stopped and needs a person (ADR-0044), with the moves the queue offers."""

    key: str  # "run:<id>", "item:<id>" or "step:<id>"; marking it handled hides it until it changes
    kind: Literal["plan", "picture", "stuck", "delivery"]
    title: str
    detail: str
    client: str
    campaign_id: str | None = None
    run_id: str
    item_id: str | None = None
    href: str | None = None
    since: datetime
    can_retry: bool = False  # "plan": POST /ops/runs/{run_id}/retry; "picture": POST /items/{item_id}/retry
    can_cancel: bool = False


class OpsHealth(BaseModel):
    hours: int
    steps: list[StepHealth] = Field(default_factory=list[StepHealth])
    stuck: list[StuckStep] = Field(default_factory=list[StuckStep])
    failure_rate: float = 0.0
    runs_by_state: list[RunCount] = Field(default_factory=list[RunCount])  # runs still open
    waiting: list[WaitingRun] = Field(default_factory=list[WaitingRun])  # longest wait first
    attention: list[Attention] = Field(default_factory=list[Attention])  # ADR-0044: what stopped
    breakers: list[BreakerView] = Field(default_factory=list[BreakerView])  # ADR-0006: models with faults


def _secs(a: datetime | None, b: datetime | None) -> float | None:
    return (b - a).total_seconds() if a and b else None


@router.get("/ops/health", response_model=OpsHealth)
def ops_health(db: DbSession, _: SignedIn, hours: int = Query(default=24, ge=1, le=24 * 30)) -> OpsHealth:
    now = datetime.now(UTC)
    since = now - timedelta(hours=hours)
    rows = (
        db.execute(
            select(StepRun)
            .join(PipelineRun, PipelineRun.id == StepRun.run_id)
            .where(PipelineRun.tenant_id == tenant_uuid(), StepRun.queued_at >= since)
        )
        .scalars()
        .all()
    )
    by: dict[str, list[StepRun]] = {}
    for r in rows:
        by.setdefault(r.step, []).append(r)
    steps: list[StepHealth] = []
    for name, runs in sorted(by.items()):
        done = [r for r in runs if r.status in ("succeeded", "failed")]
        failed = [r for r in runs if r.status == "failed"]
        waits = [w for w in (_secs(r.queued_at, r.started_at) for r in runs) if w is not None]
        took = [d for d in (_secs(r.started_at, r.finished_at) for r in done) if d is not None]
        last = max(failed, key=lambda r: r.finished_at or r.queued_at, default=None)
        steps.append(
            StepHealth(
                step=name,
                runs=len(runs),
                failed=len(failed),
                failure_rate=round(len(failed) / len(done), 3) if done else 0.0,
                avg_wait_s=round(sum(waits) / len(waits), 1) if waits else 0.0,
                avg_run_s=round(sum(took) / len(took), 1) if took else 0.0,
                last_error=str((last.error or {}).get("type") or (last.error or {}).get("message", ""))[:120]
                if last
                else None,
            )
        )
    stuck = [
        StuckStep(
            step_run_id=str(r.id),
            run_id=str(r.run_id),
            step=r.step,
            status=r.status,
            since=r.started_at or r.queued_at,
        )
        for r in rows
        if r.status in ("queued", "running")
        and now - (r.heartbeat_at or r.started_at or r.queued_at) > STUCK_AFTER
    ]
    finished = [r for r in rows if r.status in ("succeeded", "failed")]
    counts = db.execute(
        select(PipelineRun.kind, PipelineRun.state, func.count())
        .where(PipelineRun.tenant_id == tenant_uuid(), PipelineRun.state.not_in(CLOSED))
        .group_by(PipelineRun.kind, PipelineRun.state)
    ).all()
    waiting = [
        WaitingRun(
            campaign_id=str(c.id),
            campaign=c.name,
            client_id=str(ws.id),
            client=ws.name,
            state=run.state,
            waiting_for=_WAITING[run.state],
            stage=(h := holder(db, ws, run)).stage,
            holder=h.label,
            since=run.updated_at,
            days=(now - run.updated_at).days,
        )
        for c, run, ws in db.execute(
            select(Campaign, PipelineRun, Workspace)
            .join(PipelineRun, PipelineRun.id == Campaign.run_id)
            .join(Workspace, Workspace.id == Campaign.workspace_id)
            .where(
                PipelineRun.tenant_id == tenant_uuid(),
                PipelineRun.state.in_(list(_WAITING)),
                Campaign.deleted_at.is_(None),
                Workspace.archived.is_(False),
            )
            .order_by(PipelineRun.updated_at)
        ).tuples()
    ]
    from athena.llm import breaker

    return OpsHealth(
        breakers=[
            BreakerView(
                provider=b.provider,
                model=b.model_id,
                state=b.state,
                failures=b.failures,
                until=b.opened_at + breaker.COOL_DOWN if b.opened_at and b.state == "open" else None,
                last_error=b.last_error,
            )
            for b in breaker.all_breakers(now)
        ],
        attention=attention(db, stuck),
        runs_by_state=sorted(
            (RunCount(kind=k, state=st, runs=n) for k, st, n in counts), key=lambda r: (r.kind, -r.runs)
        ),
        waiting=waiting,
        hours=hours,
        steps=sorted(steps, key=lambda s: (-s.failure_rate, -s.runs)),
        stuck=stuck,
        failure_rate=round(sum(1 for r in finished if r.status == "failed") / len(finished), 3)
        if finished
        else 0.0,
    )


# --- ADR-0044 queue actions: try again, cancel, attention handled ---------------------------------

HANDLED = "ops.attention_handled"
NOT_CANCELLED = ("completed", "published")  # finished or published work is reopened, never cancelled


def _step_error(db: Session, run_id: uuid.UUID, work_item_id: uuid.UUID | None = None) -> str:
    q = select(StepRun).where(StepRun.run_id == run_id, StepRun.status == "failed")
    if work_item_id is not None:
        q = q.where(StepRun.work_item_id == work_item_id)
    sr = db.scalars(q.order_by(StepRun.finished_at.desc())).first()
    msg = str((sr.error or {}).get("message") or "") if sr else ""
    return msg[:300] or "It stopped without saying why."


def _failed_step(db: Session, run_id: uuid.UUID) -> str | None:
    sr = db.scalars(
        select(StepRun)
        .where(StepRun.run_id == run_id, StepRun.status == "failed")
        .order_by(StepRun.finished_at.desc())
    ).first()
    return sr.step if sr else None


def _rerun_key(step: str | None) -> str | None:
    from athena.replan import RERUNS

    return next((r.key for r in RERUNS if r.step == step), None)


def _cancellable(run: PipelineRun) -> bool:
    return run.state not in NOT_CANCELLED and (run.state, "cancel") in get_machine(run.kind).table


def _late_clips(db: Session) -> list[Attention]:
    """ADR-0008: Higgsfield's webhook should bring most clips home; when the reconciler has had to
    complete more than a fifth of the last week's, the webhook is not arriving and staff should know."""
    from athena.video_jobs import delivery_stats

    stats = delivery_stats(db, since=datetime.now(UTC) - timedelta(days=7))
    if not stats.alert:
        return []
    latest = db.scalar(
        select(func.max(RunEvent.at)).where(
            RunEvent.event == "item.video_completed", RunEvent.data["via"].astext == "reconciler"
        )
    )
    return [
        Attention(
            key="delivery:video",
            kind="delivery",
            title="Video clips are arriving late",
            detail=(
                f"The per-minute check, not Higgsfield's message, finished {stats.reconciler} of the last "
                f"{stats.total} clips ({round(100 * stats.reconciler_share)} %). Clips still arrive, up to a "
                "minute late. Check that the app's public address is https and that Higgsfield can reach "
                "/api/hooks/video/higgsfield."
            ),
            client="",
            run_id="",
            href="/settings/#health",
            since=latest or datetime.now(UTC),
        )
    ]


def attention(db: Session, stuck: list[StuckStep]) -> list[Attention]:
    """Stopped plans, failed pictures and stuck steps, minus what someone marked handled since."""
    out: list[Attention] = []
    campaigns = db.execute(
        select(Campaign, PipelineRun, Workspace)
        .join(PipelineRun, PipelineRun.id == Campaign.run_id)
        .join(Workspace, Workspace.id == Campaign.workspace_id)
        .where(
            PipelineRun.tenant_id == tenant_uuid(),
            Campaign.deleted_at.is_(None),
            Workspace.archived.is_(False),
        )
    ).tuples()
    by_run: dict[uuid.UUID, tuple[Campaign, Workspace]] = {}
    for c, run, ws in campaigns:
        by_run[run.id] = (c, ws)
        if run.state == "failed":
            out.append(
                Attention(
                    key=f"run:{run.id}",
                    kind="plan",
                    title=f"{c.name}: the plan stopped",
                    detail=_step_error(db, run.id),
                    client=ws.name,
                    campaign_id=str(c.id),
                    run_id=str(run.id),
                    href=f"/campaigns/view/?id={c.id}#plan-output",
                    since=run.updated_at,
                    can_retry=_rerun_key(_failed_step(db, run.id)) is not None,
                )
            )
    if by_run:
        items = list(
            db.scalars(
                select(WorkItem).where(
                    WorkItem.run_id.in_(list(by_run)), WorkItem.state.in_(("needs_attention", "blocked"))
                )
            )
        )
        replaced = {
            str(a.body.get("supersedes"))
            for a in db.scalars(
                select(Artifact).where(
                    Artifact.run_id.in_({w.run_id for w in items}), Artifact.kind == "PostRequest"
                )
            )
            if a.body.get("supersedes")
        }
        for wi in items:
            if str(wi.id) in replaced:
                continue
            c, ws = by_run[wi.run_id]
            out.append(
                Attention(
                    key=f"item:{wi.id}",
                    kind="picture",
                    title=f"{c.name}: a picture "
                    + ("was held back by the checks" if wi.state == "blocked" else "could not be made"),
                    detail=_step_error(db, wi.run_id, wi.id),
                    client=ws.name,
                    campaign_id=str(c.id),
                    run_id=str(wi.run_id),
                    item_id=str(wi.id),
                    href=f"/campaigns/view/?id={c.id}#plan-output",
                    since=wi.updated_at,
                    can_retry=True,
                )
            )
    for st in stuck:
        run = db.get(PipelineRun, uuid.UUID(st.run_id))
        if run is None:
            continue
        c, ws = by_run.get(run.id, (None, None))
        out.append(
            Attention(
                key=f"step:{st.step_run_id}",
                kind="stuck",
                title=f"{c.name if c else run.kind.replace('_', ' ')}: {st.step} has not moved for a while",
                detail="The worker retries steps by itself. If it stays, cancel the run and start it again.",
                client=ws.name if ws else "",
                campaign_id=str(c.id) if c else None,
                run_id=st.run_id,
                href=f"/campaigns/view/?id={c.id}" if c else None,
                since=st.since,
                can_cancel=_cancellable(run),
            )
        )
    out.extend(_late_clips(db))
    handled: dict[str, datetime] = {}
    for key, at in db.execute(
        select(AuditEvent.target, func.max(AuditEvent.at))
        .where(AuditEvent.action == HANDLED, AuditEvent.target.in_([a.key for a in out]))
        .group_by(AuditEvent.target)
    ).tuples():
        handled[key] = at
    shown = [a for a in out if a.key not in handled or handled[a.key] < a.since]
    for a in shown:
        if a.kind == "plan":
            run = db.get(PipelineRun, uuid.UUID(a.run_id))
            a.can_cancel = run is not None and _cancellable(run)
    return sorted(shown, key=lambda a: a.since)


class Handled(BaseModel):
    key: str = Field(min_length=3, max_length=120)


@router.post("/ops/attention/handled", status_code=status.HTTP_204_NO_CONTENT)
def mark_handled(body: Handled, db: DbSession, who: SignedIn) -> Response:
    """Hide one stopped thing from the queue until it changes again (ADR-0044). Nothing else moves."""
    db.add(AuditEvent(actor=actor_label(who), action=HANDLED, target=body.key, detail={}))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _run(db: Session, run_id: str) -> PipelineRun:
    try:
        run = db.get(PipelineRun, uuid.UUID(run_id))
    except ValueError:
        run = None
    if run is None or run.tenant_id != tenant_uuid():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That run no longer exists.")
    return run


@router.post("/ops/runs/{run_id}/cancel", status_code=status.HTTP_204_NO_CONTENT)
def cancel_run(run_id: str, db: DbSession, who: Admin) -> Response:
    """Stop a run for good (ADR-0044): admins only, audited; finished or published work is kept."""
    run = _run(db, run_id)
    if not _cancellable(run):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This run has finished or was published, so it cannot be cancelled. Reopen it instead."
            if run.state in NOT_CANCELLED
            else "This run has already stopped.",
        )
    was = run.state
    engine.apply_run_event(db, run.id, "cancel", data={"reason": "cancelled from the queue"})
    db.add(
        AuditEvent(
            actor=actor_label(who),
            action="ops.run_cancel",
            target=str(run.id),
            detail={"kind": run.kind, "was": was},
        )
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/ops/runs/{run_id}/retry", status_code=status.HTTP_202_ACCEPTED)
def retry_run(run_id: str, db: DbSession, who: SignedIn) -> Response:
    """Run a stopped plan again from the step that failed (ADR-0044), as a regenerate (ADR-0063)."""
    from athena.api import routes_plan
    from athena.replan import RerunRefused, rerun

    run = _run(db, run_id)
    c = db.scalars(select(Campaign).where(Campaign.run_id == run.id)).first()
    ws = db.get(Workspace, c.workspace_id) if c else None
    key = _rerun_key(_failed_step(db, run.id))
    if run.state != "failed" or c is None or ws is None or key is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Only a plan that stopped can be tried again here. Open the campaign to see what it needs.",
        )
    try:
        ids = rerun(db, c, ws, key, "", actor_label(who))
    except RerunRefused as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    routes_plan.enqueue(ids)
    return Response(status_code=status.HTTP_202_ACCEPTED)


# --- run inspector: the standard debug view, in development and production (ADR-0021, ADR-0067) ----


class RunListItem(BaseModel):
    id: str
    kind: str
    state: str
    label: str  # the campaign, post or client it belongs to
    updated_at: datetime


class InspectEvent(BaseModel):
    at: datetime
    event: str
    from_state: str | None = None
    to_state: str | None = None
    detail: str = ""


class InspectStep(BaseModel):
    id: str
    step: str
    status: str
    attempt: int
    work_item_id: str | None = None
    queued_at: datetime
    started_at: datetime | None = None
    heartbeat_at: datetime | None = None
    finished_at: datetime | None = None
    claimed_by: str | None = None
    error: str | None = None
    note: str = ""
    log: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])


class RunInspect(BaseModel):
    id: str
    kind: str
    state: str
    label: str
    created_at: datetime
    updated_at: datetime
    events: list[InspectEvent] = Field(default_factory=list[InspectEvent])
    steps: list[InspectStep] = Field(default_factory=list[InspectStep])
    stale_after_s: float = 0.0  # a running step whose heartbeat is older than this is restarted


def _run_label(db: Session, run: PipelineRun) -> str:
    c = db.scalars(select(Campaign).where(Campaign.run_id == run.id)).first()
    ws = db.get(Workspace, run.workspace_id) if run.workspace_id else None
    who = ws.name if ws else "the agency"
    return f"{c.name} ({who})" if c else f"{run.kind.replace('_', ' ')} for {who}"


@router.get("/ops/runs", response_model=list[RunListItem])
def recent_runs(
    db: DbSession, _: SignedIn, limit: int = Query(default=30, ge=1, le=200)
) -> list[RunListItem]:
    """The latest runs of any kind, newest change first, to pick one to look into."""
    rows = db.scalars(
        select(PipelineRun)
        .where(PipelineRun.tenant_id == tenant_uuid())
        .order_by(PipelineRun.updated_at.desc())
        .limit(limit)
    )
    return [
        RunListItem(
            id=str(r.id), kind=r.kind, state=r.state, label=_run_label(db, r), updated_at=r.updated_at
        )
        for r in rows
    ]


@router.get("/ops/runs/{run_id}", response_model=RunInspect)
def inspect_run(run_id: str, db: DbSession, _: SignedIn) -> RunInspect:
    """Everything the engine knows about one run: its state changes, and every attempt of every
    step with its heartbeat, error and AI log. Read-only; no client content beyond step notes."""
    from athena.config import get_settings

    run = _run(db, run_id)
    events = [
        InspectEvent(
            at=e.at,
            event=e.event,
            from_state=e.from_state,
            to_state=e.to_state,
            detail=", ".join(f"{k}: {v}" for k, v in (e.data or {}).items())[:300],
        )
        for e in db.scalars(select(RunEvent).where(RunEvent.run_id == run.id).order_by(RunEvent.id))
    ]
    steps = []
    for r in db.scalars(select(StepRun).where(StepRun.run_id == run.id).order_by(StepRun.created_at)):
        p = r.progress or {}
        steps.append(
            InspectStep(
                id=str(r.id),
                step=r.step,
                status=r.status,
                attempt=r.attempt,
                work_item_id=str(r.work_item_id) if r.work_item_id else None,
                queued_at=r.queued_at,
                started_at=r.started_at,
                heartbeat_at=r.heartbeat_at,
                finished_at=r.finished_at,
                claimed_by=r.claimed_by,
                error=str((r.error or {}).get("message") or (r.error or {}).get("type") or "")[:1000] or None,
                note=str(p.get("note", ""))[:300],
                log=[x for x in p.get("log", []) if isinstance(x, dict)][-40:],
            )
        )
    return RunInspect(
        id=str(run.id),
        kind=run.kind,
        state=run.state,
        label=_run_label(db, run),
        created_at=run.created_at,
        updated_at=run.updated_at,
        events=events,
        steps=steps,
        stale_after_s=get_settings().step_stale_after_seconds,
    )
