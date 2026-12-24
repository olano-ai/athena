"""The run engine against Postgres: transitions, fan-in, leases and the reaper, without a queue."""

import threading
import uuid

import pytest
from sqlalchemy import func, select, update

from athena.db.engine import get_sessionmaker
from athena.db.tables import Artifact, PipelineRun, RunEvent, StepRun, UsageEvent, WorkItem
from athena.orchestration import engine, runner
from athena.orchestration.definitions import IllegalTransition
from tests import fixture_pipeline

TO_GATE_1 = [
    "crawl_ready", "brand_ready", "brandkit_confirmed", "research_ready", "aligned", "alignment_confirmed",
        "directions_ready",
    "direction_picked", "strategy_ready", "calendar_ready", "concepts_ready", "copy_ready", "posts_ready",
]  # fmt: skip


def _run_until_idle(max_rounds: int = 20) -> None:
    """Drive queued step runs in-process, the way a worker would."""
    for _ in range(max_rounds):
        with get_sessionmaker()() as s:
            queued = s.scalars(select(StepRun.id).where(StepRun.status == "queued")).all()
        if not queued:
            return
        for i in queued:
            runner.execute(i, worker_id="test")
    raise AssertionError("step runs kept appearing")


def _state(run_id: uuid.UUID) -> str:
    with get_sessionmaker()() as s:
        run = s.get(PipelineRun, run_id)
        assert run is not None
        return run.state


def test_fixture_run_completes_with_artifacts_ledger_and_events() -> None:
    with get_sessionmaker().begin() as s:
        run_id, applied = engine.start_run(s, "fixture")
    assert applied.to_state == "step_a" and len(applied.step_run_ids) == 1
    _run_until_idle()
    assert _state(run_id) == "completed"
    with get_sessionmaker()() as s:
        kinds = s.scalars(
            select(Artifact.kind).where(Artifact.run_id == run_id).order_by(Artifact.kind)
        ).all()
        assert kinds == ["fixture_a", "fixture_b"]
        events = s.scalars(
            select(RunEvent.event).where(RunEvent.run_id == run_id).order_by(RunEvent.id)
        ).all()
        assert events == ["start", "a_done", "b_done"]
        spend = s.scalar(select(func.sum(UsageEvent.cost_usd_micros)).where(UsageEvent.run_id == run_id))
        assert spend == 2 * fixture_pipeline.COST_USD_MICROS


def test_illegal_event_changes_nothing() -> None:
    with get_sessionmaker().begin() as s:
        run_id, _ = engine.start_run(s, "fixture")
    with pytest.raises(IllegalTransition), get_sessionmaker().begin() as s:
        engine.apply_run_event(s, run_id, "b_done")
    assert _state(run_id) == "step_a"


def test_spending_needs_a_budget_check() -> None:
    with get_sessionmaker().begin() as s:
        run_id, _ = engine.start_run(s, "campaign")
        for e in TO_GATE_1:
            engine.apply_run_event(s, run_id, e)
    with pytest.raises(engine.BudgetCheckRequired), get_sessionmaker().begin() as s:
        engine.apply_run_event(s, run_id, "gate1_approved")
    with get_sessionmaker().begin() as s:
        applied = engine.apply_run_event(s, run_id, "gate1_approved", budget_checked=True)
    assert applied.to_state == "producing"


def test_cancel_withdraws_queued_steps() -> None:
    with get_sessionmaker().begin() as s:
        run_id, applied = engine.start_run(s, "fixture")
        engine.apply_run_event(s, run_id, "cancel")
    assert runner.execute(applied.step_run_ids[0]).status == "skipped"
    with get_sessionmaker()() as s:
        assert s.scalar(select(StepRun.status).where(StepRun.id == applied.step_run_ids[0])) == "cancelled"


@pytest.mark.parametrize("attempt", range(10))
def test_fan_in_settles_exactly_once_when_items_finish_together(attempt: int) -> None:
    with get_sessionmaker().begin() as s:
        run_id, _ = engine.start_run(s, "campaign")
        for e in TO_GATE_1:
            engine.apply_run_event(s, run_id, e)
        engine.apply_run_event(s, run_id, "gate1_approved", budget_checked=True)
        items = []
        for _ in range(2):
            item_id, _a = engine.create_work_item(s, run_id, "work_item.image")
            for e in ("spec_ready_generated", "generated"):
                engine.apply_item_event(s, item_id, e)
            items.append(item_id)
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def finish(item_id: uuid.UUID) -> None:
        try:
            barrier.wait()
            with get_sessionmaker().begin() as s:
                engine.apply_item_event(s, item_id, "qa_pass")
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=finish, args=(i,)) for i in items]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert _state(run_id) == "assembling"  # set.assemble then opens Gate 2 (ADR-0038)
    with get_sessionmaker()() as s:
        settled = s.scalar(
            select(func.count()).where(RunEvent.run_id == run_id, RunEvent.event == "items_settled")
        )
    assert settled == 1


def test_fix_loop_is_bounded() -> None:
    with get_sessionmaker().begin() as s:
        run_id, _ = engine.start_run(s, "campaign")
        for e in TO_GATE_1:
            engine.apply_run_event(s, run_id, e)
        engine.apply_run_event(s, run_id, "gate1_approved", budget_checked=True)
        item_id, _ = engine.create_work_item(s, run_id, "work_item.image")
        engine.apply_item_event(s, item_id, "spec_ready_generated")
        engine.apply_item_event(s, item_id, "generated")
        from athena.orchestration.definitions import qa_failure_event

        while True:
            item = s.get(WorkItem, item_id)
            assert item is not None
            event = qa_failure_event(item.attempt, supplied_plate=False)
            engine.apply_item_event(s, item_id, event)
            if event == "qa_fail_final":
                break
            engine.apply_item_event(s, item_id, "fix_ready")
            engine.apply_item_event(s, item_id, "generated")
        assert item.attempt == 2 and item.state == "needs_attention"
    assert _state(run_id) == "assembling"  # set.assemble then opens Gate 2 (ADR-0038)


def test_a_worker_that_lost_its_lease_writes_nothing() -> None:
    with get_sessionmaker().begin() as s:
        run_id, applied = engine.start_run(s, "fixture")
    [sr_id] = applied.step_run_ids
    original = fixture_pipeline.fixture_a

    def slow_then_lose_lease(ctx: fixture_pipeline.StepContext) -> fixture_pipeline.StepOutput:
        out = original(ctx)
        if ctx.attempt > 1:  # the second worker just does the work
            return out
        # Meanwhile the reaper decided this worker was dead and another worker took the step over.
        with get_sessionmaker().begin() as s2:
            s2.execute(update(StepRun).where(StepRun.id == sr_id).values(status="queued"))
        assert runner.execute(sr_id, worker_id="second").status == "succeeded"
        return out

    from athena.orchestration.steps import STEPS, StepSpec

    STEPS["fixture.a"] = StepSpec("fixture.a", slow_then_lose_lease, "a_done", 30)
    try:
        assert runner.execute(sr_id, worker_id="first").status == "lost_lease"
    finally:
        STEPS["fixture.a"] = StepSpec("fixture.a", original, "a_done", 30)
    with get_sessionmaker()() as s:
        artifacts = s.scalars(
            select(Artifact).where(Artifact.run_id == run_id, Artifact.kind == "fixture_a")
        ).all()
        assert len(artifacts) == 1 and artifacts[0].body["attempt"] == 2
        assert s.scalar(select(func.count()).where(UsageEvent.run_id == run_id)) == 1


def test_reaper_requeues_dead_steps_and_gives_up_after_max_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    from athena.config import get_settings

    with get_sessionmaker().begin() as s:
        run_id, applied = engine.start_run(s, "fixture")
    [sr_id] = applied.step_run_ids
    max_attempts = get_settings().step_max_attempts
    for attempt in range(1, max_attempts + 1):
        with get_sessionmaker().begin() as s:  # a worker claims it, then dies without a heartbeat
            s.execute(
                update(StepRun)
                .where(StepRun.id == sr_id)
                .values(
                    status="running",
                    attempt=attempt,
                    heartbeat_at=func.now() - func.make_interval(0, 0, 0, 0, 1),
                )
            )
        reaped = runner.reap()
        if attempt < max_attempts:
            assert sr_id in reaped.requeued
        else:
            assert sr_id in reaped.failed
    assert _state(run_id) == "failed"
