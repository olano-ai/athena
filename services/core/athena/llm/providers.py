"""Provider adapters. Nothing outside athena.llm imports a provider SDK (ADR-0006).

Real adapters (Anthropic, Google, OpenAI) arrive with their API keys in Phase 1. Each wraps the
official SDK, asks for schema-constrained output, retries 429/5xx with jittered backoff and raises
ProviderFault when its retry budget is spent, which moves the gateway to the next model.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class ImagePart:
    """An image sent with a message, for V-tier (vision) models. Base64 of the bytes."""

    mime: str
    data_b64: str


@dataclass(frozen=True)
class Message:
    role: str  # "user" or "assistant"
    content: str
    images: tuple[ImagePart, ...] = ()


@dataclass(frozen=True)
class CompletionRequest:
    model_id: str
    system: str
    messages: list[Message]
    json_schema: dict[str, Any]
    max_output_tokens: int
    reasoning_effort: str | None = None  # "low" | "medium" | "high"; None leaves the model's default


# Thinking and reasoning tokens count against the provider's output limit, so adapters add this much
# room above the answer's own limit. Only tokens actually used are billed.
REASONING_HEADROOM = 12_000


@dataclass(frozen=True)
class Completion:
    text: str
    input_tokens: int
    output_tokens: int


class ProviderFault(Exception):
    """Timeout, 5xx, 429 after retries, or a declared outage. Triggers fallback; nothing else does.

    `outage=False` marks a fault of our own set-up (no key set): it falls back, but it does not count
    towards opening the provider's circuit breaker (ADR-0006).
    """

    def __init__(self, message: str = "", *, outage: bool = True) -> None:
        super().__init__(message)
        self.outage = outage


class Provider(Protocol):
    def complete(self, request: CompletionRequest) -> Completion: ...


PROVIDERS: dict[str, Provider] = {}


def register_provider(name: str, provider: Provider) -> None:
    PROVIDERS[name] = provider


@dataclass
class FakeProvider:
    """Scripted replies for tests. Each reply is a string, or an exception to raise."""

    replies: list[str | Exception]
    requests: list[CompletionRequest] = field(default_factory=list[CompletionRequest])
    tokens: Callable[[CompletionRequest, str], tuple[int, int]] = lambda req, text: (
        sum(len(m.content) for m in req.messages) // 4 + len(req.system) // 4,
        len(text) // 4,
    )

    def complete(self, request: CompletionRequest) -> Completion:
        self.requests.append(request)
        if not self.replies:
            raise AssertionError("FakeProvider ran out of scripted replies")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        tin, tout = self.tokens(request, reply)
        return Completion(text=reply, input_tokens=tin, output_tokens=tout)
