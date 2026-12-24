"""copy.localise and its back-check (ADR-0041): adapt a post into Chinese, Malay or Tamil.

One T1 call adapts the on-picture text and captions; the copy lint for that language runs; one T2
call reads it back into English and lists any fact, number or offer added or missing. If it finds
any, one repair call fixes exactly those and the back-check runs once more. Nothing else loops.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from athena.copywriting.claims import ClaimsRegister
from athena.copywriting.lint import lint_copy
from athena.llm import call_structured, quote_untrusted
from athena.llm.gateway import Meter
from athena.locales import locale
from athena.prompts.registry import get_prompt
from athena.schemas.planning import (
    BackCheck,
    CampaignStrategy,
    Concept,
    FrameText,
    LocalisedCopy,
    LocalisedDraft,
    PostCopy,
)

# One adaptation call plus, at most, one repair call (ADR-0041); checked against the budgets first.
ESTIMATE_USD_MICROS = 60_000


def _source(concept: Concept, copy: PostCopy) -> str:
    frames = "\n".join(
        f"Frame {i + 1}: {f.headline}" + (f" / {f.subline}" if f.subline else "")
        for i, f in enumerate(concept.frames)
    )
    captions = "\n\n".join(
        f"[{p.placement}]\n{p.caption}\nHashtags: {' '.join(p.hashtags)}\nAlt text: {p.alt_text}"
        for p in copy.placements
    )
    return f"On-picture text:\n{frames}\n\nCaptions:\n{captions}"


def _draft_text(d: LocalisedDraft) -> str:
    frames = "\n".join(
        f"Frame {i + 1}: {f.headline}" + (f" / {f.subline}" if f.subline else "")
        for i, f in enumerate(d.frames)
    )
    captions = "\n\n".join(f"[{p.placement}]\n{p.caption}\nAlt text: {p.alt_text}" for p in d.placements)
    return f"On-picture text:\n{frames}\n\nCaptions:\n{captions}"


def localise(
    concept: Concept,
    copy: PostCopy,
    strategy: CampaignStrategy,
    tone: str,
    language: str,
    *,
    client: str,
    meter: Meter,
    call: Callable[..., Any] = call_structured,
    claims: ClaimsRegister | None = None,
) -> LocalisedCopy:
    loc = locale(language)
    source = quote_untrusted(
        f"{_source(concept, copy)}\n\nBrand tone of voice: {tone or '(not given)'}\n"
        f"Must include: {'; '.join(strategy.mandatory) or '(nothing)'}",
        source="the English post",
    )

    def adapt(problems: str = "") -> LocalisedDraft:
        user = source + (
            f"\n\nProblems with the earlier attempt, fix exactly these:\n{problems}" if problems else ""
        )
        return call(
            LocalisedDraft,
            step="copy.localise",
            prompt=get_prompt("copy.localise"),
            system_values={"client": client, "language": loc.label},
            user=user,
            meter=meter,
            max_output_tokens=3000,
        ).value

    def check(d: LocalisedDraft) -> BackCheck:
        return call(
            BackCheck,
            step="copy.backcheck",
            prompt=get_prompt("copy.backcheck"),
            system_values={"client": client, "language": loc.label},
            user=quote_untrusted(
                f"English original:\n{_source(concept, copy)}\n\n{loc.label} version:\n{_draft_text(d)}",
                source="the two versions",
            ),
            meter=meter,
            max_output_tokens=2500,
        ).value

    draft = adapt()
    found = check(draft)
    repaired = False
    if found.added or found.missing:
        problems = "\n".join(
            [*(f"- Added: {a}" for a in found.added), *(f"- Missing: {m}" for m in found.missing)]
        )
        draft = adapt(problems)
        found = check(draft)
        repaired = True
    frames = [FrameText(headline=f.headline, subline=f.subline) for f in draft.frames][: len(concept.frames)]
    while len(frames) < len(concept.frames):  # a frame the model dropped keeps its English text
        f = concept.frames[len(frames)]
        frames.append(FrameText(headline=f.headline, subline=f.subline))
    fixed, findings = lint_copy(
        draft.placements, mandatory=strategy.mandatory, avoid=strategy.avoid, language=language, claims=claims
    )
    return LocalisedCopy(
        concept_id=concept.id,
        language=language,  # type: ignore[arg-type]
        frames=frames,
        placements=fixed,
        back_check=found,
        repaired=repaired,
        lint=findings,
        reviewed_locale=loc.reviewed,
    )
