"""Runs one step run under a lease, and the reaper that recovers lost ones (ADR-0002).

The lease is the ``step_run`` row: a worker claims it by moving it from ``queued`` to ``running``
and bumping ``attempt``. Every later write is fenced on that attempt, so a worker that was presumed
dead and comes back cannot overwrite the work of the worker that took over. Paid calls inside a
step use keys that do not include the attempt (``StepContext.call_key``), so a retry is the same
call to the provider and to the usage ledger.

Steps that raise are marked failed and raise ``step_failed`` on their run or work item. Retrying
transient provider errors belongs in the provider client wrapper, not here.
"""

from __future__ import annotations

import logging
import os
import socket
import threading
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from athena import actions
from athena.artifacts import write_artifact
from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import PipelineRun, StepRun, WorkItem
from athena.orchestration import engine
from athena.orchestration.definitions import IllegalTransition, get_machine
from athena.orchestration.steps import STEPS, StepContext

log = logging.getLogger(__name__)


def worker_identity() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


class _Heartbeat:
    def __init__(self, step_run_id: uuid.UUID, attempt: int, interval: float) -> None:
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._beat, args=(step_run_id, attempt, interval), daemon=True)

    def _beat(self, step_run_id: uuid.UUID, attempt: int, interval: float) -> None:
        sessions = get_sessionmaker()
        while not self._stop.wait(interval):
            try:
                with sessions.begin() as s:
                    s.execute(
                        update(StepRun)
                        .where(
                            StepRun.id == step_run_id, StepRun.attempt == attempt, StepRun.status == "running"
                        )
                        .values(heartbeat_at=func.now())
                    )
            except Exception:  # a missed beat is recoverable; the reaper decides
                log.warning("heartbeat failed for step run %s", step_run_id, exc_info=True)

    def __enter__(self) -> _Heartbeat:
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        self._thread.join(timeout=5)


@dataclass
class Outcome:
    status: str  # skipped | succeeded | failed | lost_lease
    enqueue: list[uuid.UUID] = field(default_factory=list[uuid.UUID])


def _raise_on_owner(session: Session, sr: StepRun, event: str) -> engine.Applied | None:
    """Raise an event on the step's work item, or its run. Ignore it if the owner already ended."""
    run = engine.lock_run(session, sr.run_id)
    if run is None or run.state in get_machine(run.kind).final:
        return None
    if sr.work_item_id is not None:
        item = session.get(WorkItem, sr.work_item_id)
        if item is None or item.state in get_machine(item.kind).final:
            return None
        return engine.apply_item_event(session, sr.work_item_id, event, data={"step_run_id": str(sr.id)})
    return engine.apply_run_event(session, sr.run_id, event, data={"step_run_id": str(sr.id)})


def _fail(step_run_id: uuid.UUID, attempt: int, error: dict[str, str]) -> Outcome:
    with get_sessionmaker().begin() as s:
        sr = s.scalars(
            select(StepRun)
            .where(StepRun.id == step_run_id, StepRun.attempt == attempt, StepRun.status == "running")
            .with_for_update()
        ).first()
        if sr is None:
            return Outcome("lost_lease")
        sr.status, sr.error, sr.finished_at = "failed", error, func.now()
        s.flush()
        try:
            applied = _raise_on_owner(s, sr, "step_failed")
        except IllegalTransition:
            applied = None  # the owner is waiting on a person; the failure is still on record
        return Outcome("failed", applied.all_step_run_ids() if applied else [])


MAX_LOG = 40


def _step_log_saver(ctx: StepContext):  # type: ignore[no-untyped-def]
    """Save a step's AI sub-steps on its step run: `ai` (what it is doing now) and `log` (all of
    them), merged into `progress` so the step's own counts stay. Fenced on the attempt."""
    from sqlalchemy import cast
    from sqlalchemy.dialects.postgresql import JSONB

    def save(a: actions.Action) -> None:
        lines = [
            {
                "title": s.title,
                "status": s.status,
                "note": s.note,
                "started_at": s.started_at.isoformat(),
                "finished_at": s.finished_at.isoformat() if s.finished_at else None,
            }
            for s in list(a.steps)[-MAX_LOG:]
        ]
        now = next((x for x in reversed(lines) if x["status"] == "running"), None)
        extra = {"log": lines, "ai": now}
        try:
            with ctx.sessions.begin() as s:
                s.execute(
                    update(StepRun)
                    .where(StepRun.id == ctx.step_run_id, StepRun.attempt == ctx.attempt)
                    .values(
                        progress=func.coalesce(StepRun.progress, cast({}, JSONB)).op("||")(cast(extra, JSONB))
                    )
                )
        except Exception:  # noqa: BLE001 - the log is for people watching; the step goes on
            log.warning("could not save the AI log for step run %s", ctx.step_run_id, exc_info=True)

    return save


def execute(step_run_id: uuid.UUID, *, worker_id: str | None = None) -> Outcome:
    settings = get_settings()
    sessions = get_sessionmaker()
    with sessions.begin() as s:
        sr = s.scalars(
            update(StepRun)
            .where(StepRun.id == step_run_id, StepRun.status == "queued")
            .values(
                status="running",
                attempt=StepRun.attempt + 1,
                started_at=func.now(),
                heartbeat_at=func.now(),
                claimed_by=worker_id or worker_identity(),
            )
            .returning(StepRun)
        ).first()
        if sr is None:
            return Outcome("skipped")
        run = s.get(PipelineRun, sr.run_id)
        assert run is not None
        ctx = StepContext(
            step=sr.step,
            step_run_id=sr.id,
            run_id=sr.run_id,
            work_item_id=sr.work_item_id,
            tenant_id=run.tenant_id,
            workspace_id=run.workspace_id,
            attempt=sr.attempt,
            idempotency_key=sr.idempotency_key,
            sessions=sessions,
        )
    spec = STEPS.get(ctx.step)
    if spec is None:
        return _fail(
            step_run_id, ctx.attempt, {"type": "UnknownStep", "message": f"no step named {ctx.step!r}"}
        )
    from opentelemetry.trace import Status, StatusCode

    from athena.tracing import hashed, tracer

    try:
        with (
            tracer.start_as_current_span(
                f"step {ctx.step}",
                attributes={
                    "athena.step": ctx.step,
                    "athena.step_run_id": str(ctx.step_run_id),
                    "athena.run_id": str(ctx.run_id),
                    "athena.work_item_id": str(ctx.work_item_id or ""),
                    "athena.attempt": ctx.attempt,
                    "athena.tenant": hashed(ctx.tenant_id),
                },
            ) as span,
            _Heartbeat(step_run_id, ctx.attempt, settings.step_heartbeat_seconds),
        ):
            # ADR-0067: the AI calls inside the step report their sub-steps and a log on the step run.
            act, token = actions.attach(f"step-{step_run_id}", ctx.step, _step_log_saver(ctx))
            ok = False
            try:
                output = spec.fn(ctx)
                ok = True
            except Exception as exc:
                span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
                actions.step("Stopped", f"{type(exc).__name__}: {str(exc)[:200]}")
                raise
            finally:
                actions.detach(act, token, ok)
    except Exception as exc:
        log.exception("step %s (%s) failed", ctx.step, step_run_id)
        return _fail(step_run_id, ctx.attempt, {"type": type(exc).__name__, "message": str(exc)[:2000]})

    try:
        with sessions.begin() as s:
            sr = s.scalars(
                select(StepRun)
                .where(StepRun.id == step_run_id, StepRun.attempt == ctx.attempt, StepRun.status == "running")
                .with_for_update()
            ).first()
            if sr is None:
                return Outcome("lost_lease")  # another worker owns it now; write nothing
            sr.status, sr.finished_at = "succeeded", func.now()
            for new in output.artifacts:
                write_artifact(
                    s,
                    new,
                    tenant_id=ctx.tenant_id,
                    producer=f"step:{ctx.step}",
                    workspace_id=ctx.workspace_id,
                    run_id=ctx.run_id,
                    step=ctx.step,
                    step_run_id=ctx.step_run_id,
                    attempt=ctx.attempt,
                )
            event = output.event or spec.on_success
            applied = _raise_on_owner(s, sr, event) if event else None
            return Outcome("succeeded", applied.all_step_run_ids() if applied else [])
    except IllegalTransition as exc:
        log.error("step %s produced an event its owner cannot take: %s", ctx.step, exc)
        tb = traceback.format_exc(limit=3)
        return _fail(
            step_run_id, ctx.attempt, {"type": "IllegalTransition", "message": str(exc), "trace": tb}
        )


@dataclass
class Reaped:
    requeued: list[uuid.UUID] = field(default_factory=list[uuid.UUID])
    resent: list[uuid.UUID] = field(default_factory=list[uuid.UUID])
    failed: list[uuid.UUID] = field(default_factory=list[uuid.UUID])
    enqueue: list[uuid.UUID] = field(default_factory=list[uuid.UUID])


def reap() -> Reaped:
    """Recover step runs whose worker died or hung, and resend queued ones whose job went missing."""
    settings = get_settings()
    out = Reaped()
    with get_sessionmaker().begin() as s:
        stale = s.scalars(
            select(StepRun)
            .where(
                StepRun.status == "running",
                or_(
                    StepRun.heartbeat_at < func.now() - timedelta(seconds=settings.step_stale_after_seconds),
                    StepRun.started_at + func.make_interval(0, 0, 0, 0, 0, 0, StepRun.timeout_s) < func.now(),
                ),
            )
            .with_for_update(skip_locked=True)
        ).all()
        for sr in stale:
            if sr.attempt >= settings.step_max_attempts:
                sr.status, sr.finished_at = "failed", func.now()
                sr.error = {"type": "LeaseExpired", "message": f"no progress after {sr.attempt} attempts"}
                s.flush()
                try:
                    applied = _raise_on_owner(s, sr, "step_failed")
                except IllegalTransition:
                    applied = None
                out.failed.append(sr.id)
                out.enqueue += applied.all_step_run_ids() if applied else []
            else:
                sr.status, sr.queued_at, sr.claimed_by = "queued", func.now(), None
                out.requeued.append(sr.id)
        lost = s.scalars(
            select(StepRun)
            .where(
                StepRun.status == "queued",
                StepRun.queued_at < func.now() - timedelta(seconds=settings.step_requeue_after_seconds),
            )
            .with_for_update(skip_locked=True)
        ).all()
        for sr in lost:
            sr.queued_at = func.now()
            out.resent.append(sr.id)
    out.enqueue += out.requeued + out.resent
    return out
