"""LLM record/replay (ADR-0025): model calls replay from a cassette and cannot reach a paid API."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from pydantic import BaseModel

from athena.llm import call_structured
from athena.llm.adapters import OpenAIProvider
from athena.llm.gateway import AllModelsFailed
from athena.llm.providers import PROVIDERS, CompletionRequest, FakeProvider, Message, ProviderFault
from athena.llm.routing import ModelRef, Route, Routing
from athena.prompts.registry import parse
from athena.testing.llm_cassette import (
    LLMCassette,
    LLMCassetteMiss,
    RecordingProvider,
    RecordingRefused,
    ReplayProvider,
    replaying,
    request_key,
)


class Answer(BaseModel):
    text: str


PROMPT = parse(
    '---\nname: copy.tagline\nversion: "1.0"\nstatus: active\ntier: T2\n---\n'
    "Write a tagline for {{ business }}.\n",
    expected_name="copy.tagline",
)
MODEL = ModelRef(
    provider="cassette_a", model_id="a-1", usd_per_mtok_in=3, usd_per_mtok_out=15, checked=date(2026, 11, 8)
)
ROUTING = Routing(tiers={"T2": Route(primary=MODEL)})


def _request(system: str = "be brief", user: str = "hi") -> CompletionRequest:
    return CompletionRequest("a-1", system, [Message("user", user)], {"type": "object"}, 100)


def _ask(business: str) -> object:
    return call_structured(
        Answer,
        step="copy.tagline",
        prompt=PROMPT,
        system_values={"business": business},
        user="Write it.",
        meter=lambda *_a: None,
        routing=ROUTING,
    )


def test_the_key_follows_what_shapes_the_answer() -> None:
    assert request_key(_request()) == request_key(_request())
    assert request_key(_request()) != request_key(_request(user="hello"))
    assert request_key(_request()) != request_key(_request(system="be long"))
    other = CompletionRequest("a-2", "be brief", [Message("user", "hi")], {"type": "object"}, 100)
    assert request_key(_request()) != request_key(other)


def test_a_recording_replays_through_the_gateway_without_the_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("ATHENA_RECORD", "1")
    cassette = LLMCassette(tmp_path / "c.json")
    inner = FakeProvider(['{"text": "Bread worth waking up for sk-secret-123"}'])
    recorder = RecordingProvider(inner, cassette, scrub=["sk-secret-123"])
    PROVIDERS["cassette_a"] = recorder
    try:
        first = _ask("Kampong Crumb")
    finally:
        PROVIDERS.pop("cassette_a", None)
    cassette.save()
    assert "sk-secret-123" not in (tmp_path / "c.json").read_text()

    # Replay: a different object with no way to reach a provider, and the same answer comes back.
    loaded = LLMCassette.load(tmp_path / "c.json")
    with replaying(loaded, ["cassette_a"]) as replay:
        again = _ask("Kampong Crumb")
    assert again.value == first.value.model_copy(update={"text": "Bread worth waking up for [SCRUBBED]"})  # type: ignore[attr-defined]
    assert len(replay.requests) == 1 and "cassette_a" not in PROVIDERS  # restored afterwards


def test_a_request_with_no_recording_fails_loudly_and_never_reaches_a_provider(tmp_path: Path) -> None:
    cassette = LLMCassette(tmp_path / "empty.json")
    with replaying(cassette, ["cassette_a"]):
        with pytest.raises(LLMCassetteMiss, match="no recorded answer"):
            ReplayProvider(cassette).complete(_request())
        # Through the gateway the miss is not a provider fault: it is not swallowed by a fallback.
        with pytest.raises(LLMCassetteMiss):
            _ask("Kampong Crumb")


def test_the_same_request_is_replayed_in_order_then_repeats_the_last(tmp_path: Path) -> None:
    cassette = LLMCassette(tmp_path / "c.json")
    from athena.llm.providers import Completion

    req = _request()
    cassette.add(req, Completion("one", 1, 1), [])
    cassette.add(req, Completion("two", 2, 2), [])
    replay = ReplayProvider(cassette)
    assert [replay.complete(req).text for _ in range(3)] == ["one", "two", "two"]


def test_recording_refuses_in_ci_and_without_an_explicit_opt_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cassette = LLMCassette(tmp_path / "c.json")
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ATHENA_RECORD", raising=False)
    with pytest.raises(RecordingRefused, match="ATHENA_RECORD=1"):
        RecordingProvider(FakeProvider([]), cassette)
    monkeypatch.setenv("ATHENA_RECORD", "1")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    with pytest.raises(RecordingRefused, match="never runs in CI"):
        RecordingProvider(FakeProvider([]), cassette)


def test_a_real_adapter_cannot_reach_its_provider_from_a_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """Even with a key set, the network guard in conftest stops the call before it leaves the machine."""
    monkeypatch.setenv("ATHENA_OPENAI_API_KEY", "sk-dummy-not-real")
    with pytest.raises(RuntimeError, match="tests must not call real services"):
        OpenAIProvider().complete(_request())


def test_a_missing_key_is_a_fault_not_a_call() -> None:
    with pytest.raises(ProviderFault, match="no openai key"):
        OpenAIProvider().complete(_request())


def test_all_models_failed_still_reports_when_the_route_has_no_adapter() -> None:
    PROVIDERS.pop("cassette_a", None)
    with pytest.raises(AllModelsFailed):
        _ask("Kampong Crumb")


def test_the_committed_real_model_cassette_replays_through_the_gateway() -> None:
    """ADR-0025: an answer recorded once from a real model (scripts/record.py llm openai, 2026-11-13)
    replays free and offline; its request is rebuilt exactly as the recorder sent it, so a change to
    that request misses the cassette instead of reaching a provider."""
    import json as _json

    from athena.evals.live_smoke import SCHEMA

    cassette = LLMCassette.load(Path(__file__).parent / "cassettes" / "llm_openai_hello.json")
    [entry] = cassette.entries
    assert "sk-" not in Path(cassette.path).read_text()  # no key in the committed file
    request = CompletionRequest(
        entry["model_id"],
        "Reply with a JSON object holding one short word.",
        [Message("user", "Say hello in one word.")],
        SCHEMA,
        max_output_tokens=40,
    )
    assert request_key(request) == entry["request_sha256"]
    with replaying(cassette, ["openai"]):
        answer = PROVIDERS["openai"].complete(request)
    word = _json.loads(answer.text)["word"]
    assert word.strip() and answer.input_tokens > 0  # a real model's answer, replayed
    with replaying(cassette, ["openai"]), pytest.raises(LLMCassetteMiss):
        PROVIDERS["openai"].complete(
            CompletionRequest(entry["model_id"], "changed", request.messages, SCHEMA, max_output_tokens=40)
        )
