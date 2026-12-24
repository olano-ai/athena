"""Layout kits (ADR-0040): the client's chosen template families, and variety across a month."""

from __future__ import annotations

import uuid
from collections import Counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.db.tables import Artifact
from athena.renderers.compose import Family, families
from athena.schemas.brand import LayoutKit

MAX_SHARE = 0.4  # no family on more than 40 % of a channel's slots in a month, unless it is the signature


def current_kit(db: Session, workspace_id: uuid.UUID | None) -> tuple[LayoutKit, Artifact | None]:
    if workspace_id is None:
        return LayoutKit(), None
    art = db.scalars(
        select(Artifact)
        .where(Artifact.workspace_id == workspace_id, Artifact.kind == "LayoutKit")
        .order_by(Artifact.created_at.desc())
        .limit(1)
    ).first()
    return (LayoutKit.model_validate(art.body), art) if art else (LayoutKit(), None)


MAX_CSS = 4000
_BLOCKED_CSS = ("@import", "expression(", "javascript:", "behavior:", "-moz-binding", "<", "\\")


def check_css(css: str) -> str | None:
    """Why this override CSS cannot be used, or None. It may only restyle: no imports, no links out,
    no markup. The renderer refuses network requests anyway (ADR-0023); this keeps kits readable."""
    low = css.lower()
    if len(css) > MAX_CSS:
        return f"keep it under {MAX_CSS:,} characters"
    for bad in _BLOCKED_CSS:
        if bad in low:
            return f"{bad!r} is not allowed"
    rest = low
    while "url(" in rest:
        rest = rest.split("url(", 1)[1].lstrip(" '\"")
        if not rest.startswith("data:image/"):
            return "only data:image links are allowed in url()"
    if low.count("{") != low.count("}"):
        return "the braces do not match"
    return None


def kit_css(kit: LayoutKit, family: str) -> str:
    return kit.overrides.get(family, "")


def allowed(kit: LayoutKit) -> dict[str, Family]:
    fams = families()
    out = {n: f for n, f in fams.items() if n not in kit.excluded}
    return out or fams  # a kit that excludes everything falls back to the base library


def default_family(kit: LayoutKit, fmt: str, ok: dict[str, Family]) -> str:
    choice = kit.defaults.get(fmt)
    if choice in ok:
        return str(choice)
    return "bottom-scrim" if "bottom-scrim" in ok else next(iter(ok))


def spread(concepts: list[Any], kit: LayoutKit, max_share: float = MAX_SHARE) -> list[Any]:
    """Move posts off an over-used family, per channel and month (deterministic, ADR-0040)."""
    ok = allowed(kit)
    by_group: dict[tuple[str, str], list[Any]] = {}
    for c in concepts:
        by_group.setdefault((c.channel, c.date[:7]), []).append(c)
    for group in by_group.values():
        if len(group) < 3:
            continue
        limit = max(1, int(len(group) * max_share))
        counts = Counter(c.template_family for c in group)
        for c in group:
            fam = c.template_family
            if fam == kit.signature or counts[fam] <= limit:
                continue
            options = [
                n
                for n, f in ok.items()
                if n != fam and counts[n] < limit and all(r in f.ratios for r in c.ratios)
            ]
            if not options:
                continue
            new = min(options, key=lambda n: (counts[n], n))
            counts[fam] -= 1
            counts[new] += 1
            c.notes.append(
                f"Template changed from {fam} to {new} so no template is used on more than 40% of posts."
            )
            c.template_family = new
    return concepts
