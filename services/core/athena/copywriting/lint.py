"""Copy lint (ADR-0015): deterministic checks on captions and headlines, from config/lint/<lang>.yaml.

Mechanical fixes (em dashes) are applied; everything else is reported, and a caption that still
fails gets one rewrite. Must-have lines are the quoted phrases, @handles and #tags in the brief's
"must include" items; words to avoid are the brief's short "avoid" items.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from athena.config import find_upwards
from athena.copywriting.claims import ClaimsRegister, check_claims
from athena.schemas.planning import LintFinding, PlacementCopy


class LintPack(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    banned_phrases: list[str] = []
    replace: dict[str, str] = {}
    max_exclamations: int = 1
    max_hashtags: int = 12


@lru_cache
def lint_pack(language: str = "en") -> LintPack:
    base = Path(os.environ.get("ATHENA_LINT_DIR") or find_upwards("config/lint"))
    path = base / f"{language}.yaml"
    if not path.exists():
        path = base / "en.yaml"
    return LintPack.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


QUOTED = re.compile(r"[\"“”']([^\"“”']{2,80})[\"“”']")
HANDLE = re.compile(r"(?<![\w@])[@#][\w.]{2,40}")


def must_haves(mandatory: list[str]) -> list[str]:
    """The exact strings a caption must carry: quoted phrases, @handles and #tags."""
    found: list[str] = []
    for item in mandatory:
        found += [m.strip() for m in QUOTED.findall(item)]
        found += [m.rstrip(".") for m in HANDLE.findall(item)]
    return list(dict.fromkeys(f for f in found if f))


def avoid_words(avoid: list[str]) -> list[str]:
    """Short avoid items (up to four words) can be checked; longer ones are guidance for the model."""
    return [a.strip().strip(".") for a in avoid if 0 < len(a.split()) <= 4]


def fix(text: str, pack: LintPack) -> str:
    for old, new in pack.replace.items():
        text = text.replace(old, new)
    return re.sub(r"\s+,", ",", text).replace(" ,", ",")


def _has(text: str, phrase: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(phrase.lower())}(?!\w)", text.lower()) is not None


def lint_text(text: str, pack: LintPack, *, avoid: list[str] = ()) -> list[LintFinding]:  # type: ignore[assignment]
    found: list[LintFinding] = []
    for p in pack.banned_phrases:
        if _has(text, p):
            found.append(
                LintFinding(rule="banned_phrase", detail=f"“{p}” reads like filler; say it plainly.")
            )
    for a in avoid:
        if _has(text, a):
            found.append(LintFinding(rule="avoid", detail=f"The brief asks to avoid “{a}”."))
    if text.count("!") > pack.max_exclamations:
        found.append(
            LintFinding(
                rule="exclamations",
                detail=f"{text.count('!')} exclamation marks; keep to {pack.max_exclamations}.",
            )
        )
    return found


def lint_copy(
    placements: list[PlacementCopy],
    *,
    mandatory: list[str],
    avoid: list[str],
    language: str = "en",
    claims: ClaimsRegister | None = None,
) -> tuple[list[PlacementCopy], list[LintFinding]]:
    """Fix what can be fixed mechanically, then report what is left, per placement. With a claims
    register, unsupported claims are findings too (ADR-0024)."""
    pack = lint_pack(language)
    musts = must_haves(mandatory)
    words = avoid_words(avoid)
    fixed: list[PlacementCopy] = []
    findings: list[LintFinding] = []
    for pc in placements:
        caption = fix(pc.caption, pack)
        tags = [t if t.startswith("#") else f"#{t}" for t in pc.hashtags][: pack.max_hashtags]
        fixed.append(
            pc.model_copy(update={"caption": caption, "hashtags": tags, "alt_text": fix(pc.alt_text, pack)})
        )
        for f in lint_text(caption, pack, avoid=words):
            findings.append(LintFinding(rule=f.rule, detail=f"{pc.placement}: {f.detail}"))
        for f in check_claims(caption, claims) if claims is not None else []:
            findings.append(LintFinding(rule=f.rule, detail=f"{pc.placement}: {f.detail}"))
        if "story" in pc.placement:
            continue  # a story's caption is one line; must-haves go on the feed posts
        whole = caption + " " + " ".join(tags)
        for m in musts:
            if not _has(whole, m) and m.lower() not in whole.lower():
                findings.append(LintFinding(rule="must_have", detail=f"{pc.placement}: missing “{m}”."))
        if len(pc.hashtags) > pack.max_hashtags:
            findings.append(
                LintFinding(
                    rule="hashtags",
                    detail=f"{pc.placement}: {len(pc.hashtags)} hashtags; trimmed to {pack.max_hashtags}.",
                )
            )
    return fixed, findings
