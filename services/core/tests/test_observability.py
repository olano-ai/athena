"""Observability (ADR-0021): request ids, JSON logs without content, and the health view."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import PipelineRun, StepRun
from athena.observability import JsonFormatter, new_request_id, request_id
from tests.test_clients import _new, client  # noqa: F401  (fixture)


def test_request_ids_are_kept_when_safe_and_echoed(client: TestClient) -> None:  # noqa: F811
    r = client.get("/api/health", headers={"X-Request-Id": "abc12345-from-the-caller"})
    assert r.headers["x-request-id"] == "abc12345-from-the-caller"
    fresh = client.get("/api/health", headers={"X-Request-Id": "<script>"}).headers["x-request-id"]
    assert len(fresh) == 32 and fresh != "<script>"
    assert new_request_id(None) != new_request_id(None)


def test_log_lines_are_json_with_the_request_id() -> None:
    token = request_id.set("req-1234567")
    try:
        record = logging.LogRecord("athena.x", logging.INFO, __file__, 1, "step %s finished", ("plan",), None)
        line = json.loads(JsonFormatter().format(record))
    finally:
        request_id.reset(token)
    assert line["message"] == "step plan finished" and line["request_id"] == "req-1234567"
    assert line["level"] == "info" and line["logger"] == "athena.x"


def test_health_shows_failure_rates_and_stuck_steps(client: TestClient) -> None:  # noqa: F811
    now = datetime.now(UTC)
    k = _new(client, "Health Bakery")  # so the test clean-up removes these rows
    with get_sessionmaker().begin() as s:
        run = PipelineRun(
            tenant_id=uuid.UUID(get_settings().tenant_id),
            workspace_id=uuid.UUID(k["id"]),
            kind="campaign",
            state="planning",
        )
        s.add(run)
        s.flush()

        def sr(
            step: str,
            status: str,
            queued: datetime,
            started: datetime | None,
            finished: datetime | None,
            **kw: object,
        ) -> StepRun:
            return StepRun(
                run_id=run.id,
                step=step,
                idempotency_key=uuid.uuid4().hex,
                status=status,
                queued_at=queued,
                started_at=started,
                finished_at=finished,
                **kw,
            )

        s.add_all(
            [
                sr(
                    "obs.concepts",
                    "succeeded",
                    now - timedelta(minutes=10),
                    now - timedelta(minutes=9),
                    now - timedelta(minutes=8),
                ),
                sr(
                    "obs.concepts",
                    "failed",
                    now - timedelta(minutes=10),
                    now - timedelta(minutes=10),
                    now - timedelta(minutes=9),
                    error={"type": "PlanningError", "message": "x"},
                ),
                sr("obs.generate", "running", now - timedelta(hours=1), now - timedelta(hours=1), None),
            ]
        )
    h = client.get("/api/ops/health", params={"hours": 2}).json()
    concepts = next(s for s in h["steps"] if s["step"] == "obs.concepts")
    assert concepts["runs"] == 2 and concepts["failed"] == 1 and concepts["failure_rate"] == 0.5
    assert (
        concepts["avg_wait_s"] == 30.0
        and concepts["avg_run_s"] == 60.0
        and concepts["last_error"] == "PlanningError"
    )
    assert "obs.generate" in [x["step"] for x in h["stuck"]]
    assert 0 < h["failure_rate"] <= 1
