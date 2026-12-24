"""A two-step fixture pipeline with a fake paid provider, for engine tests and the chaos test.

The fake provider charges once per idempotency key, like a provider that honours idempotency keys.
It records every call in ``fake_provider_charge`` so tests can compare what was charged with what
the usage ledger captured.
"""

import os
import random
import time
import uuid

from sqlalchemy import Connection, text

from athena.artifacts import NewArtifact
from athena.db.engine import get_engine
from athena.orchestration.definitions import Machine, Transition, register
from athena.orchestration.steps import StepContext, StepOutput, step

FIXTURE = register(
    Machine(
        name="fixture",
        initial="created",
        final=frozenset({"completed", "failed", "cancelled"}),
        table={
            ("created", "start"): Transition("step_a", ("fixture.a",)),
            ("step_a", "a_done"): Transition("step_b", ("fixture.b",)),
            ("step_b", "b_done"): Transition("completed"),
            ("step_a", "step_failed"): Transition("failed"),
            ("step_b", "step_failed"): Transition("failed"),
            ("created", "cancel"): Transition("cancelled"),
            ("step_a", "cancel"): Transition("cancelled"),
            ("step_b", "cancel"): Transition("cancelled"),
        },
    )
)

COST_USD_MICROS = 40_000  # four US cents per fake image


def ensure_fake_provider(conn: Connection) -> None:
    conn.execute(
        text(
            "CREATE TABLE IF NOT EXISTS fake_provider_charge ("
            " key text PRIMARY KEY, calls int NOT NULL DEFAULT 1, at timestamptz NOT NULL DEFAULT now())"
        )
    )


def fake_generate(key: str) -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "INSERT INTO fake_provider_charge (key) VALUES (:k)"
                " ON CONFLICT (key) DO UPDATE SET calls = fake_provider_charge.calls + 1"
            ),
            {"k": key},
        )


def _pause() -> None:
    longest = float(os.environ.get("ATHENA_FIXTURE_SLEEP", "0"))
    if longest:
        time.sleep(random.uniform(0, longest))


def _paid_step(ctx: StepContext, kind: str, inputs: dict[str, str]) -> StepOutput:
    _pause()
    key = ctx.call_key("fake.generate")
    fake_generate(key)
    _pause()
    ctx.meter(
        call_key=key,
        provider="fake",
        endpoint="generate",
        units=1,
        unit_type="image",
        cost_usd_micros=COST_USD_MICROS,
        funding_source="agency",
    )
    _pause()
    return StepOutput(
        [
            NewArtifact(
                kind=kind,
                body={"step_run": str(ctx.step_run_id), "attempt": ctx.attempt},
                inputs={uuid.UUID(k): v for k, v in inputs.items()},
                model_provider="fake",
                cost_usd_micros=COST_USD_MICROS,
            )
        ]
    )


@step("fixture.a", on_success="a_done", timeout_s=30)
def fixture_a(ctx: StepContext) -> StepOutput:
    return _paid_step(ctx, "fixture_a", {})


@step("fixture.b", on_success="b_done", timeout_s=30)
def fixture_b(ctx: StepContext) -> StepOutput:
    [a] = ctx.run_artifacts("fixture_a")
    return _paid_step(ctx, "fixture_b", {str(a.artifact_id): "source"})
