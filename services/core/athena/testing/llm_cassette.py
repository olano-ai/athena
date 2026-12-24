"""Record/replay of model calls (ADR-0025): pay for a real answer once, replay it free.

A test that reaches the LLM gateway runs against a recorded answer, keyed by a hash of the whole
request (model, instructions, messages, schema, limits), so a changed prompt or schema is a miss
rather than a stale hit. A request the cassette does not hold fails loudly with ``LLMCassetteMiss``;
it never falls through to a provider, so tests cannot reach a paid API.

``ReplayProvider`` serves recorded answers. ``RecordingProvider`` wraps a real provider and writes
a cassette; it is used only by the deliberate ``scripts/record.py llm`` command and refuses to run
in CI or without ``ATHENA_RECORD=1``. Recorded text is scrubbed of the secrets it is given, and
images are stored as their hash only.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from athena.llm.providers import PROVIDERS, Completion, CompletionRequest, Provider


class LLMCassetteMiss(AssertionError):
    """The code under test asked a model something the cassette has no recorded answer for."""


class RecordingRefused(RuntimeError):
    """Recording makes paid calls: only a person may do it, never CI and never by accident."""


def request_key(request: CompletionRequest) -> str:
    """A stable hash of everything that shapes the answer. Images count by their own hash."""
    canonical = {
        "model_id": request.model_id,
        "system": request.system,
        "messages": [
            {
                "role": m.role,
                "content": m.content,
                "images": [hashlib.sha256(im.data_b64.encode()).hexdigest() for im in m.images],
            }
            for m in request.messages
        ],
        "json_schema": request.json_schema,
        "max_output_tokens": request.max_output_tokens,
        "reasoning_effort": request.reasoning_effort,
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass
class LLMCassette:
    path: Path
    entries: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    meta: dict[str, Any] = field(default_factory=dict[str, Any])

    @classmethod
    def load(cls, path: Path) -> LLMCassette:
        data = json.loads(path.read_text())
        return cls(path, data["entries"], data.get("meta", {}))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"meta": self.meta, "entries": self.entries}, indent=2) + "\n")

    def add(self, request: CompletionRequest, completion: Completion, scrub: list[str]) -> None:
        text = completion.text
        for s in scrub:
            text = text.replace(s, "[SCRUBBED]")
        self.entries.append(
            {
                # Named so a secret scanner does not read the request's hash as an API key.
                "request_sha256": request_key(request),
                "model_id": request.model_id,
                "completion": {
                    "text": text,
                    "input_tokens": completion.input_tokens,
                    "output_tokens": completion.output_tokens,
                },
            }
        )


@dataclass
class ReplayProvider:
    """Serves a cassette's answers. The same request twice gets the recorded answers in order, then
    the last one again (a retry of an idempotent call is the same call)."""

    cassette: LLMCassette
    requests: list[CompletionRequest] = field(default_factory=list[CompletionRequest])
    _used: dict[str, int] = field(default_factory=dict[str, int])

    def complete(self, request: CompletionRequest) -> Completion:
        self.requests.append(request)
        key = request_key(request)
        matches = [e for e in self.cassette.entries if e.get("request_sha256", e.get("key")) == key]
        if not matches:
            raise LLMCassetteMiss(
                f"no recorded answer for this request to {request.model_id} (key {key[:12]}): "
                "the prompt, schema or limits changed. Refresh the cassette with "
                "`uv run python scripts/record.py llm`, a deliberate and paid command."
            )
        n = self._used.get(key, 0)
        self._used[key] = n + 1
        c = matches[min(n, len(matches) - 1)]["completion"]
        return Completion(c["text"], int(c["input_tokens"]), int(c["output_tokens"]))


@dataclass
class RecordingProvider:
    """Only for scripts/record.py: a real provider, with every answer written down."""

    inner: Provider
    cassette: LLMCassette
    scrub: list[str] = field(default_factory=list[str])

    def __post_init__(self) -> None:
        if os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"):
            raise RecordingRefused("recording makes paid calls and never runs in CI (ADR-0025, ADR-0076)")
        if os.environ.get("ATHENA_RECORD") != "1":
            raise RecordingRefused("set ATHENA_RECORD=1 to record: it makes real, paid model calls")
        self.scrub = [s for s in self.scrub if s]
        self.cassette.meta.setdefault("recorded_at", datetime.now(UTC).isoformat())

    def complete(self, request: CompletionRequest) -> Completion:
        completion = self.inner.complete(request)
        self.cassette.add(request, completion, self.scrub)
        return completion


@contextmanager
def replaying(cassette: LLMCassette, providers: list[str]) -> Iterator[ReplayProvider]:
    """Route the named gateway providers to the cassette for the length of the block, then restore."""
    replay = ReplayProvider(cassette)
    saved = {name: PROVIDERS.get(name) for name in providers}
    try:
        for name in providers:
            PROVIDERS[name] = replay
        yield replay
    finally:
        for name, old in saved.items():
            if old is None:
                PROVIDERS.pop(name, None)
            else:
                PROVIDERS[name] = old
