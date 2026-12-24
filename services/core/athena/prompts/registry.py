"""Prompt files with front-matter, loaded from prompts/ (ADR-0011). See prompts/README.md."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from athena.config import get_settings

STATUSES = frozenset({"draft", "candidate", "active", "retired"})
TIERS = frozenset({"T1", "T2", "T3", "V"})
_VERSION = re.compile(r"^(\d+)\.(\d+)$")
_PLACEHOLDER = re.compile(r"\{\{\s*([a-z_][a-z0-9_]*)\s*\}\}")


class PromptError(Exception):
    pass


def parse_version(v: str) -> tuple[int, int]:
    m = _VERSION.match(v)
    if not m:
        raise PromptError(f"version {v!r} is not MAJOR.MINOR")
    return int(m.group(1)), int(m.group(2))


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    status: str
    tier: str
    body: str
    meta: dict[str, Any]

    @property
    def ref(self) -> str:
        return f"{self.name}@{self.version}"

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.body.encode()).hexdigest()

    @property
    def placeholders(self) -> frozenset[str]:
        return frozenset(_PLACEHOLDER.findall(self.body))

    def render(self, **values: str) -> str:
        missing, extra = self.placeholders - values.keys(), values.keys() - self.placeholders
        if missing or extra:
            raise PromptError(f"{self.ref}: missing {sorted(missing)}, unexpected {sorted(extra)}")
        return _PLACEHOLDER.sub(lambda m: values[m.group(1)], self.body)


def parse(text: str, *, expected_name: str | None = None) -> Prompt:
    if not text.startswith("---\n"):
        raise PromptError("a prompt file starts with front-matter between --- lines")
    try:
        head, body = text[4:].split("\n---\n", 1)
    except ValueError:
        raise PromptError("front-matter is not closed with ---") from None
    meta = yaml.safe_load(head) or {}
    if not isinstance(meta, dict):
        raise PromptError("front-matter must be a mapping")
    meta = {str(k): v for k, v in meta.items()}  # type: ignore[union-attr]
    for key in ("name", "version", "status", "tier"):
        if not isinstance(meta.get(key), str):
            raise PromptError(f"front-matter needs {key!r} as a string (quote the version)")
    name, version, status, tier = (str(meta[k]) for k in ("name", "version", "status", "tier"))
    parse_version(version)
    if status not in STATUSES:
        raise PromptError(f"status {status!r} is not one of {sorted(STATUSES)}")
    if tier not in TIERS:
        raise PromptError(f"tier {tier!r} is not one of {sorted(TIERS)}")
    if expected_name is not None and name != expected_name:
        raise PromptError(f"name {name!r} does not match its path (expected {expected_name!r})")
    return Prompt(name=name, version=version, status=status, tier=tier, body=body.strip() + "\n", meta=meta)


def name_for(path: Path, root: Path) -> str:
    rel = path.relative_to(root)
    if len(rel.parts) != 2 or rel.suffix != ".md":
        raise PromptError(f"{rel}: prompts live at prompts/<skill>/<name>.md")
    return f"{rel.parts[0]}.{rel.stem}"


def prompts_dir() -> Path:
    return Path(get_settings().prompts_dir)


def load_all(root: Path | None = None) -> dict[str, Prompt]:
    root = root or prompts_dir()
    out: dict[str, Prompt] = {}
    for path in sorted(root.glob("*/*.md")):
        name = name_for(path, root)
        try:
            out[name] = parse(path.read_text(encoding="utf-8"), expected_name=name)
        except PromptError as exc:
            raise PromptError(f"{path.relative_to(root)}: {exc}") from None
    return out


@lru_cache
def get_prompt(name: str) -> Prompt:
    try:
        return load_all()[name]
    except KeyError:
        raise PromptError(f"no prompt named {name!r}") from None
