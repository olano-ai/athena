"""Provider adapters against mocked HTTP: request shape, parsing, usage, retries and faults."""

import json
from collections.abc import Callable
from dataclasses import replace

import httpx
import pytest

from athena.llm.adapters import AnthropicProvider, GeminiProvider, OpenAIProvider, ProviderError, _Http
from athena.llm.providers import CompletionRequest, Message, ProviderFault

REQ = CompletionRequest(
    model_id="model-x",
    system="Be brief.",
    messages=[Message("user", "Tagline?")],
    json_schema={"type": "object", "properties": {"text": {"type": "string"}}},
    max_output_tokens=200,
)
ANSWER = {"text": "Bread worth waking up for"}


@pytest.fixture(autouse=True)
def keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATHENA_ANTHROPIC_API_KEY", "anthropic-test-key")
    monkeypatch.setenv("ATHENA_OPENAI_API_KEY", "openai-test-key")
    monkeypatch.setenv("ATHENA_GOOGLE_AI_API_KEY", "google-test-key")


def _http(name: str, handler: Callable[[httpx.Request], httpx.Response]) -> _Http:
    return _Http(name, transport=httpx.MockTransport(handler), sleep=lambda _s: None)


def test_anthropic_offers_the_schema_tool_without_forcing_it_and_reads_usage() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "content": [{"type": "tool_use", "name": "respond", "input": ANSWER}],
                "usage": {"input_tokens": 12, "output_tokens": 7},
            },
        )

    c = AnthropicProvider(http=_http("Anthropic", handler)).complete(REQ)
    assert json.loads(c.text) == ANSWER and (c.input_tokens, c.output_tokens) == (12, 7)
    body = json.loads(seen[0].content)
    assert seen[0].headers["x-api-key"] == "anthropic-test-key"
    # Opus 5.5 and Sonnet 5.5 return 400 on a forced tool_choice.
    assert body["tool_choice"] == {"type": "auto"}
    assert body["tools"][0]["input_schema"] == REQ.json_schema and body["system"].startswith("Be brief.")
    assert "respond tool" in body["system"]
    assert body["max_tokens"] > REQ.max_output_tokens and "output_config" not in body


def test_openai_responses_asks_for_json_schema_and_reads_output_text() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "output": [
                    {"type": "reasoning"},
                    {"type": "message", "content": [{"type": "output_text", "text": json.dumps(ANSWER)}]},
                ],
                "usage": {"input_tokens": 20, "output_tokens": 9},
            },
        )

    c = OpenAIProvider(http=_http("OpenAI", handler)).complete(REQ)
    assert json.loads(c.text) == ANSWER and c.input_tokens == 20
    body = json.loads(seen[0].content)
    assert seen[0].headers["authorization"] == "Bearer openai-test-key"
    assert body["text"]["format"]["schema"] == REQ.json_schema and body["store"] is False
    assert body["input"][0]["content"][0] == {"type": "input_text", "text": "Tagline?"}


def test_gemini_asks_for_json_and_reads_candidates() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": json.dumps(ANSWER)}]}}],
                "usageMetadata": {"promptTokenCount": 30, "candidatesTokenCount": 11},
            },
        )

    c = GeminiProvider(http=_http("Google Gemini", handler)).complete(REQ)
    assert json.loads(c.text) == ANSWER and (c.input_tokens, c.output_tokens) == (30, 11)
    assert seen[0].url.path.endswith("/models/model-x:generateContent")
    assert seen[0].headers["x-goog-api-key"] == "google-test-key"
    assert json.loads(seen[0].content)["generationConfig"]["responseJsonSchema"] == REQ.json_schema


def test_rate_limits_are_retried_then_succeed() -> None:
    calls = iter(
        [
            httpx.Response(429),
            httpx.Response(503),
            httpx.Response(200, json={"content": [{"type": "tool_use", "input": ANSWER}], "usage": {}}),
        ]
    )
    c = AnthropicProvider(http=_http("Anthropic", lambda r: next(calls))).complete(REQ)
    assert json.loads(c.text) == ANSWER


@pytest.mark.parametrize("status", [429, 500, 502])
def test_persistent_server_errors_become_a_fault(status: int) -> None:
    with pytest.raises(ProviderFault, match="after 3 attempts"):
        OpenAIProvider(http=_http("OpenAI", lambda r: httpx.Response(status))).complete(REQ)


def test_a_rejected_key_is_a_fault_and_a_bad_request_is_an_error() -> None:
    with pytest.raises(ProviderFault, match="rejected the credential"):
        OpenAIProvider(http=_http("OpenAI", lambda r: httpx.Response(401))).complete(REQ)
    with pytest.raises(ProviderError, match="refused the request"):
        OpenAIProvider(http=_http("OpenAI", lambda r: httpx.Response(400, text="bad schema"))).complete(REQ)


def test_timeouts_are_retried_then_a_fault() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ProviderFault, match="timed out"):
        GeminiProvider(http=_http("Google Gemini", handler)).complete(REQ)


def test_a_missing_key_is_a_fault(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ATHENA_OPENAI_API_KEY")
    with pytest.raises(ProviderFault, match="no openai key"):
        OpenAIProvider(http=_http("OpenAI", lambda r: httpx.Response(200))).complete(REQ)


def _body_for(provider: type, response: dict, effort: str | None) -> dict:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=response)

    provider(http=_http("x", handler)).complete(replace(REQ, reasoning_effort=effort))
    return json.loads(seen[0].content)


def test_each_provider_sends_the_reasoning_level_its_own_way() -> None:
    anthropic = {"content": [{"type": "tool_use", "input": ANSWER}], "usage": {}}
    openai = {"output": [{"type": "message", "content": [{"type": "output_text", "text": "{}"}]}]}
    gemini = {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}
    assert _body_for(AnthropicProvider, anthropic, "low")["output_config"] == {"effort": "low"}
    assert _body_for(OpenAIProvider, openai, "high")["reasoning"] == {"effort": "high"}
    config = _body_for(GeminiProvider, gemini, "medium")["generationConfig"]
    assert config["thinkingConfig"] == {"thinkingLevel": "medium"}
    # No level: the model's own default, and nothing extra in the request.
    assert "reasoning" not in _body_for(OpenAIProvider, openai, None)
    assert "thinkingConfig" not in _body_for(GeminiProvider, gemini, None)["generationConfig"]


def test_gemini_meters_thinking_tokens_as_output() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "{}"}]}}],
                "usageMetadata": {
                    "promptTokenCount": 30,
                    "candidatesTokenCount": 11,
                    "thoughtsTokenCount": 400,
                },
            },
        )

    c = GeminiProvider(http=_http("Google Gemini", handler)).complete(REQ)
    assert c.output_tokens == 411
