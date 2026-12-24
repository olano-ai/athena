"""Live smoke test (ADR-0025, ADR-0076): one tiny real call per provider, to see that the integrations
still match reality. Paid, so it never runs in CI: a person starts it, locally or from the manual
``live-smoke`` workflow, and it refuses to start without ``--spend``.

    python -m athena.evals.live_smoke --spend [--images] [--max-usd 0.25]

What it does, each step metered like any other call (ADR-0020):

1. a one-line structured answer from the cheapest text model of every provider that has a key;
2. with ``--images``, one draft picture from the cheapest image model under the draft ceiling.

A provider without a key is reported as "not set up", not as a failure. The run stops before a call
whose estimate would take it past ``--max-usd``. The exit code is 1 if any provider that has a key
fails, so a daily run (started by a person or by a schedule the owner adds later) shows up red.
"""

from __future__ import annotations

import argparse
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.llm.gateway import request_meter
from athena.llm.providers import PROVIDERS, CompletionRequest, Message
from athena.llm.routing import ModelRef, models_file
from athena.secrets import providers as creds

DEFAULT_MAX_USD = 0.25
TEXT_PROVIDERS = ("anthropic", "openai", "google_ai")
SCHEMA = {
    "type": "object",
    "properties": {"word": {"type": "string"}},
    "required": ["word"],
    "additionalProperties": False,
}


@dataclass
class Check:
    name: str
    status: str  # ok | failed | not_set_up | skipped
    detail: str
    usd: float = 0.0


def _has_key(provider: str) -> bool:
    with get_sessionmaker()() as session:
        return creds.resolve(session, provider) is not None


def cheapest(provider: str, capability: str) -> ModelRef | None:
    models = [m for m in models_file().catalogue if m.provider == provider and capability in m.capabilities]
    return min(models, key=lambda m: m.usd_per_mtok_in + m.usd_per_mtok_out, default=None)


def text_check(provider: str, meter: Callable[..., None]) -> Check:
    name = f"text:{provider}"
    model = cheapest(provider, "structured")
    if model is None:
        return Check(name, "skipped", "no text model in the catalogue")
    if not _has_key(provider):
        return Check(name, "not_set_up", "no key is set for it")
    adapter = PROVIDERS.get(provider)
    if adapter is None:
        return Check(name, "failed", "no adapter is registered for it")
    request = CompletionRequest(
        model.model_id,
        "Reply with a JSON object holding one short word.",
        [Message("user", "Say hello in one word.")],
        SCHEMA,
        max_output_tokens=40,
    )
    started = time.monotonic()
    try:
        done = adapter.complete(request)
    except Exception as exc:  # noqa: BLE001 - any failure of a live call is the thing being reported
        return Check(name, "failed", f"{type(exc).__name__}: {str(exc)[:200]}")
    cost = model.cost_usd_micros(done.input_tokens, done.output_tokens)
    meter(f"smoke:{name}", model, done.input_tokens, done.output_tokens, cost)
    return Check(name, "ok", f"{model.model_id} answered in {time.monotonic() - started:.1f} s", cost / 1e6)


def image_check(meter: Callable[..., None], max_usd: float) -> Check:
    import yaml

    from athena.config import find_upwards
    from athena.renderers.image_prompts import render_studio
    from athena.tools.image_gen import IMAGE_PROVIDERS

    ceiling = float(
        yaml.safe_load(find_upwards("config/image_generation.yaml").read_text())["ceilings"]["draft_usd"]
    )
    candidates = [m for m in models_file().catalogue if "image_generation" in m.capabilities]
    priced: list[tuple[int, ModelRef, object]] = []
    for m in candidates:
        if m.provider not in IMAGE_PROVIDERS or not _has_key(m.provider):
            continue
        req = render_studio("A single red apple on a white table", m, ratio="1:1", purpose="draft")
        priced.append((req.estimate_usd_micros(m), m, req))
    if not priced:
        return Check("image", "not_set_up", "no image provider has a key")
    estimate, model, request = min(priced, key=lambda p: p[0])
    limit = min(ceiling, max_usd)
    if estimate / 1e6 > limit:
        return Check(
            "image",
            "skipped",
            f"cheapest draft ({model.ref}) is about US${estimate / 1e6:.3f}, over US${limit:.2f}",
        )
    try:
        done = IMAGE_PROVIDERS[model.provider].generate(request, [])  # type: ignore[arg-type]
    except Exception as exc:  # noqa: BLE001
        return Check("image", "failed", f"{type(exc).__name__}: {str(exc)[:200]}")
    cost = model.cost_usd_micros(done.input_tokens, done.output_tokens, done.image_input_tokens)
    meter("smoke:image", model, done.input_tokens, done.output_tokens, cost)
    return Check("image", "ok", f"{model.ref} drew {done.width}x{done.height}", cost / 1e6)


def run(*, images: bool, max_usd: float) -> list[Check]:
    from athena.llm.adapters import register_defaults as register_text
    from athena.tools.image_gen import register_defaults as register_images

    register_text()
    register_images()
    meter = request_meter(
        tenant_id=uuid.UUID(get_settings().tenant_id), workspace_id=None, key_prefix=f"smoke:{uuid.uuid4()}"
    )
    results: list[Check] = []
    spent = 0.0
    for provider in TEXT_PROVIDERS:
        if spent >= max_usd:
            results.append(Check(f"text:{provider}", "skipped", f"the US${max_usd:.2f} cap was reached"))
            continue
        results.append(text_check(provider, meter))
        spent += results[-1].usd
    if images:
        results.append(image_check(meter, max(0.0, max_usd - spent)))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m athena.evals.live_smoke", description=__doc__)
    parser.add_argument("--spend", action="store_true", help="allow the real, metered calls")
    parser.add_argument(
        "--images", action="store_true", help="also draw one draft picture (up to the draft ceiling)"
    )
    parser.add_argument("--max-usd", type=float, default=DEFAULT_MAX_USD)
    args = parser.parse_args(argv)
    if not args.spend:
        print(
            f"The live smoke test makes real, metered calls: about US$0.01 for text, plus up to US$0.07 with "
            f"--images, capped at US${args.max_usd:.2f}. Run again with --spend to go ahead.",
            file=sys.stderr,
        )
        return 3
    results = run(images=args.images, max_usd=args.max_usd)
    for c in results:
        print(f"  {c.status.upper():11} {c.name}  {c.detail}" + (f"  US${c.usd:.4f}" if c.usd else ""))
    total = sum(c.usd for c in results)
    failed = [c for c in results if c.status == "failed"]
    print(
        f"live smoke: {sum(c.status == 'ok' for c in results)} ok, {len(failed)} failed "
        f"· US${total:.4f} spent"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
