"""Image generation settings from config/image_generation.yaml (ADR-0007, ADR-0014, ADR-0047)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from athena.config import find_upwards
from athena.schemas.production import Purpose


class Ceilings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    draft_usd: float
    final_usd: float
    concept_usd: float

    def usd_micros(self, purpose: Purpose) -> int:
        return round((self.draft_usd if purpose == "draft" else self.final_usd) * 1_000_000)


class FixLoop(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    max_attempts: int = 2
    switch_provider_on_attempt: int = 2


class QAThresholds(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    palette_delta_e_soft: float = 12
    palette_delta_e_major: float = 24
    safe_zone_edge_ratio: float = 1.6
    safe_zone_edge_min: float = 18
    critic_min: float = 3
    critic_mean: float = 3.6


class GenerationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    ceilings: Ceilings
    quality: dict[str, dict[Purpose, str]]
    fix_loop: FixLoop = FixLoop()
    qa: QAThresholds = QAThresholds()


@lru_cache
def generation_config() -> GenerationConfig:
    path = Path(os.environ.get("ATHENA_GENERATION_CONFIG") or find_upwards("config/image_generation.yaml"))
    return GenerationConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
