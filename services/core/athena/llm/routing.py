"""Which model serves each task type (ADR-0006, ADR-0053).

The catalogue and the defaults live in config/models.yaml. Staff choices are saved as versions in
model_routing_version; the latest version wins, task by task, over the defaults.
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.config import get_settings

Tier = Literal["T1", "T2", "T3", "V"]
# CHAT and CHAT_FAST are the assistant's Thorough and Fast settings (ADR-0055).
# VIDEO: calls that send a video with its sound (ADR-0061); only models that read video take them.
TaskType = Literal["T1", "T2", "T3", "CHAT", "CHAT_FAST", "V", "IMAGE", "VIDEO"]
TASK_TYPES: tuple[TaskType, ...] = ("T1", "T2", "T3", "CHAT", "CHAT_FAST", "V", "IMAGE", "VIDEO")
Capability = Literal["text", "structured", "vision", "video", "image_generation", "input_fidelity"]
# How hard the model thinks before answering. Every text provider we use takes these three levels
# (OpenAI reasoning.effort, Anthropic output_config.effort, Gemini thinkingLevel); config/models.yaml
# lists which models accept them.
Reasoning = Literal["low", "medium", "high"]

TASK_NEEDS: dict[TaskType, frozenset[Capability]] = {
    "T1": frozenset({"text", "structured"}),
    "T2": frozenset({"text", "structured"}),
    "T3": frozenset({"text", "structured"}),
    "CHAT": frozenset({"text", "structured"}),
    "CHAT_FAST": frozenset({"text", "structured"}),
    "V": frozenset({"vision", "structured"}),
    "IMAGE": frozenset({"image_generation"}),
    "VIDEO": frozenset({"text", "structured", "video"}),
}


class ModelRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, protected_namespaces=())
    provider: str
    model_id: str
    usd_per_mtok_in: float = Field(ge=0)
    usd_per_mtok_out: float = Field(ge=0)
    checked: date
    label: str = ""
    family: str = ""
    capabilities: tuple[Capability, ...] = ("text", "structured")
    # Reasoning levels the model accepts; empty means it takes none and runs at its own default.
    reasoning: tuple[Reasoning, ...] = ()
    # Image models (ADR-0047): reference images are billed at their own input rate, and the output
    # tokens an image takes per quality setting feed the cost estimate before a call is made.
    usd_per_mtok_image_in: float | None = Field(default=None, ge=0)
    image_tokens: dict[str, int] = {}

    @property
    def ref(self) -> str:
        return f"{self.provider}/{self.model_id}"

    def cost_usd_micros(self, input_tokens: int, output_tokens: int, image_input_tokens: int = 0) -> int:
        # USD per million tokens equals micro-USD per token.
        image_rate = self.usd_per_mtok_image_in
        if image_rate is None:
            image_rate = self.usd_per_mtok_in
        return round(
            input_tokens * self.usd_per_mtok_in
            + image_input_tokens * image_rate
            + output_tokens * self.usd_per_mtok_out
        )


class Route(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    primary: ModelRef
    fallbacks: list[ModelRef] = []
    reasoning: Reasoning | None = None

    @property
    def models(self) -> list[ModelRef]:
        return [self.primary, *self.fallbacks]

    def reasoning_for(self, model: ModelRef) -> Reasoning | None:
        """The route's level if this model takes it; otherwise the model's own default."""
        return self.reasoning if self.reasoning in model.reasoning else None


class Routing(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tiers: dict[TaskType, Route] = {}
    # Task types whose saved choice names a model no longer in the catalogue, with the reason. Only
    # calls for that task type fail; the others keep working.
    broken: dict[TaskType, str] = {}

    def route(self, step: str, tier: TaskType) -> Route:
        if tier in self.broken:
            raise RoutingError(f"{self.broken[tier]} (step {step}); choose again in Settings, Models")
        route = self.tiers.get(tier)
        if route is None:
            raise LookupError(f"no model is routed for tier {tier} (step {step}); see config/models.yaml")
        return route


class RouteRefs(BaseModel):
    """A route as stored and edited: catalogue refs, not full model records."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    primary: str
    fallbacks: list[str] = []
    reasoning: Reasoning | None = None


class ModelsFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    catalogue: list[ModelRef]
    defaults: dict[TaskType, RouteRefs]
    # Old ref -> current ref, for models the provider renamed. Saved choices are read through this,
    # so a rename in the catalogue does not strand what staff chose.
    renamed: dict[str, str] = {}

    def by_ref(self) -> dict[str, ModelRef]:
        return {m.ref: m for m in self.catalogue}

    def current(self, refs: RouteRefs) -> RouteRefs:
        def up(ref: str) -> str:
            return self.renamed.get(ref, ref)

        fallbacks = list(dict.fromkeys(f for f in map(up, refs.fallbacks) if f != up(refs.primary)))
        return RouteRefs(primary=up(refs.primary), fallbacks=fallbacks, reasoning=refs.reasoning)


def load_models_file(path: Path) -> ModelsFile:
    return ModelsFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


@lru_cache
def models_file() -> ModelsFile:
    return load_models_file(Path(get_settings().models_config))


class RoutingError(LookupError):
    pass


def build(refs: dict[TaskType, RouteRefs], catalogue: dict[str, ModelRef]) -> Routing:
    """Resolve refs to models. A task type with an unknown ref is marked broken, not fatal to the rest."""
    tiers: dict[TaskType, Route] = {}
    broken: dict[TaskType, str] = {}
    for task, r in refs.items():
        try:
            tiers[task] = Route(
                primary=catalogue[r.primary],
                fallbacks=[catalogue[f] for f in r.fallbacks],
                reasoning=r.reasoning,
            )
        except KeyError as exc:
            broken[task] = f"{task}: {exc.args[0]} is not in the model catalogue"
    return Routing(tiers=tiers, broken=broken)


def saved_refs(session: Session) -> tuple[dict[TaskType, RouteRefs], int | None]:
    from athena.db.tables import ModelRoutingVersion

    latest = session.scalars(
        select(ModelRoutingVersion).order_by(ModelRoutingVersion.id.desc()).limit(1)
    ).first()
    if latest is None:
        return {}, None
    mf = models_file()
    return {
        k: mf.current(RouteRefs.model_validate(v)) for k, v in latest.routes.items() if k in TASK_TYPES
    }, latest.id  # type: ignore[misc]


def effective_refs(session: Session) -> dict[TaskType, RouteRefs]:
    saved, _ = saved_refs(session)
    return {**models_file().defaults, **saved}


def get_routing() -> Routing:
    """The routing in force now: the latest saved version over the defaults."""
    from athena.db.engine import get_sessionmaker

    with get_sessionmaker()() as session:
        refs = effective_refs(session)
    return build(refs, models_file().by_ref())


TASK_LABELS: dict[TaskType, tuple[str, str]] = {
    "T1": ("Planning and concepts", "Research synthesis, campaign plans and concepts: the hardest thinking."),
    "T2": ("Writing and structured output", "Brand fields, copy drafts, humanising and prompt specs."),
    "T3": ("Fast tasks", "Classifying, de-duplicating and scoring: many small calls."),
    "CHAT": ("Assistant: Thorough", "The assistant panel when Thorough is on: harder questions and changes."),
    "CHAT_FAST": ("Assistant: Fast", "The assistant panel when Fast is on: quick questions and look-ups."),
    "V": ("Image checking", "The critic that reviews generated images against the brand."),
    "IMAGE": ("Image generation", "Generated plates when the client has no suitable photo (from Phase 2)."),
    "VIDEO": (
        "Watching videos",
        "Competitors' reels watched with their sound, when the reel prompt takes video.",
    ),
}


def _free_tier(provider: str) -> bool:
    from athena.secrets.providers import provider_catalogue

    info = provider_catalogue().get(provider)
    return bool(info and info.free_tier)


def problems(
    refs: dict[TaskType, RouteRefs], catalogue: dict[str, ModelRef], available: set[str]
) -> list[str]:
    """Why a set of choices cannot be saved, in words staff can act on. Empty means valid."""
    found: list[str] = []
    for task, r in refs.items():
        name = TASK_LABELS[task][0]
        chain = [r.primary, *r.fallbacks]
        if len(set(chain)) != len(chain):
            found.append(f"{name}: a fallback repeats a model already in the list.")
        for ref in chain:
            model = catalogue.get(ref)
            if model is None:
                found.append(f"{name}: {ref} is not in the model catalogue.")
                continue
            missing = TASK_NEEDS[task] - set(model.capabilities)
            if missing:
                found.append(f"{name}: {model.label} cannot do {', '.join(sorted(missing))}.")
            if ref == r.primary and r.reasoning and r.reasoning not in model.reasoning:
                found.append(f"{name}: {model.label} does not take a reasoning level; choose none.")
            if model.provider not in available and not (_free_tier(model.provider) and len(chain) > 1):
                # ADR-0059: a free tier without its key is skipped at call time when paid models follow.
                found.append(
                    f"{name}: {model.label} needs a {model.provider} key or login (Settings, above)."
                )
    critic, generator = refs.get("V"), refs.get("IMAGE")
    if critic and generator and generator.primary in catalogue:
        gen_family = catalogue[generator.primary].family
        for ref in [critic.primary, *critic.fallbacks]:
            if ref in catalogue and catalogue[ref].family == gen_family:
                found.append(
                    f"Image checking: {catalogue[ref].label} is from the same family as the image generator; "
                    "choose a different family so the critic is independent (ADR-0006)."
                )
    return found
