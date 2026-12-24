"""Preset and batch routes (ADR-0048): config, the pure router, and the pure request renderers.

A preset (Marketing Studio Image) or a batch (Ads Studio, up to eight candidate images) is a
generation route behind the Higgsfield adapter, chosen only when a person asks for it by name for a
use the config lists. It is never a default and never the brand, planning, QA or claims system:
the brand values, product photos and copy are Athena's and are passed in mechanically.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from athena.config import find_upwards
from athena.schemas.production import BrandTokens, PresetBlock


class Preset(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    label: str
    uses: list[str]
    ai_persona: bool = False  # an avatar or AI persona: labelled everywhere, never a testimonial


class Family(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    endpoint: str
    presets_endpoint: str = ""
    max_references: int
    max_concepts: int = 1
    fields: dict[str, str]


class PresetConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    enabled: bool = False
    version: str
    checked: str
    base_url: str
    poll_seconds: int = 5
    timeout_seconds: int = 540
    families: dict[str, Family]
    uses: list[str]
    batch_uses: list[str]
    presets: list[Preset] = Field(default_factory=list[Preset])

    def preset(self, preset_id: str) -> Preset | None:
        return next((p for p in self.presets if p.id == preset_id), None)


@lru_cache
def preset_config() -> PresetConfig:
    path = Path(os.environ.get("ATHENA_PRESET_CONFIG") or find_upwards("config/preset_routes.yaml"))
    return PresetConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


RENDERER = "higgsfield_preset"


def renderer_name() -> str:
    return f"{RENDERER}@{preset_config().version}"


@dataclass(frozen=True)
class Route:
    kind: Literal["preset", "batch"]
    family: str
    preset: Preset | None


class RouteUnavailable(Exception):
    """The route cannot be used; the message says why and what to do. Raised before any spend."""


def resolve(
    kind: Literal["preset", "batch"],
    use: str,
    *,
    preset_id: str | None = None,
    key_available: bool,
    config: PresetConfig | None = None,
) -> Route:
    """Pure: a preset or batch route exists only for a listed use, asked for by name, with a usable
    Higgsfield key. Anything else is unavailable, so the run never starts on a route it cannot take."""
    cfg = config or preset_config()
    if not cfg.enabled:
        raise RouteUnavailable(
            "Templates and batches are switched off: the owner has not yet chosen which Higgsfield "
            "presets Athena may use (config/preset_routes.yaml)."
        )
    if not key_available:
        raise RouteUnavailable(
            "Templates and batches need a Higgsfield key: an admin adds it in Settings, Providers."
        )
    if kind == "batch":
        if use not in cfg.batch_uses:
            raise RouteUnavailable(f"“{use}” is not something a batch may be used for.")
        return Route("batch", "ads_studio", None)
    preset = cfg.preset(preset_id or "")
    if preset is None:
        raise RouteUnavailable("That template is not on the list Athena may use.")
    if use not in cfg.uses or use not in preset.uses:
        raise RouteUnavailable(f"The template “{preset.label}” is not allowed for “{use}”.")
    return Route("preset", "marketing_studio_image", preset)


# --- request bodies: pure, so their shape is snapshot-tested ------------------------------------

TESTIMONIAL = re.compile(
    r"[“\"”]|\b(I|my|me|we|our)\b.{0,40}\b(love|loved|swear|recommend|favourite|favorite|changed)\b", re.I
)


def is_testimonial(text: str) -> bool:
    """Copy written as a customer's own voice (ADR-0024). An AI persona must not carry it."""
    return bool(TESTIMONIAL.search(text))


def render_preset(block: PresetBlock, *, prompt: str, image_urls: list[str]) -> dict[str, Any]:
    fam = preset_config().families[block.family]
    f = fam.fields
    return {
        f["prompt"]: prompt[:1500],
        f["preset"]: block.preset_id,
        f["enhance"]: True,
        f["images"]: image_urls[: fam.max_references],
        f["ratio"]: block.ratio,
    }


def ads_brief(
    *, idea: str, headline: str, brand: BrandTokens, brand_name: str, audience: str, offering: str
) -> str:
    """The Ads Studio brief, assembled from Athena's own concept, brand values and audience."""
    lines = [
        f"Brand: {brand_name}",
        f"Brand colours: {brand.primary}, {brand.secondary}, accent {brand.accent}",
        f"Offer: {offering}" if offering else "",
        f"Idea: {idea}",
        f"Message: {headline}",
        f"Audience: {audience}" if audience else "",
        "Do not draw logos. Leave clear space for text, which is added afterwards.",
    ]
    return "\n".join(x for x in lines if x)[:2000]


def render_batch(brief: str, *, count: int, image_urls: list[str]) -> dict[str, Any]:
    fam = preset_config().families["ads_studio"]
    f = fam.fields
    return {
        f["brief"]: brief,
        f["count"]: max(1, min(count, fam.max_concepts)),
        f["images"]: image_urls[: fam.max_references],
    }
