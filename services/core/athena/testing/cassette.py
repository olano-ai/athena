"""Record/replay of provider HTTP calls (ADR-0025): pay for a real response once, replay it free.

A cassette is a JSON file of request/response pairs in order. ``ReplayTransport`` serves them to
the provider code under test, checking that each request matches the recorded method and path, so
tests run against the provider's real response shapes at no cost and with no network.
``RecordingTransport`` wraps the real transport and writes a cassette; it is used only by the
deliberate ``scripts/record.py`` command, never in CI. Recording scrubs secrets: request headers
are dropped, values listed in ``scrub`` are replaced, and large binary bodies (videos, images) are
stored as a short placeholder with their size.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

BINARY_LIMIT = 4096


class CassetteMismatch(AssertionError):
    """The code under test sent a request the cassette does not have next."""


def _body(content: bytes, content_type: str, scrub: list[str]) -> dict[str, Any]:
    if "json" in content_type:
        text = content.decode("utf-8", errors="replace")
        for s in scrub:
            text = text.replace(s, "[SCRUBBED]")
        return {"json": json.loads(text) if text else None}
    if len(content) > BINARY_LIMIT:
        return {"b64": base64.b64encode(content[:64]).decode(), "size": len(content), "truncated": True}
    return {"b64": base64.b64encode(content).decode()}


@dataclass
class Cassette:
    path: Path
    interactions: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    meta: dict[str, Any] = field(default_factory=dict[str, Any])

    @classmethod
    def load(cls, path: Path) -> Cassette:
        data = json.loads(path.read_text())
        return cls(path, data["interactions"], data.get("meta", {}))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({"meta": self.meta, "interactions": self.interactions}, indent=2) + "\n"
        )


class ReplayTransport(httpx.BaseTransport):
    def __init__(self, cassette: Cassette) -> None:
        self.cassette = cassette
        self.position = 0
        self.requests: list[httpx.Request] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.position >= len(self.cassette.interactions):
            raise CassetteMismatch(f"no recorded response left for {request.method} {request.url.path}")
        it = self.cassette.interactions[self.position]
        want = it["request"]
        if (want["method"], want["path"]) != (request.method, request.url.path):
            raise CassetteMismatch(
                f"expected {want['method']} {want['path']}, got {request.method} {request.url.path}"
            )
        self.position += 1
        res = it["response"]
        body = res.get("body", {})
        if "json" in body:
            return httpx.Response(
                res["status"], json=body["json"], headers={"content-type": "application/json"}
            )
        return httpx.Response(res["status"], content=base64.b64decode(body.get("b64", "")))

    @property
    def finished(self) -> bool:
        return self.position == len(self.cassette.interactions)


class RecordingTransport(httpx.BaseTransport):
    """Only for scripts/record.py: real calls, written down with secrets removed."""

    def __init__(
        self, cassette: Cassette, scrub: list[str], inner: httpx.BaseTransport | None = None
    ) -> None:
        self.cassette = cassette
        self.scrub = [s for s in scrub if s]
        self.inner = inner or httpx.HTTPTransport()
        self.cassette.meta.setdefault("recorded_at", datetime.now(UTC).isoformat())

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self.inner.handle_request(request)
        content = response.read()
        req_ct = request.headers.get("content-type", "")
        self.cassette.interactions.append(
            {
                "request": {
                    "method": request.method,
                    "path": request.url.path,
                    "body": _body(request.content, req_ct, self.scrub) if request.content else None,
                },
                "response": {
                    "status": response.status_code,
                    "body": _body(content, response.headers.get("content-type", ""), self.scrub),
                },
            }
        )
        return httpx.Response(response.status_code, headers=response.headers, content=content)
