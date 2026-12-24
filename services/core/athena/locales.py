"""Locales (ADR-0041): language tags, script fonts and review status, from ``config/locales.yaml``."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel

from athena.config import find_upwards


class Locale(BaseModel):
    tag: str
    label: str
    fonts: list[str] = []
    reviewed: bool = False


class Locales(BaseModel):
    locales: dict[str, Locale]


@lru_cache
def locales() -> dict[str, Locale]:
    path = Path(os.environ.get("ATHENA_LOCALES_CONFIG") or find_upwards("config/locales.yaml"))
    return Locales.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {}).locales


def locale(language: str) -> Locale:
    return locales().get(language) or locales()["en"]
