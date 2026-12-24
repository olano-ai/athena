"""Observability (ADR-0021): structured JSON logs with correlation ids, never customer content.

The system of record is Postgres (provenance, step_run, run_event, usage_event); logs are for
following one request or one step through the system. Each API request gets an ``X-Request-Id`` (kept
from the caller when it is a plain token), and every log line carries it with the run and step-run
ids when there are any. Exporting traces (OpenTelemetry) waits for a destination on DigitalOcean.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
run_ids: contextvars.ContextVar[dict[str, str]] = contextvars.ContextVar("run_ids", default={})  # noqa: B039
TOKEN = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "at": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        rid = request_id.get()
        if rid:
            out["request_id"] = rid
        out.update(run_ids.get())
        if record.exc_info:
            out["error"] = self.formatException(record.exc_info).splitlines()[-1][:500]
        return json.dumps(out, ensure_ascii=False)


def configure_logging(level: int = logging.INFO) -> None:
    """JSON lines on stderr for the athena loggers; idempotent."""
    logger = logging.getLogger("athena")
    if any(isinstance(h.formatter, JsonFormatter) for h in logger.handlers):
        return
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False


def new_request_id(incoming: str | None) -> str:
    return incoming if incoming and TOKEN.match(incoming) else uuid.uuid4().hex


async def request_ids(request: Any, call_next: Callable[[Any], Awaitable[Any]]) -> Any:
    """FastAPI middleware: one id per request, echoed in the response."""
    from athena.tracing import tracer

    rid = new_request_id(request.headers.get("x-request-id"))
    token = request_id.set(rid)
    try:
        with tracer.start_as_current_span(
            f"{request.method} {request.url.path}",
            attributes={"http.request.method": request.method, "athena.request_id": rid},
        ) as span:
            response = await call_next(request)
            span.set_attribute("http.response.status_code", response.status_code)
    finally:
        request_id.reset(token)
    response.headers["X-Request-Id"] = rid
    return response
