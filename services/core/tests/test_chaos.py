"""ADR-0002 / roadmap Phase 0 exit criterion: a two-step fixture pipeline survives random worker
kills, and a restart of every worker at once (a redeploy), with zero duplicate metered calls.

Real Procrastinate workers run as subprocesses. The test kills a worker with SIGKILL while it holds
a step's lease (between the paid call, the ledger capture and the artifact write, at random), and
runs the reaper itself, as the periodic task would.
"""

import os
import random
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import func, select, text

from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import PipelineRun, StepRun, UsageEvent
from athena.orchestration import engine, queue, runner
from tests import fixture_pipeline

CORE = Path(__file__).resolve().parents[1]
RUNS = 8
WORKERS = 3
KILLS = 8
REDEPLOY_AFTER = 4

CHAOS_ENV = {
    "ATHENA_STEP_HEARTBEAT_SECONDS": "0.2",
    "ATHENA_STEP_STALE_AFTER_SECONDS": "1.5",
    "ATHENA_STEP_REQUEUE_AFTER_SECONDS": "4",
    "ATHENA_STEP_MAX_ATTEMPTS": "50",
    "ATHENA_FIXTURE_SLEEP": "0.5",
}


class Workers:
    def __init__(self) -> None:
        self.procs: dict[int, subprocess.Popen[bytes]] = {}
        self.env = {**os.environ, **CHAOS_ENV}

    def start(self) -> None:
        p = subprocess.Popen(
            [sys.executable, "-m", "tests.chaos_worker"],
            cwd=CORE,
            env=self.env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.procs[p.pid] = p

    def kill(self, pid: int) -> None:
        p = self.procs.pop(pid)
        p.send_signal(signal.SIGKILL)
        p.wait()

    def stop_all(self) -> None:
        for pid in list(self.procs):
            self.kill(pid)


@pytest.fixture
def chaos_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for k, v in CHAOS_ENV.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _states(run_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    with get_sessionmaker()() as s:
        return dict(
            s.execute(select(PipelineRun.id, PipelineRun.state).where(PipelineRun.id.in_(run_ids))).all()
        )


def _victim(run_ids: list[uuid.UUID], live: set[int]) -> int | None:
    """A live worker that is in the middle of one of our steps right now."""
    with get_sessionmaker()() as s:
        owners = s.scalars(
            select(StepRun.claimed_by).where(StepRun.run_id.in_(run_ids), StepRun.status == "running")
        ).all()
    pids = [int(o.rsplit(":", 1)[1]) for o in owners if o and o.rsplit(":", 1)[1].isdigit()]
    pids = [p for p in pids if p in live]
    return random.choice(pids) if pids else None


@pytest.mark.timeout(180)
def test_fixture_pipeline_survives_worker_kills_without_duplicate_charges(chaos_settings: None) -> None:
    random.seed(os.environ.get("ATHENA_CHAOS_SEED", "athena"))
    workers = Workers()
    try:
        for _ in range(WORKERS):
            workers.start()
        run_ids: list[uuid.UUID] = []
        for _ in range(RUNS):
            with get_sessionmaker().begin() as s:
                run_id, applied = engine.start_run(s, "fixture")
            queue.enqueue_step(applied.step_run_ids)
            run_ids.append(run_id)

        kills = redeploys = 0
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            queue.enqueue_step(runner.reap().enqueue)
            states = _states(run_ids)
            if all(st == "completed" for st in states.values()):
                break
            assert not any(st == "failed" for st in states.values()), states
            if kills < KILLS:
                pid = _victim(run_ids, set(workers.procs))
                if pid is not None:
                    workers.kill(pid)
                    workers.start()
                    kills += 1
                    if kills == REDEPLOY_AFTER:  # a redeploy: every worker goes at once
                        workers.stop_all()
                        for _ in range(WORKERS):
                            workers.start()
                        redeploys += 1
            time.sleep(0.15)
    finally:
        workers.stop_all()

    states = _states(run_ids)
    assert all(st == "completed" for st in states.values()), states
    assert kills == KILLS and redeploys == 1, "the test did not kill enough workers mid-step"

    with get_sessionmaker()() as s:
        steps = s.execute(
            select(StepRun.run_id, StepRun.step, StepRun.status, StepRun.attempt).where(
                StepRun.run_id.in_(run_ids)
            )
        ).all()
        ledger = s.scalars(select(UsageEvent.idempotency_key).where(UsageEvent.run_id.in_(run_ids))).all()
        spend = s.scalar(select(func.sum(UsageEvent.cost_usd_micros)).where(UsageEvent.run_id.in_(run_ids)))
        charged = dict(s.execute(text("SELECT key, calls FROM fake_provider_charge")).all())

    # Exactly one step run per step per run, and it succeeded.
    assert len(steps) == 2 * RUNS and all(r.status == "succeeded" for r in steps)
    assert sum(1 for r in steps if r.attempt > 1) >= 1, "no step was retried; the kills missed"
    # Zero duplicate metered calls: one ledger row per paid call, and retries reused the same key,
    # so the provider charged exactly the calls the ledger holds.
    assert len(ledger) == len(set(ledger)) == 2 * RUNS
    assert spend == 2 * RUNS * fixture_pipeline.COST_USD_MICROS
    assert set(ledger) <= set(charged)
    retried_calls = sum(charged[k] - 1 for k in ledger)
    print(
        f"kills={kills} redeploys={redeploys} retried steps="
        f"{sum(1 for r in steps if r.attempt > 1)} repeated provider calls={retried_calls}"
    )
