"""Graders for eval suites (ADR-0011). Each returns a Grade; a case passes when all its grades pass."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Grade:
    name: str
    passed: bool
    score: float
    detail: str = ""


def fields_present(output: dict[str, Any], fields: Iterable[str]) -> Grade:
    wanted = list(fields)
    missing = [f for f in wanted if output.get(f) in (None, "", [], {})]
    score = 1 - len(missing) / len(wanted) if wanted else 1.0
    return Grade("fields_present", not missing, score, f"missing: {', '.join(missing)}" if missing else "")


def exact_match(output: dict[str, Any], expected: dict[str, Any]) -> Grade:
    wrong = [k for k, v in expected.items() if output.get(k) != v]
    score = 1 - len(wrong) / len(expected) if expected else 1.0
    return Grade("exact_match", not wrong, score, f"different: {', '.join(wrong)}" if wrong else "")


def quotes_verbatim(quotes: Iterable[str], source: str) -> Grade:
    """Every quoted span must appear in the source text (ADR-0009: no invented quotes)."""
    qs = list(quotes)
    norm = " ".join(source.split()).casefold()
    invented = [q for q in qs if " ".join(q.split()).casefold() not in norm]
    score = 1 - len(invented) / len(qs) if qs else 1.0
    return Grade("quotes_verbatim", not invented, score, f"not in source: {invented}" if invented else "")


# --- colour distance (roadmap Phase 1 exit criteria: primary and secondary within ΔE2000 ≤ 5) ---


def _lab(hex_: str) -> tuple[float, float, float]:
    """sRGB hex to CIELAB (D65)."""
    import math

    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(int(hex_.lstrip("#")[i : i + 2], 16) / 255) for i in (0, 2, 4))
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

    def f(t: float) -> float:
        return math.cbrt(t) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116

    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def delta_e2000(lab1: tuple[float, float, float], lab2: tuple[float, float, float]) -> float:
    """CIEDE2000 colour difference (Sharma, Wu and Dalal, 2005)."""
    import math

    l1, a1, b1 = lab1
    l2, a2, b2 = lab2
    c1, c2 = math.hypot(a1, b1), math.hypot(a2, b2)
    cbar7 = ((c1 + c2) / 2) ** 7
    g = 0.5 * (1 - math.sqrt(cbar7 / (cbar7 + 25**7)))
    a1p, a2p = (1 + g) * a1, (1 + g) * a2
    c1p, c2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1p = math.degrees(math.atan2(b1, a1p)) % 360 if c1p else 0.0
    h2p = math.degrees(math.atan2(b2, a2p)) % 360 if c2p else 0.0
    dlp, dcp = l2 - l1, c2p - c1p
    if c1p * c2p == 0:
        dhp = 0.0
    elif abs(h2p - h1p) <= 180:
        dhp = h2p - h1p
    else:
        dhp = h2p - h1p - 360 if h2p > h1p else h2p - h1p + 360
    dHp = 2 * math.sqrt(c1p * c2p) * math.sin(math.radians(dhp / 2))
    lbp, cbp = (l1 + l2) / 2, (c1p + c2p) / 2
    if c1p * c2p == 0:
        hbp = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hbp = (h1p + h2p) / 2
    else:
        hbp = (h1p + h2p + 360) / 2 if h1p + h2p < 360 else (h1p + h2p - 360) / 2
    t = (
        1
        - 0.17 * math.cos(math.radians(hbp - 30))
        + 0.24 * math.cos(math.radians(2 * hbp))
        + 0.32 * math.cos(math.radians(3 * hbp + 6))
        - 0.20 * math.cos(math.radians(4 * hbp - 63))
    )
    sl = 1 + 0.015 * (lbp - 50) ** 2 / math.sqrt(20 + (lbp - 50) ** 2)
    sc = 1 + 0.045 * cbp
    sh = 1 + 0.015 * cbp * t
    rt = (
        -2
        * math.sqrt(cbp**7 / (cbp**7 + 25**7))
        * math.sin(math.radians(60 * math.exp(-(((hbp - 275) / 25) ** 2))))
    )
    return math.sqrt((dlp / sl) ** 2 + (dcp / sc) ** 2 + (dHp / sh) ** 2 + rt * (dcp / sc) * (dHp / sh))


def colour_close(found: str | None, label: str, *, name: str, limit: float = 5.0) -> Grade:
    if not found:
        return Grade(name, False, 0.0, "no colour chosen")
    de = delta_e2000(_lab(found), _lab(label))
    return Grade(name, de <= limit, max(0.0, 1 - de / (limit * 4)), f"{found} vs {label}: ΔE2000 {de:.1f}")


NEUTRAL_CHROMA = 12.0  # CIELAB chroma below this reads as white, cream, grey or black
NEUTRAL_ROLES = ("neutral", "background", "text")


def is_neutral(hex_: str) -> bool:
    _l, a, b = _lab(hex_)
    return (a * a + b * b) ** 0.5 < NEUTRAL_CHROMA


def colour_in_role(palette: dict[str, list[str]], role: str, label: str, *, name: str) -> Grade:
    """A labelled brand colour against the palette (ADR-0011; the rule recommended on 2026-11-08).

    A coloured label must be the colour in its own role. A neutral label (white, cream, near-black)
    counts when the kit keeps it as that role or as a neutral, background or text colour: Athena
    keeps neutrals in their own roles rather than as the brand's main or second colour.
    """
    own = palette.get(role, [])
    pool = own if not is_neutral(label) else own + [h for r in NEUTRAL_ROLES for h in palette.get(r, [])]
    if not pool:
        return Grade(name, False, 0.0, f"no {role} colour chosen; label {label}")
    best = min(pool, key=lambda h: delta_e2000(_lab(h), _lab(label)))
    grade = colour_close(best, label, name=name)
    where = role if best in own else "a neutral role"
    return Grade(grade.name, grade.passed, grade.score, f"{grade.detail} (as {where})")


def font_name(family: str) -> str:
    """A font family as people say it: no quotes, no web-font file suffixes like -v2 or -regular."""
    import re

    f = family.strip().strip("'\"").lower()
    f = re.sub(r"[-_ ]v\d+$", "", f)
    f = re.sub(r"[-_ ](regular|normal|book|webfont)$", "", f)
    return f.replace("_", " ").strip()


# Caption limits per placement: (max characters, max hashtags or None).
# Platform limits checked 2026-12-25; keep in this one place so they are easy to update.
CAPTION_LIMITS = {
    "instagram_feed": (2200, 30),
    "instagram_reel": (2200, 30),
    "facebook": (63206, None),
    "x": (280, None),
    "linkedin": (3000, None),
    "tiktok": (2200, None),
    "youtube_shorts": (5000, None),
}


def caption_length(caption: str, placement: str, *, name: str = "caption_length") -> Grade:
    """Caption fits the placement's character and hashtag limits."""
    limits = CAPTION_LIMITS.get(placement)
    if limits is None:
        return Grade(name, False, 0.0, f"unknown placement {placement!r}")
    max_chars, max_hashtags = limits
    chars = len(caption)
    hashtags = caption.count("#")
    problems = []
    if chars > max_chars:
        problems.append(f"{chars} chars over {max_chars} limit")
    if max_hashtags is not None and hashtags > max_hashtags:
        problems.append(f"{hashtags} hashtags over {max_hashtags} limit")
    if problems:
        return Grade(name, False, 0.0, f"{placement}: " + "; ".join(problems))
    return Grade(name, True, 1.0, f"{placement}: {chars}/{max_chars} chars, {hashtags} hashtags")
