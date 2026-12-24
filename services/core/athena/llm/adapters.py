"""Provider adapters for the gateway (ADR-0006, ADR-0053): Anthropic, OpenAI, Google Gemini and the
ChatGPT plan through Codex. Plain HTTP with httpx, so every provider shares one retry policy and one
test harness. Credentials are resolved at call time (DigitalOcean first, then the console) and
never logged.

Retries: timeouts, 429 and 5xx are retried with jittered backoff; when the budget is spent the
adapter raises ProviderFault, which moves the gateway to the fallback the staff chose. A missing or
rejected credential is also a ProviderFault. Any other 4xx is a bug in our request: ProviderError.
"""

from __future__ import annotations

import json
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from athena.db.engine import get_sessionmaker
from athena.llm.providers import (
    REASONING_HEADROOM,
    Completion,
    CompletionRequest,
    Message,
    ProviderFault,
    register_provider,
)
from athena.secrets import codex
from athena.secrets import providers as creds


class ProviderError(Exception):
    """The provider refused the request itself (not a fault to fall back from)."""


def _reason(r: httpx.Response) -> str:
    """The provider's own words for a refusal, not its raw JSON (ADR-0070: errors in plain words)."""
    try:
        body = r.json()
    except ValueError:
        return r.text[:300]
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        message = str(err.get("message") or "").strip()
        param = str(err.get("param") or "").strip()
        if message:
            return (message + (f" (setting: {param})" if param and param not in message else ""))[:300]
    if isinstance(err, str) and err.strip():
        return err.strip()[:300]
    return r.text[:300]


def _key(provider: str) -> str:
    with get_sessionmaker()() as session:
        resolved = creds.resolve(session, provider)
    if resolved is None:
        raise ProviderFault(f"no {provider} key is set (Settings, or DigitalOcean)", outage=False)
    return resolved.value.get_secret_value()


@dataclass
class _Http:
    name: str
    transport: httpx.BaseTransport | None = None
    attempts: int = 3
    timeout_s: float = 120.0
    sleep: Callable[[float], None] = field(default=time.sleep)

    def post(
        self,
        url: str,
        *,
        headers: dict[str, str],
        body: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        files: list[tuple[str, tuple[str, bytes, str]]] | None = None,
    ) -> httpx.Response:
        """JSON by default; a multipart form when ``data`` or ``files`` is given."""
        from athena import actions

        # A person is waiting (ADR-0067): shorter waits, fewer tries, so a slow provider hands over
        # to the next model in about a minute and a half instead of six.
        act = actions.current()
        waiting = act is not None and act.interactive
        # A background step tries twice at full length, then hands over to the next model.
        tries = min(self.attempts, 2) if act is not None else self.attempts
        timeout = min(self.timeout_s, 45.0) if waiting else self.timeout_s
        last = ""
        for attempt in range(tries):
            actions.check()
            try:
                with httpx.Client(transport=self.transport, timeout=timeout) as client:
                    if files is not None or data is not None:
                        r = client.post(url, headers=headers, data=data, files=files)
                    else:
                        r = client.post(url, headers=headers, json=body)
            except httpx.TimeoutException:
                last = "timed out"
            except httpx.HTTPError as exc:
                last = f"connection failed ({type(exc).__name__})"
            else:
                if r.status_code in (401, 403):
                    raise ProviderFault(f"{self.name} rejected the credential ({r.status_code})")
                if r.status_code == 429 or r.status_code >= 500:
                    # The provider's own words (overloaded, quota, model not available), so staff and
                    # logs say why, not only a code (ADR-0070).
                    why = _reason(r).strip()
                    last = f"{r.status_code} ({why[:160]})" if why else f"{r.status_code}"
                elif r.status_code >= 400:
                    raise ProviderError(f"{self.name} refused the request ({r.status_code}): {_reason(r)}")
                else:
                    return r
            if attempt + 1 < tries:
                actions.note(f"No answer from {self.name} ({last}); trying again, {attempt + 2} of {tries}")
                self.sleep((0.5 * 2**attempt) * (0.5 + random.random()))
        raise ProviderFault(f"{self.name}: {last} after {tries} attempts")


def _json_text(text: str) -> str:
    return text.strip()


@dataclass
class AnthropicProvider:
    """Messages API; structured output through a `respond` tool whose input schema is ours.

    The current Opus and Sonnet models refuse a forced tool_choice (400), so the tool is offered with
    `auto` and the system prompt asks for it. Strict JSON outputs cannot express our open `args`
    objects. A reply without the tool falls back to its text, which the gateway validates and repairs.
    """

    http: _Http = field(default_factory=lambda: _Http("Anthropic"))
    url: str = "https://api.anthropic.com/v1/messages"

    def complete(self, request: CompletionRequest) -> Completion:
        body: dict[str, Any] = {
            "model": request.model_id,
            # Thinking is on by default on the current models and counts against max_tokens.
            "max_tokens": request.max_output_tokens + REASONING_HEADROOM,
            "system": request.system + "\n\nGive your whole answer by calling the respond tool once.",
            "messages": [_anthropic_message(m) for m in request.messages],
            "tools": [
                {"name": "respond", "description": "Return the answer.", "input_schema": request.json_schema}
            ],
            "tool_choice": {"type": "auto"},
        }
        if request.reasoning_effort:
            body["output_config"] = {"effort": request.reasoning_effort}
        headers = {"x-api-key": _key("anthropic"), "anthropic-version": "2023-06-01"}
        data = self.http.post(self.url, headers=headers, body=body).json()
        tool = next((b for b in data.get("content", []) if b.get("type") == "tool_use"), None)
        text = (
            json.dumps(tool["input"])
            if tool
            else "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        )
        usage = data.get("usage", {})
        return Completion(text, int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0)))


def _anthropic_message(m: Message) -> dict[str, Any]:
    if not m.images:
        return {"role": m.role, "content": m.content}
    blocks: list[dict[str, Any]] = [
        {"type": "image", "source": {"type": "base64", "media_type": im.mime, "data": im.data_b64}}
        for im in m.images
    ]
    return {"role": m.role, "content": [*blocks, {"type": "text", "text": m.content}]}


def _responses_message(m: Message) -> dict[str, Any]:
    kind = "input_text" if m.role == "user" else "output_text"
    content: list[dict[str, Any]] = [
        {"type": "input_image", "image_url": f"data:{im.mime};base64,{im.data_b64}", "detail": "high"}
        for im in m.images
    ]
    content.append({"type": kind, "text": m.content})
    return {"type": "message", "role": m.role, "content": content}


def _responses_body(request: CompletionRequest) -> dict[str, Any]:
    reasoning = {"reasoning": {"effort": request.reasoning_effort}} if request.reasoning_effort else {}
    return reasoning | {
        "model": request.model_id,
        "instructions": request.system,
        "input": [_responses_message(m) for m in request.messages],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "output",
                "schema": request.json_schema,
                "strict": False,
            }
        },
    }


def _responses_text(data: dict[str, Any]) -> str:
    return "".join(
        part.get("text", "")
        for item in data.get("output", [])
        if item.get("type") == "message"
        for part in item.get("content", [])
        if part.get("type") == "output_text"
    )


@dataclass
class OpenAIProvider:
    """OpenAI Responses API, billed to the OpenAI Platform account."""

    http: _Http = field(default_factory=lambda: _Http("OpenAI"))
    url: str = "https://api.openai.com/v1/responses"

    def complete(self, request: CompletionRequest) -> Completion:
        # Reasoning tokens count against max_output_tokens.
        body = _responses_body(request) | {
            "max_output_tokens": request.max_output_tokens + REASONING_HEADROOM,
            "store": False,
        }
        data = self.http.post(
            self.url, headers={"Authorization": f"Bearer {_key('openai')}"}, body=body
        ).json()
        usage = data.get("usage", {})
        return Completion(
            _responses_text(data), int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))
        )


@dataclass
class GeminiProvider:
    """Gemini generateContent with a JSON schema response."""

    http: _Http = field(default_factory=lambda: _Http("Google Gemini"))
    base: str = "https://generativelanguage.googleapis.com/v1beta/models"
    credential: str = "google_ai"  # google_ai_free: the free quota, on its own key (ADR-0059)

    def complete(self, request: CompletionRequest) -> Completion:
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": request.system}]},
            "contents": [
                {
                    "role": "user" if m.role == "user" else "model",
                    "parts": [
                        *({"inlineData": {"mimeType": im.mime, "data": im.data_b64}} for im in m.images),
                        {"text": m.content},
                    ],
                }
                for m in request.messages
            ],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": request.json_schema,
                # Thinking tokens count against maxOutputTokens.
                "maxOutputTokens": request.max_output_tokens + REASONING_HEADROOM,
            },
        }
        if request.reasoning_effort:
            body["generationConfig"]["thinkingConfig"] = {"thinkingLevel": request.reasoning_effort}
        url = f"{self.base}/{request.model_id}:generateContent"
        data = self.http.post(url, headers={"x-goog-api-key": _key(self.credential)}, body=body).json()
        parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
        usage = data.get("usageMetadata", {})
        return Completion(
            "".join(p.get("text", "") for p in parts),
            int(usage.get("promptTokenCount", 0)),
            # Thinking is billed as output but reported apart from the answer's tokens.
            int(usage.get("candidatesTokenCount", 0)) + int(usage.get("thoughtsTokenCount", 0)),
        )


@dataclass
class CodexProvider:
    """The agency's ChatGPT plan through Codex's Responses endpoint (ADR-0053). Streams SSE."""

    http: _Http = field(default_factory=lambda: _Http("ChatGPT plan"))
    auth_transport: httpx.BaseTransport | None = None

    def complete(self, request: CompletionRequest) -> Completion:
        try:
            with get_sessionmaker().begin() as session:
                token, account = codex.access(session, self.auth_transport)
        except codex.CodexAuthError as exc:
            if exc.revoked:  # the failed transaction rolled back; record it on its own
                with get_sessionmaker().begin() as session:
                    codex.mark_revoked(session)
            raise ProviderFault(str(exc)) from exc
        cfg = codex.codex_config()
        headers = {
            "Authorization": f"Bearer {token}",
            "originator": cfg.originator,
            "Accept": "text/event-stream",
            **({"ChatGPT-Account-Id": account} if account else {}),
        }
        body = _responses_body(request) | {"stream": True, "store": False}
        r = self.http.post(cfg.responses_url, headers=headers, body=body)
        text, usage = "", {}
        for line in r.text.splitlines():
            if not line.startswith("data:"):
                continue
            try:
                event = json.loads(line[5:].strip())
            except ValueError:
                continue
            if event.get("type") == "response.output_text.delta":
                text += event.get("delta", "")
            elif event.get("type") in ("response.completed", "response.done"):
                resp = event.get("response", {})
                usage = resp.get("usage", {})
                text = text or _responses_text(resp)
            elif event.get("type") in ("response.failed", "error"):
                raise ProviderFault(f"ChatGPT plan: {json.dumps(event)[:300]}")
        return Completion(text, int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0)))


def register_defaults() -> None:
    register_provider("anthropic", AnthropicProvider())
    register_provider("openai", OpenAIProvider())
    register_provider("google_ai", GeminiProvider())
    register_provider("google_ai_free", GeminiProvider(credential="google_ai_free"))
    register_provider("openai_codex", CodexProvider())
