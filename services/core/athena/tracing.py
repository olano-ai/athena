"""OpenTelemetry traces (ADR-0021): one span per step run and per API request, usage as span events.

Off unless ``ATHENA_OTLP_ENDPOINT`` is set (an OTLP/HTTP traces URL, e.g. a collector, Grafana,
Honeycomb or a self-hosted Langfuse/Jaeger). ``ATHENA_OTLP_HEADERS`` holds any auth headers as
``name=value`` pairs separated by commas; it is a secret. Without the endpoint the OpenTelemetry API
stays a no-op, so the spans cost almost nothing. Postgres stays the system of record; traces are for
debugging. Tenant ids are hashed; no prompts, copy or other customer content go into spans.
"""

from __future__ import annotations

import hashlib
import os

from opentelemetry import trace

_configured = False
tracer = trace.get_tracer("athena")


def hashed(value: object) -> str:
    return hashlib.sha256(str(value).encode()).hexdigest()[:16]


def _headers(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in raw.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def configure_tracing(service: str = "athena-backend") -> bool:
    """Install the exporter once per process when an endpoint is configured. Returns whether it did."""
    global _configured
    endpoint = os.environ.get("ATHENA_OTLP_ENDPOINT", "").strip()
    if _configured or not endpoint:
        return _configured
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(
        resource=Resource.create(
            {
                "service.name": service,
                "deployment.environment": os.environ.get("ATHENA_ENV", "development"),
            }
        )
    )
    exporter = OTLPSpanExporter(
        endpoint=endpoint, headers=_headers(os.environ.get("ATHENA_OTLP_HEADERS", ""))
    )
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    _configured = True
    return True
