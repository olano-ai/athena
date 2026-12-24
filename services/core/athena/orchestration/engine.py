"""Applies transitions to runs and work items (ADR-0002).

Every transition runs inside the caller's transaction: it locks the row, checks the table, moves
the state, appends a ``run_event`` and creates the ``step_run`` rows to enqueue. The caller sends
the returned step-run ids to the queue *after* commit; if that send is lost, the reaper resends.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from athena.config import get_settings
from athena.db.tables import PipelineRun, RunEvent, StepRun, WorkItem
from athena.orchestration.definitions import WORK_ITEM_SETTLED, Machine, get_machine
from athena.orchestration.steps import DEFAULT_TIMEOUT_S, STEPS


class BudgetCheckRequired(Exception):
    """The transition spends money and the caller has not passed the budget check (ADR-0044)."""


@dataclass
class Applied:
    from_state: str
    to_state: str
    step_run_ids: list[uuid.UUID] = field(default_factory=list[uuid.UUID])
    settled_run: Applied | None = None
    released: list[Applied] = field(default_factory=list["Applied"])

    def all_step_run_ids(self) -> list[uuid.UUID]:
        nested = self.settled_run.all_step_run_ids() if self.settled_run else []
        freed = [i for a in self.released for i in a.all_step_run_ids()]
        return [*self.step_run_ids, *freed, *nested]


# Called in the same transaction when a work item settles; returns the ids of waiting work items
# to start now (a carousel's later frames wait for frame 1, ADR-0038). Registered by step modules.
ReleaseHook = Callable[[Session, WorkItem], list[uuid.UUID]]
RELEASE_HOOKS: list[ReleaseHook] = []


def step_run_key(run_id: uuid.UUID, work_item_id: uuid.UUID | None, step: str, cause_event_id: int) -> str:
    """Deterministic key for a step run: one per (run, work item, step, the transition that asked
    for it). Re-entering a state later (a revision loop) is a new transition and a new key."""
    raw = f"{run_id}|{work_item_id or '-'}|{step}|{cause_event_id}"
    return hashlib.sha256(raw.encode()).hexdigest()


def lock_run(session: Session, run_id: uuid.UUID) -> PipelineRun | None:
    """Lock a run for a state change. Lock order is always run, then work item.

    ``FOR NO KEY UPDATE`` so that inserts referencing the run (run_event, step_run), which take a
    key-share lock, do not deadlock against it.
    """
    return session.scalars(
        select(PipelineRun).where(PipelineRun.id == run_id).with_for_update(key_share=True)
    ).first()


def _record(
    session: Session, run_id: uuid.UUID, event: str, frm: str, to: str, data: dict[str, Any] | None
) -> int:
    ev = RunEvent(run_id=run_id, event=event, from_state=frm, to_state=to, data=data)
    session.add(ev)
    session.flush()
    from athena import webhooks  # ADR-0018: owed to the client's endpoints, if switched on

    webhooks.on_transition(session, run_id, event, frm, to, data)
    return ev.id


def _create_step_runs(
    session: Session, run_id: uuid.UUID, work_item_id: uuid.UUID | None, steps: tuple[str, ...], cause: int
) -> list[uuid.UUID]:
    ids: list[uuid.UUID] = []
    for name in steps:
        spec = STEPS.get(name)
        sr = StepRun(
            run_id=run_id,
            work_item_id=work_item_id,
            step=name,
            idempotency_key=step_run_key(run_id, work_item_id, name, cause),
            status="queued",
            attempt=0,
            timeout_s=spec.timeout_s if spec else DEFAULT_TIMEOUT_S,
        )
        session.add(sr)
        session.flush()
        ids.append(sr.id)
    return ids


def _cancel_queued(session: Session, run_id: uuid.UUID, work_item_id: uuid.UUID | None) -> None:
    stmt = update(StepRun).where(StepRun.run_id == run_id, StepRun.status == "queued")
    if work_item_id is not None:
        stmt = stmt.where(StepRun.work_item_id == work_item_id)
    session.execute(stmt.values(status="cancelled", finished_at=func.now()))


def start_run(
    session: Session,
    kind: str,
    *,
    workspace_id: uuid.UUID | None = None,
    data: dict[str, Any] | None = None,
    event: str = "start",
) -> tuple[uuid.UUID, Applied]:
    machine = get_machine(kind)
    run = PipelineRun(
        tenant_id=uuid.UUID(get_settings().tenant_id),
        workspace_id=workspace_id,
        kind=kind,
        state=machine.initial,
    )
    session.add(run)
    session.flush()
    return run.id, apply_run_event(session, run.id, event, data=data)


def apply_run_event(
    session: Session,
    run_id: uuid.UUID,
    event: str,
    *,
    data: dict[str, Any] | None = None,
    budget_checked: bool = False,
) -> Applied:
    run = lock_run(session, run_id)
    if run is None:
        raise LookupError(f"run {run_id} not found")
    machine = get_machine(run.kind)
    t = machine.next(run.state, event)
    if t.budget_checked and not budget_checked:
        raise BudgetCheckRequired(f"{machine.name}: {run.state} -> {t.to} on {event!r} needs a budget check")
    frm = run.state
    cause = _record(session, run_id, event, frm, t.to, data)
    run.state = t.to
    run.updated_at = func.now()
    if t.to in machine.final:
        _cancel_queued(session, run_id, None)
        session.execute(
            update(WorkItem)
            .where(WorkItem.run_id == run_id, WorkItem.state.not_in(WORK_ITEM_SETTLED))
            .values(state="cancelled", updated_at=func.now())
        )
    return Applied(frm, t.to, _create_step_runs(session, run_id, None, t.enqueue, cause))


def create_work_item(
    session: Session,
    run_id: uuid.UUID,
    kind: str,
    *,
    data: dict[str, Any] | None = None,
    event: str = "start",
) -> tuple[uuid.UUID, Applied]:
    """Create a work item and raise its first event: "start", or "wait" for one started later."""
    machine = get_machine(kind)
    item = WorkItem(run_id=run_id, kind=kind, state=machine.initial, attempt=0)
    session.add(item)
    session.flush()
    return item.id, apply_item_event(session, item.id, event, data=data)


def apply_item_event(
    session: Session, item_id: uuid.UUID, event: str, *, data: dict[str, Any] | None = None
) -> Applied:
    run_id = session.scalar(select(WorkItem.run_id).where(WorkItem.id == item_id))
    if run_id is None:
        raise LookupError(f"work item {item_id} not found")
    lock_run(session, run_id)
    item = session.scalars(select(WorkItem).where(WorkItem.id == item_id).with_for_update()).one()
    machine: Machine = get_machine(item.kind)
    t = machine.next(item.state, event)
    frm = item.state
    cause = _record(
        session, item.run_id, f"item.{event}", frm, t.to, {"work_item_id": str(item_id), **(data or {})}
    )
    item.state = t.to
    item.updated_at = func.now()
    if t.to == "fixing":
        item.attempt += 1
    if t.to in machine.final:
        _cancel_queued(session, item.run_id, item_id)
    applied = Applied(frm, t.to, _create_step_runs(session, item.run_id, item_id, t.enqueue, cause))
    if t.to in WORK_ITEM_SETTLED:
        session.flush()
        for hook in RELEASE_HOOKS:
            for waiting in hook(session, item):
                applied.released.append(
                    apply_item_event(session, waiting, "start", data={"released_by": str(item_id)})
                )
        applied.settled_run = settle_if_complete(session, item.run_id)
    return applied


def settle_if_complete(session: Session, run_id: uuid.UUID) -> Applied | None:
    """Fan-in: move a producing run on once every work item is settled.

    The run row is locked before counting, so of two items settling at once exactly one sees zero
    unsettled items and raises ``items_settled``.
    """
    run = lock_run(session, run_id)
    if run is None or run.state != "producing":
        return None
    unsettled = session.scalar(
        select(func.count())
        .select_from(WorkItem)
        .where(WorkItem.run_id == run_id, WorkItem.state.not_in(WORK_ITEM_SETTLED))
    )
    if unsettled:
        return None
    return apply_run_event(session, run_id, "items_settled")
