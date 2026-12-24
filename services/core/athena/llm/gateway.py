"""The LLM gateway: one typed call (ADR-0003, ADR-0006).

    result = call_structured(ConceptSet, step="plan.concepts", prompt=get_prompt("plan.concepts"),
                             system_values={...}, user=..., meter=step_meter(ctx))

The step names a tier through its prompt; routing picks the model. The reply must validate against
the Pydantic model. If it does not, the gateway makes exactly one repair call with the errors; if
that fails too, StructuredOutputError. Provider faults move to the next model in the route; a
validation failure never does. Every provider call is metered before its reply is used.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from athena.llm.providers import PROVIDERS, CompletionRequest, ImagePart, Message, ProviderFault
from athena.llm.routing import ModelRef, Routing, TaskType, Tier, get_routing
from athena.llm.untrusted import UNTRUSTED_NOTE
from athena.prompts.registry import Prompt, get_prompt

log = logging.getLogger(__name__)


class StructuredOutputError(Exception):
    """The model's reply did not validate, even after the one repair call."""


class AllModelsFailed(Exception):
    """Every model in the route had a provider fault."""


# meter(call_label, model, input_tokens, output_tokens, cost_usd_micros)
Meter = Callable[[str, ModelRef, int, int, int], None]


@dataclass(frozen=True)
class LLMResult[T: BaseModel]:
    value: T
    model: ModelRef
    prompt_ref: str
    input_tokens: int
    output_tokens: int
    cost_usd_micros: int
    calls: int
    duration_ms: int


def _validate[T: BaseModel](output_type: type[T], text: str) -> T:
    raw = text.strip().removeprefix("```json").removesuffix("```").strip()
    try:
        return output_type.model_validate_json(raw)
    except ValidationError as exc:
        fixed = _trim_overlong(raw, exc)
        if fixed is None:
            raise
        return output_type.model_validate(fixed)


def _shorten(text: str, limit: int) -> str:
    """Cut text to `limit` characters at a sentence end if one is near, else at a word, with "…"."""
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if end >= limit * 0.6:
        return cut[: end + 1]
    space = cut.rfind(" ")
    return (cut[:space] if space >= limit * 0.6 else cut).rstrip(" ,;:") + "…"


def _set_short(data: Any, loc: list[Any], limit: int) -> bool:
    """Shorten the string at `loc` inside parsed JSON; False if the path does not lead to text."""
    node: Any = data
    for key in loc[:-1]:
        if (
            isinstance(node, dict)
            and key in node
            or isinstance(node, list)
            and isinstance(key, int)
            and key < len(node)
        ):
            node = node[key]  # pyright: ignore[reportUnknownVariableType]
        else:
            return False
    last = loc[-1]
    if isinstance(node, dict) and isinstance(node.get(last), str):  # pyright: ignore[reportUnknownMemberType]
        node[last] = _shorten(str(node[last]), limit)  # pyright: ignore[reportUnknownArgumentType]
        return True
    if isinstance(node, list) and isinstance(last, int) and last < len(node) and isinstance(node[last], str):  # pyright: ignore[reportUnknownArgumentType]
        node[last] = _shorten(str(node[last]), limit)  # pyright: ignore[reportUnknownArgumentType]
        return True
    return False


def _trim_overlong(raw: str, exc: ValidationError) -> object | None:
    """Models do not keep to length limits (structured outputs ignore maxLength), and a whole answer
    should not be lost because one field ran long. When text that is too long is the only problem,
    trim those fields and validate again; any other error still fails (ADR-0003)."""
    errors = exc.errors(include_url=False)
    if not errors or any(e["type"] != "string_too_long" for e in errors):
        return None
    try:
        data: Any = json.loads(raw)
    except ValueError:
        return None
    for e in errors:
        limit = int((e.get("ctx") or {}).get("max_length", 0))
        loc: list[Any] = list(e["loc"])
        if not loc or limit <= 0 or not _set_short(data, loc, limit):
            return None
    log.info("trimmed %d over-long field(s) in a model's answer", len(errors))
    return data


def call_structured[T: BaseModel](
    output_type: type[T],
    *,
    step: str,
    prompt: Prompt,
    user: str,
    meter: Meter,
    system_values: dict[str, str] | None = None,
    max_output_tokens: int = 4000,
    routing: Routing | None = None,
    images: list[tuple[bytes, str]] | None = None,
    task: TaskType | None = None,
    videos: list[tuple[bytes, str]] | None = None,
) -> LLMResult[T]:
    """`task` routes the call to another task type than the prompt's tier (the assistant's switch).
    `videos` are sent only to models with the ``video`` capability; the others in the route are
    skipped, and no model that reads video means no call (ADR-0061)."""
    tier: Tier = prompt.tier  # type: ignore[assignment]  # validated by the registry
    route = (routing or get_routing()).route(step, task or tier)
    system = prompt.render(**(system_values or {})) + "\n\n" + UNTRUSTED_NOTE
    schema = output_type.model_json_schema()
    started = time.monotonic()
    faults: list[str] = []
    models = list(route.models)
    if videos:
        models = [m for m in models if "video" in m.capabilities]
        if not models:
            raise AllModelsFailed(
                f"{prompt.ref}: no model chosen for this task reads video. Choose one in Settings, Models "
                "(Watching videos)."
            )
    if not models:
        raise AllModelsFailed(
            f"{prompt.ref}: no model is chosen for this kind of task. Add one in Settings, Models."
        )
    from athena import actions
    from athena.llm import breaker

    for i, model in enumerate(models):
        actions.check()
        more = i < len(models) - 1
        provider = PROVIDERS.get(model.provider)
        if provider is None:
            faults.append(f"{model.provider}: no adapter registered")
            continue
        if more and breaker.is_open(model.provider, model.model_id):
            # ADR-0006: repeated outages; go straight to the fallback during the cool-down.
            faults.append(f"{model.provider}/{model.model_id}: skipped while its circuit breaker is open")
            actions.finish(
                actions.step(f"Ask {model.provider} {model.model_id}"),
                "skipped",
                "Skipped: it has failed repeatedly in the last few minutes; asking the next model.",
            )
            continue
        asking = actions.step(f"Ask {model.provider} {model.model_id}", "Waiting for the model's answer")
        parts = tuple(
            ImagePart(mime, base64.b64encode(data).decode())
            for data, mime in [*(images or []), *(videos or [])]
        )
        messages = [Message("user", user, parts)]
        totals = [0, 0, 0]  # input tokens, output tokens, cost
        try:
            for attempt in range(2):  # the call, then at most one repair (ADR-0003)
                completion = provider.complete(
                    CompletionRequest(
                        model.model_id,
                        system,
                        messages,
                        schema,
                        max_output_tokens,
                        reasoning_effort=route.reasoning_for(model),
                    )
                )
                cost = model.cost_usd_micros(completion.input_tokens, completion.output_tokens)
                label = (
                    f"llm:{prompt.ref}:{model.provider}/{model.model_id}:{'repair' if attempt else 'call'}"
                )
                meter(label, model, completion.input_tokens, completion.output_tokens, cost)
                totals = [
                    totals[0] + completion.input_tokens,
                    totals[1] + completion.output_tokens,
                    totals[2] + cost,
                ]
                try:
                    value = _validate(output_type, completion.text)
                except ValidationError as exc:
                    actions.finish(asking, "failed", "The answer did not fit the expected form")
                    if attempt == 1:
                        raise StructuredOutputError(
                            f"{prompt.ref}: still invalid after repair: {exc}"
                        ) from exc
                    repair = get_prompt("meta.repair_output").render(
                        errors=json.dumps(exc.errors(include_url=False, include_input=False), default=str),
                        previous=completion.text,
                    )
                    messages = [*messages, Message("assistant", completion.text), Message("user", repair)]
                    actions.check()
                    asking = actions.step("Fix the answer's format", f"Asking {model.model_id} to correct it")
                    continue
                breaker.record(model.provider, model.model_id, ok=True)
                log.info(
                    "llm %s %s/%s answered in %.1f s (%d in, %d out tokens, %d calls)",
                    prompt.ref,
                    model.provider,
                    model.model_id,
                    time.monotonic() - started,
                    totals[0],
                    totals[1],
                    attempt + 1,
                )
                actions.finish(
                    asking,
                    "succeeded",
                    f"Answered in {round(time.monotonic() - started)} s · US${totals[2] / 1e6:.3f}",
                )
                return LLMResult(
                    value=value,
                    model=model,
                    prompt_ref=prompt.ref,
                    input_tokens=totals[0],
                    output_tokens=totals[1],
                    cost_usd_micros=totals[2],
                    calls=attempt + 1,
                    duration_ms=round((time.monotonic() - started) * 1000),
                )
        except ProviderFault as exc:
            faults.append(f"{model.provider}/{model.model_id}: {exc}")
            log.warning(
                "llm %s %s/%s failed after %.1f s: %s%s",
                prompt.ref,
                model.provider,
                model.model_id,
                time.monotonic() - started,
                str(exc)[:200],
                "; trying the next model" if more else "",
            )
            actions.finish(
                asking,
                "failed",
                (f"No answer ({str(exc)[:120]})" if exc.outage else f"Not set up: {str(exc)[:120]}")
                + ("; asking the next model" if more else ""),
            )
            if exc.outage:
                breaker.record(model.provider, model.model_id, ok=False, error=str(exc))
            continue
    raise AllModelsFailed(f"{prompt.ref}: " + "; ".join(faults))


def step_meter(ctx: Any, *, funding_source: str = "agency") -> Meter:
    """Meter LLM calls through a step's context, so retries of the step reuse the same keys.

    LLM calls are always on the agency's account (ADR-0028: only generation can be client-funded).
    """

    counts: dict[str, int] = {}

    def meter(label: str, model: ModelRef, tin: int, tout: int, cost: int) -> None:
        n = counts[label] = counts.get(label, 0) + 1
        ctx.meter(
            call_key=ctx.call_key(f"{label}#{n}"),
            provider=model.provider,
            endpoint=f"llm/{model.model_id}",
            units=tin + tout,
            unit_type="tokens",
            cost_usd_micros=cost,
            funding_source=funding_source,
        )

    return meter


def request_meter(
    *, tenant_id: Any, workspace_id: Any, key_prefix: str, funding_source: str = "agency"
) -> Meter:
    """Meter LLM calls made while serving a request, outside the run engine (ADR-0020).

    Each call is captured in its own transaction straight away, so a failure later in the request
    cannot lose it. `key_prefix` must be unique per request.
    """
    from athena.db.engine import get_sessionmaker
    from athena.metering.ledger import Usage, capture

    counts: dict[str, int] = {}

    def meter(label: str, model: ModelRef, tin: int, tout: int, cost: int) -> None:
        n = counts[label] = counts.get(label, 0) + 1
        with get_sessionmaker().begin() as session:
            capture(
                session,
                Usage(
                    idempotency_key=hashlib.sha256(f"{key_prefix}|{label}#{n}".encode()).hexdigest(),
                    tenant_id=tenant_id,
                    workspace_id=workspace_id,
                    provider=model.provider,
                    endpoint=f"llm/{model.model_id}",
                    units=tin + tout,
                    unit_type="tokens",
                    cost_usd_micros=cost,
                    funding_source=funding_source,  # type: ignore[arg-type]
                ),
            )

    return meter
