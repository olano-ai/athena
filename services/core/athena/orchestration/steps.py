"""Step registry. A step is a function from a StepContext to a StepOutput (ADR-0001, ADR-0003)."""

from __future__ import annotations

import hashlib
import logging
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import cast, func, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session, sessionmaker

from athena.artifacts import NewArtifact
from athena.db.tables import Artifact, StepRun
from athena.metering.ledger import FundingSource, Usage, capture

log = logging.getLogger(__name__)

# What a tally keeps for the screen: the latest items only, each one line.
MAX_ITEMS = 12
MAX_TEXT = 160


@dataclass(frozen=True)
class StepOutput:
    artifacts: list[NewArtifact] = field(default_factory=list[NewArtifact])
    # The event to raise on success. None means the step's registered on_success event.
    event: str | None = None


@dataclass(frozen=True)
class StepContext:
    step: str
    step_run_id: uuid.UUID
    run_id: uuid.UUID
    work_item_id: uuid.UUID | None
    tenant_id: uuid.UUID
    workspace_id: uuid.UUID | None
    attempt: int
    idempotency_key: str
    sessions: sessionmaker[Session]

    def call_key(self, label: str = "main") -> str:
        """Key for one external call. Stable across retries of this step run, so a provider that
        honours idempotency keys, and the ledger, see a retried call as the same call."""
        return hashlib.sha256(f"{self.idempotency_key}|{label}".encode()).hexdigest()

    def meter(
        self,
        *,
        call_key: str,
        provider: str,
        endpoint: str,
        units: int,
        unit_type: str,
        cost_usd_micros: int,
        funding_source: FundingSource,
    ) -> bool:
        """Capture a paid call in its own transaction, straight after the call returns, so a crash
        later in the step cannot lose it. Returns False if this call was already captured."""
        with self.sessions.begin() as session:
            return capture(
                session,
                Usage(
                    idempotency_key=call_key,
                    tenant_id=self.tenant_id,
                    workspace_id=self.workspace_id,
                    run_id=self.run_id,
                    step_run_id=self.step_run_id,
                    provider=provider,
                    endpoint=endpoint,
                    units=units,
                    unit_type=unit_type,
                    cost_usd_micros=cost_usd_micros,
                    funding_source=funding_source,
                ),
            )

    def tally(self, total: int, note: str = "") -> Tally:
        """Start counting this step's parts (lenses, batches, captions) so the screen can show them."""
        t = Tally(self, total, note)
        t.save()
        return t

    def run_artifacts(self, kind: str) -> list[Artifact]:
        with self.sessions() as session:
            return list(
                session.scalars(
                    select(Artifact)
                    .where(Artifact.run_id == self.run_id, Artifact.kind == kind)
                    .order_by(Artifact.created_at)
                )
            )


class Tally:
    """A step's progress, saved on its step run in its own transaction, fenced on the attempt.

    Best effort: a failed save is logged and the step carries on. Safe to tick from a thread pool.
    Progress is for people watching; artifacts are still written only when the step succeeds.
    """

    def __init__(self, ctx: StepContext, total: int, note: str = "") -> None:
        self._ctx = ctx
        self._lock = threading.Lock()
        self.total = max(0, total)
        self.done = 0
        self.note = note[:MAX_TEXT]
        self.items: list[str] = []

    def tick(self, item: str = "", *, note: str | None = None) -> None:
        """One part finished; `item` is a short line on what it produced (a name, a headline)."""
        with self._lock:
            self.done += 1
            if item:
                self.items = [*self.items, item[:MAX_TEXT]][-MAX_ITEMS:]
            if note is not None:
                self.note = note[:MAX_TEXT]
            self._save_locked()

    def say(self, note: str, *, total: int | None = None) -> None:
        """Change what the step says it is doing (and, optionally, how many parts there are)."""
        with self._lock:
            self.note = note[:MAX_TEXT]
            if total is not None:
                self.total = max(0, total)
            self._save_locked()

    def save(self) -> None:
        with self._lock:
            self._save_locked()

    def _save_locked(self) -> None:
        body = {"done": self.done, "total": self.total, "note": self.note, "items": list(self.items)}
        try:
            with self._ctx.sessions.begin() as s:
                s.execute(
                    update(StepRun)
                    .where(
                        StepRun.id == self._ctx.step_run_id,
                        StepRun.attempt == self._ctx.attempt,
                        StepRun.status == "running",
                    )
                    # Merged, so the AI sub-steps and log saved beside it (runner) stay.
                    .values(
                        progress=func.coalesce(StepRun.progress, cast({}, JSONB)).op("||")(cast(body, JSONB))
                    )
                )
        except Exception:  # noqa: BLE001 - progress is for the screen; the step must not fail on it
            log.warning("could not save progress for step run %s", self._ctx.step_run_id, exc_info=True)


StepFn = Callable[[StepContext], StepOutput]


@dataclass(frozen=True)
class StepSpec:
    name: str
    fn: StepFn
    on_success: str | None
    timeout_s: int = 600


STEPS: dict[str, StepSpec] = {}
DEFAULT_TIMEOUT_S = 600


def step(
    name: str, *, on_success: str | None, timeout_s: int = DEFAULT_TIMEOUT_S
) -> Callable[[StepFn], StepFn]:
    def register(fn: StepFn) -> StepFn:
        existing = STEPS.get(name)
        if existing is not None and existing.fn is not fn:
            raise ValueError(f"step {name!r} is already registered")
        STEPS[name] = StepSpec(name, fn, on_success, timeout_s)
        return fn

    return register
