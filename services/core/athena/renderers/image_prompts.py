"""PromptSpec → provider payload, one pure function per model (ADR-0012, ADR-0047).

Renderers are deterministic: the same spec and model give the same request. Each encodes one
model's quirks: how it likes to be addressed, which sizes it accepts and how our ratios map to them,
how reference images are described, how "keep this area empty" is said. Brand constraints are
already in the spec (merged mechanically by spec.compile) and every renderer must put each palette
colour and each ``avoid`` item into the prompt, which the tests check. This module never imports
``athena.llm``: model quirks live here, LLM calls live there.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from athena.llm.routing import ModelRef  # a plain data model, not the LLM gateway
from athena.schemas.production import SIZES, PromptSpec

RENDERER_VERSION = "1.0"


class Unrenderable(Exception):
    """This spec cannot be rendered faithfully for this model; the router tries the next one."""


@dataclass(frozen=True)
class ImageRequest:
    """What a transport sends: provider-neutral fields plus the provider's own parameters."""

    provider: str
    model_id: str
    renderer: str
    prompt: str
    size: str  # the provider's size or ratio word, as asked for
    quality: str
    params: dict[str, object] = field(default_factory=dict[str, object])
    reference_count: int = 0
    estimated_output_tokens: int = 0
    # How the provider's output maps back to our frame.
    out_width: int = 0
    out_height: int = 0

    def estimate_usd_micros(self, model: ModelRef) -> int:
        """Before the call: the output tokens for this quality, the prompt, and the reference images."""
        text_in = max(80, len(self.prompt) // 4)
        image_in = self.reference_count * 600
        return model.cost_usd_micros(text_in, self.estimated_output_tokens, image_in)


# --- shared wording -----------------------------------------------------------------------------


def _sentence(s: str) -> str:
    s = s.strip().rstrip(".")
    return s + "." if s else ""


def _palette_line(spec: PromptSpec) -> str:
    bc = spec.brand_constraints
    if bc is None or not bc.palette:
        return ""
    parts = [f"{c.name or c.role} {c.hex}" if c.name else f"{c.role} {c.hex}" for c in bc.palette]
    return "Colour palette, use these and colours that sit well with them: " + ", ".join(parts) + "."


def _avoid_items(spec: PromptSpec) -> list[str]:
    items = list(dict.fromkeys(a.strip() for a in spec.avoid if a.strip()))
    bc = spec.brand_constraints
    if bc is not None:
        for d in bc.donts:
            if d.strip() and d.strip() not in items:
                items.append(d.strip())
        if bc.no_logos:
            items.append("logos, wordmarks, brand names or watermarks")
        if bc.no_text and spec.text_mode == "composited":
            items.append("text, letters, numbers or signage with legible words")
    return items


def _references_line(spec: PromptSpec, *, first_index: int = 1) -> str:
    refs = [r for r in spec.references if r.role in ("edit", "product", "style", "continuity")]
    if not refs:
        return ""
    words = {
        "edit": "the picture to change: keep its composition, subject, colours and light, "
        "and change only what is asked",
        "product": "the product itself: keep its shape, label, colours and proportions exactly as shown",
        "style": "a style reference: match its look and feel, not its content",
        "continuity": "the previous frame of this set: keep the same look, light and palette",
    }
    lines = [
        f"Image {first_index + i} is {words[r.role]}" + (f" ({r.note})" if r.note else "")
        for i, r in enumerate(refs)
    ]
    return " ".join(_sentence(x) for x in lines)


def _clear_zone_line(spec: PromptSpec, verb: str) -> str:
    if spec.text_mode != "composited" or not spec.safe_zones:
        return ""
    zones = " and ".join(spec.safe_zones)
    return _sentence(
        f"{verb} {zones} plain, simple and free of detail; a headline will be placed there later"
    )


def _in_image_text_line(spec: PromptSpec) -> str:
    if spec.text_mode != "in_image":
        return ""
    return _sentence(f'Render exactly this text in the scene, spelled exactly: "{spec.text_layers.headline}"')


def _check_shared(spec: PromptSpec) -> None:
    if spec.media_source != "generated":
        raise Unrenderable("only generated plates are rendered; supplied plates skip the model")
    if not spec.subject.strip():
        raise Unrenderable("the spec has no subject")
    if spec.aspect_ratio not in SIZES:
        raise Unrenderable(f"ratio {spec.aspect_ratio} is not supported")


# --- GPT Image (OpenAI Images API) ----------------------------------------------------------------

# Standard sizes for the GPT Image models before 2 (gpt-image-1.5, gpt-image-1-mini): nearest, then
# the plate is cropped to our frame. GPT Image 2 and later accept any WIDTHxHEIGHT divisible by 16.
_GPT_STANDARD: dict[str, tuple[int, int]] = {
    "1:1": (1024, 1024),
    "4:5": (1024, 1536),
    "9:16": (1024, 1536),
    "16:9": (1536, 1024),
}
_GPT_FREE: dict[str, tuple[int, int]] = {
    "1:1": (1024, 1024),
    "4:5": (1088, 1360),
    "9:16": (1088, 1936),
    "16:9": (1920, 1088),
}
GPT_QUALITY_DEFAULT = {"draft": "low", "final": "high"}
MAX_GPT_REFERENCES = 16


def _gpt_free_sizes(model_id: str) -> bool:
    return not (model_id.startswith("gpt-image-1") or model_id.startswith("chatgpt-image"))


def render_gpt_image(
    spec: PromptSpec, model: ModelRef, *, quality: dict[str, str] | None = None
) -> ImageRequest:
    """GPT Image likes a direct, well-ordered description: subject, scene, composition, light, style,
    then explicit exclusions. References go to the edits endpoint, product first."""
    _check_shared(spec)
    refs = [r for r in spec.references if r.role in ("edit", "product", "style", "continuity")]
    if len(refs) > MAX_GPT_REFERENCES:
        raise Unrenderable(f"GPT Image takes at most {MAX_GPT_REFERENCES} reference images")
    q = (quality or GPT_QUALITY_DEFAULT)[spec.purpose]
    w, h = (_GPT_FREE if _gpt_free_sizes(model.model_id) else _GPT_STANDARD)[spec.aspect_ratio]
    parts = [
        _sentence(spec.style or "An editorial photograph"),
        _sentence(spec.subject),
        _sentence(spec.scene),
        _sentence(spec.composition),
        _clear_zone_line(spec, "Keep"),
        _sentence(spec.lighting),
        _sentence(spec.mood),
        _palette_line(spec),
        _sentence(spec.brand_constraints.visual_style if spec.brand_constraints else ""),
        _references_line(spec),
        _in_image_text_line(spec),
    ]
    avoid = _avoid_items(spec)
    if avoid:
        parts.append("Do not include: " + "; ".join(avoid) + ".")
    prompt = " ".join(p for p in parts if p)
    return ImageRequest(
        provider=model.provider,
        model_id=model.model_id,
        renderer=f"gpt_image@{RENDERER_VERSION}",
        prompt=prompt,
        size=f"{w}x{h}",
        quality=q,
        params={"size": f"{w}x{h}", "quality": q, "output_format": "png", "n": 1},
        reference_count=len(refs),
        estimated_output_tokens=model.image_tokens.get(q, 4000),
        out_width=w,
        out_height=h,
    )


# --- Nano Banana (Gemini API) -------------------------------------------------------------------

NANO_RATIOS = {"1:1": "1:1", "4:5": "4:5", "9:16": "9:16", "16:9": "16:9"}
NANO_QUALITY_DEFAULT = {"draft": "1K", "final": "2K"}
MAX_NANO_REFERENCES = 5  # high-fidelity references on Nano Banana Pro (ai.google.dev, 2026-11-07)


def render_nano_banana(
    spec: PromptSpec, model: ModelRef, *, quality: dict[str, str] | None = None
) -> ImageRequest:
    """Nano Banana responds best to a narrative description of the scene, with camera and light
    named, and references introduced as numbered images. The ratio is a parameter, not prose."""
    _check_shared(spec)
    refs = [r for r in spec.references if r.role in ("edit", "product", "style", "continuity")]
    if len(refs) > MAX_NANO_REFERENCES:
        raise Unrenderable(f"Nano Banana takes at most {MAX_NANO_REFERENCES} reference images with fidelity")
    q = (quality or NANO_QUALITY_DEFAULT)[spec.purpose]
    style = spec.style or "an editorial photograph"
    parts = [
        _sentence(f"Create {style[0].lower() + style[1:] if style else style} of {spec.subject}"),
        _sentence(spec.scene),
        _sentence(spec.composition),
        _clear_zone_line(spec, "Leave"),
        _sentence(spec.lighting),
        _sentence(spec.mood),
        _palette_line(spec),
        _sentence(spec.brand_constraints.visual_style if spec.brand_constraints else ""),
        _references_line(spec),
        _in_image_text_line(spec),
    ]
    avoid = _avoid_items(spec)
    if avoid:
        parts.append("Avoid: " + "; ".join(avoid) + ".")
    prompt = " ".join(p for p in parts if p)
    ratio = NANO_RATIOS[spec.aspect_ratio]
    return ImageRequest(
        provider=model.provider,
        model_id=model.model_id,
        renderer=f"nano_banana@{RENDERER_VERSION}",
        prompt=prompt,
        size=f"{ratio} at {q}",
        quality=q,
        params={"aspectRatio": ratio, "imageSize": q},
        reference_count=len(refs),
        estimated_output_tokens=model.image_tokens.get(q, 1120),
        out_width=0,  # the provider picks the pixel size for the ratio
        out_height=0,
    )


Renderer = Callable[..., ImageRequest]
RENDERERS: dict[str, Renderer] = {"openai": render_gpt_image, "google_ai": render_nano_banana}


# --- studio pictures (ADR-0058): a staff prompt, no PromptSpec ------------------------------------

STUDIO_RATIOS = ("1:1", "4:5", "9:16", "16:9")


def render_studio(
    prompt: str, model: ModelRef, *, ratio: str, purpose: str, reference_count: int = 0
) -> ImageRequest:
    """A picture from staff's own words, outside a post: drafts, mood boards, reference material.

    Pure and deterministic like the post renderers. No brand injection and no template: it is not a
    client deliverable (posts still go through PromptSpec and compositing, ADR-0012, ADR-0013). If the
    prompt does not ask for words, the model is told to leave text and logos out.
    """
    if ratio not in STUDIO_RATIOS:
        raise Unrenderable(f"{ratio} is not one of {', '.join(STUDIO_RATIOS)}")
    words = prompt.strip()
    if not any(w in words.lower() for w in ("text", "word", "headline", "logo", "lettering", "caption")):
        words = _sentence(words) + " No text, lettering or logos in the image."
    if reference_count:
        words += (
            f" Use the {reference_count} attached image{'s' if reference_count > 1 else ''} as reference."
        )
    if model.provider == "openai":
        q = GPT_QUALITY_DEFAULT["final" if purpose == "final" else "draft"]
        w, h = (_GPT_FREE if _gpt_free_sizes(model.model_id) else _GPT_STANDARD)[ratio]
        if reference_count > MAX_GPT_REFERENCES:
            raise Unrenderable(f"GPT Image takes at most {MAX_GPT_REFERENCES} reference images")
        return ImageRequest(
            provider=model.provider,
            model_id=model.model_id,
            renderer=f"studio_gpt_image@{RENDERER_VERSION}",
            prompt=words,
            size=f"{w}x{h}",
            quality=q,
            params={"size": f"{w}x{h}", "quality": q, "output_format": "png", "n": 1},
            reference_count=reference_count,
            estimated_output_tokens=model.image_tokens.get(q, 4000),
            out_width=w,
            out_height=h,
        )
    if model.provider == "google_ai":
        q = NANO_QUALITY_DEFAULT["final" if purpose == "final" else "draft"]
        if reference_count > MAX_NANO_REFERENCES:
            raise Unrenderable(
                f"Nano Banana takes at most {MAX_NANO_REFERENCES} reference images with fidelity"
            )
        return ImageRequest(
            provider=model.provider,
            model_id=model.model_id,
            renderer=f"studio_nano_banana@{RENDERER_VERSION}",
            prompt=words,
            size=f"{NANO_RATIOS[ratio]} at {q}",
            quality=q,
            params={"aspectRatio": NANO_RATIOS[ratio], "imageSize": q},
            reference_count=reference_count,
            estimated_output_tokens=model.image_tokens.get(q, 1120),
        )
    raise Unrenderable(f"no studio renderer for {model.provider}")
