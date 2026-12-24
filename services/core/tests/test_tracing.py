"""Traces (ADR-0021): spans per request and per step run, no raw tenant ids, off without an endpoint."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from athena import tracing
from tests.test_clients import _new, client  # noqa: F401  (fixture)
from tests.test_production import TEXT, _photo, _upload, inline  # noqa: F401  (fixture)

_EXPORTER = InMemorySpanExporter()


@pytest.fixture
def spans() -> InMemorySpanExporter:
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):  # the global provider can be set once per process
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(_EXPORTER))
        trace.set_tracer_provider(provider)
    _EXPORTER.clear()
    return _EXPORTER


def test_tracing_is_off_without_an_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ATHENA_OTLP_ENDPOINT", raising=False)
    monkeypatch.setattr(tracing, "_configured", False)
    assert tracing.configure_tracing() is False
    assert tracing._headers("authorization=Bearer x, x-team = athena") == {  # pyright: ignore[reportPrivateUsage]
        "authorization": "Bearer x",
        "x-team": "athena",
    }


def test_requests_and_steps_are_traced(
    client: TestClient,  # noqa: F811
    inline: None,  # noqa: F811
    spans: InMemorySpanExporter,
) -> None:
    k = _new(client, "Traced Bakery")
    fid = _upload(client, k["id"], _photo())
    r = client.post(
        f"/api/clients/{k['id']}/posts",
        json={"file_id": fid, "ratios": ["4:5"], "family": "bottom-scrim", "text": TEXT.model_dump()},
    )
    assert r.status_code == 202, r.text
    names = [s.name for s in spans.get_finished_spans()]
    assert any(n.startswith("POST /api/clients/") for n in names)
    steps = [s for s in spans.get_finished_spans() if s.name.startswith("step ")]
    assert {"step spec.compile", "step media.prepare"} <= {s.name for s in steps}
    attrs = dict(steps[0].attributes or {})
    assert attrs["athena.step_run_id"] and attrs["athena.run_id"]
    assert len(str(attrs["athena.tenant"])) == 16 and "-" not in str(attrs["athena.tenant"])  # hashed


def test_tests_cannot_spend_money() -> None:
    """A real call to a paid provider from a test is refused before it leaves the machine."""
    import os

    import httpx

    assert not [k for k in os.environ if k.endswith("_API_KEY") and k.startswith("ATHENA_")]
    with pytest.raises(RuntimeError, match="must not call real services"):
        httpx.post("https://api.higgsfield.ai/kling-video/v3.0/std/image-to-video", json={})
