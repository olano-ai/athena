"""Renderers are pure and snapshot-tested (ADR-0012): same spec and model, same payload; every palette
colour and every avoid item reaches the prompt; the renderer module does not import the LLM gateway."""

import ast
import json
import os
from datetime import date
from pathlib import Path

import pytest

from athena.llm.routing import ModelRef
from athena.renderers import image_prompts as rp
from athena.schemas.production import (
    BrandConstraints,
    BrandTokens,
    PaletteEntry,
    PromptSpec,
    Reference,
    TextLayers,
)

SNAPSHOT = Path(__file__).parent / "snapshots" / "image_requests.json"

FLARE = ModelRef(
    provider="openai",
    model_id="gpt-image-2.5-flare",
    usd_per_mtok_in=5,
    usd_per_mtok_image_in=8,
    usd_per_mtok_out=30,
    image_tokens={"low": 823, "medium": 1800, "high": 7000},
    checked=date(2026, 11, 7),
)
OLD_GPT = FLARE.model_copy(update={"model_id": "gpt-image-1.5"})
NANO_PRO = ModelRef(
    provider="google_ai",
    model_id="gemini-3-pro-image",
    usd_per_mtok_in=2,
    usd_per_mtok_out=120,
    image_tokens={"1K": 1120, "2K": 1120, "4K": 2000},
    checked=date(2026, 11, 7),
)


def spec(**over: object) -> PromptSpec:
    base: dict[str, object] = {
        "media_source": "generated",
        "purpose": "final",
        "aspect_ratio": "4:5",
        "text_layers": TextLayers(headline="Pineapple tarts, rolled by hand", cta="Order now"),
        "template_family": "bottom-scrim",
        "template_version": "1.0",
        "brand": BrandTokens(),
        "idea": "Our pineapple tarts in a Tiong Bahru kitchen",
        "subject": "A tin of golden pineapple tarts, lids open, a few tarts on a wooden board",
        "scene": "A sunlit heritage shophouse kitchen in Tiong Bahru, flour on the counter",
        "composition": "Three-quarter view from slightly above, subject in the upper two thirds",
        "lighting": "Soft morning window light",
        "style": "An editorial food photograph",
        "mood": "Warm and homely",
        "avoid": ["plastic sheen", "stacked tins"],
        "safe_zones": ["the lower third of the frame"],
        "brand_constraints": BrandConstraints(
            palette=[
                PaletteEntry(hex="#b5452b", role="primary", name="terracotta"),
                PaletteEntry(hex="#f6efe2", role="secondary", name="cream"),
                PaletteEntry(hex="#f0c419", role="accent", name="yellow"),
            ],
            visual_style="Warm, close, handmade.",
            donts=["neon colours"],
        ),
        "references": [
            Reference(blob_sha256="a" * 64, mime="image/jpeg", role="product", note="the CNY tart tin")
        ],
    }
    base.update(over)
    return PromptSpec.model_validate(base)


CASES = {
    "flare_final_4x5": (rp.render_gpt_image, spec(), FLARE),
    "flare_draft_1x1": (rp.render_gpt_image, spec(purpose="draft", aspect_ratio="1:1", references=[]), FLARE),
    "gpt15_final_9x16": (rp.render_gpt_image, spec(aspect_ratio="9:16"), OLD_GPT),
    "nano_final_4x5": (rp.render_nano_banana, spec(), NANO_PRO),
    "nano_draft_16x9": (rp.render_nano_banana, spec(purpose="draft", aspect_ratio="16:9"), NANO_PRO),
    "nano_in_image_text": (rp.render_nano_banana, spec(text_mode="in_image", references=[]), NANO_PRO),
}


def _payload(req: rp.ImageRequest) -> dict[str, object]:
    return {
        "provider": req.provider,
        "model_id": req.model_id,
        "renderer": req.renderer,
        "prompt": req.prompt,
        "size": req.size,
        "quality": req.quality,
        "params": req.params,
        "reference_count": req.reference_count,
        "estimated_output_tokens": req.estimated_output_tokens,
    }


def test_snapshots_match() -> None:
    got = {name: _payload(fn(s, m)) for name, (fn, s, m) in CASES.items()}
    if os.environ.get("UPDATE_SNAPSHOTS") or not SNAPSHOT.exists():
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(json.dumps(got, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    want = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert got == want, "renderer output changed: review the diff, then UPDATE_SNAPSHOTS=1"


@pytest.mark.parametrize("name", sorted(CASES))
def test_every_palette_colour_and_avoid_item_is_in_the_prompt(name: str) -> None:
    fn, s, m = CASES[name]
    req = fn(s, m)
    for c in s.brand_constraints.palette:  # type: ignore[union-attr]
        assert c.hex in req.prompt and c.name in req.prompt
    for a in s.avoid + s.brand_constraints.donts:  # type: ignore[union-attr]
        assert a in req.prompt
    assert "logo" in req.prompt.lower()
    if s.text_mode == "composited":
        assert "text" in req.prompt.lower() and "headline" in req.prompt.lower()
    else:
        assert s.text_layers.headline in req.prompt
    # Deterministic: the same inputs give the same request.
    assert fn(s, m) == req


def test_sizes_quality_and_estimates() -> None:
    final = rp.render_gpt_image(spec(), FLARE)
    assert final.params["size"] == "1088x1360" and final.quality == "high"
    assert rp.render_gpt_image(spec(aspect_ratio="9:16"), OLD_GPT).params["size"] == "1024x1536"
    draft = rp.render_gpt_image(spec(purpose="draft", references=[]), FLARE)
    assert draft.quality == "low" and draft.estimated_output_tokens == 823
    # 823 output tokens at $30 and the prompt at $5, in micro-dollars: a few cents.
    assert 24_000 < draft.estimate_usd_micros(FLARE) < 30_000
    nano = rp.render_nano_banana(spec(), NANO_PRO)
    assert nano.params == {"aspectRatio": "4:5", "imageSize": "2K"}
    assert 134_000 < nano.estimate_usd_micros(NANO_PRO) < 140_000  # $0.134 plus the reference and prompt
    # Reference images count in the estimate at the image input rate.
    assert rp.render_gpt_image(spec(), FLARE).estimate_usd_micros(FLARE) > rp.render_gpt_image(
        spec(references=[]), FLARE
    ).estimate_usd_micros(FLARE)


def test_unrenderable_cases() -> None:
    with pytest.raises(rp.Unrenderable):
        rp.render_gpt_image(spec(media_source="supplied"), FLARE)
    with pytest.raises(rp.Unrenderable):
        rp.render_nano_banana(spec(subject=""), NANO_PRO)
    many = [Reference(blob_sha256=f"{i:064x}", mime="image/png", role="product") for i in range(6)]
    with pytest.raises(rp.Unrenderable):
        rp.render_nano_banana(spec(references=many), NANO_PRO)
    assert rp.render_gpt_image(spec(references=many), FLARE).reference_count == 6


def test_renderers_do_not_import_the_llm_gateway() -> None:
    tree = ast.parse(Path(rp.__file__).read_text(encoding="utf-8"))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module} | {
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
    }
    assert not any(m.startswith("athena.llm") and m != "athena.llm.routing" for m in imported)
