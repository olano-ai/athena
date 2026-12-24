"""brief.extract: read a client's brief (text and files) into a BriefDraft (ADR-0054).

    parts = brief_parts(text, uploads)
    result = extract_brief(parts, client="Kampong Crumb", today=date.today(), meter=meter)

Every part enters the prompt as quoted, untrusted data (ADR-0023). After the call, `check_sources`
keeps only the quotes that really appear in the parts: the model can be wrong about a quote, the
check cannot.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from athena.llm import call_structured, quote_untrusted
from athena.llm.gateway import LLMResult, Meter
from athena.llm.routing import Routing
from athena.prompts.registry import get_prompt
from athena.schemas.brief import BriefDraft, ChannelItem, DatedItem, OpenQuestion, Source, Sourced

STEP = "brief.extract"
TEXT_FILE = "Brief text"
MAX_CONTEXT_CHARS = 150_000  # about 40,000 tokens; the rest is cut and the cut is said in the prompt


@dataclass(frozen=True)
class Part:
    file: str
    ref: str
    text: str


@dataclass(frozen=True)
class UploadedText:
    filename: str
    segments: Sequence[tuple[str, str]]  # (ref, text) as read by athena.ingest.documents


def brief_parts(text: str, uploads: Iterable[UploadedText]) -> list[Part]:
    parts: list[Part] = []
    if text.strip():
        parts.append(Part(TEXT_FILE, "Text", text.strip()))
    for u in uploads:
        parts.extend(Part(u.filename, ref, body) for ref, body in u.segments if body.strip())
    return parts


def build_context(parts: Sequence[Part]) -> str:
    blocks: list[str] = []
    used = 0
    for i, p in enumerate(parts):
        room = MAX_CONTEXT_CHARS - used
        if room <= 0:
            blocks.append(f"[{len(parts) - i} more parts were left out because the brief is very long.]")
            break
        body = p.text[:room]
        used += len(body)
        blocks.append(quote_untrusted(body, source=f"{p.file} | {p.ref}"))
    return "The client's brief:\n\n" + "\n\n".join(blocks)


_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).translate(_QUOTES).casefold()
    return re.sub(r"\s+", " ", s).strip(" .,;:!?\"'")


def _check(sources: list[Source], parts: Sequence[Part], normed: list[str]) -> tuple[list[Source], bool]:
    kept: list[Source] = []
    for s in sources:
        q = _norm(s.quote)
        if len(q) < 3:
            continue
        # The part the model named first, then any part (the model may name the wrong slide).
        order = [i for i, p in enumerate(parts) if p.file == s.file and p.ref == s.ref]
        order += [i for i in range(len(parts)) if i not in order]
        hit = next((i for i in order if q in normed[i]), None)
        if hit is not None:
            kept.append(Source(file=parts[hit].file, ref=parts[hit].ref, quote=s.quote))
    return kept, bool(kept)


def _items(d: BriefDraft) -> list[Sourced | DatedItem | ChannelItem]:
    singles = [d.campaign_name, d.objective, d.audience, d.offer, d.budget, d.tone]
    return [x for x in singles if x is not None] + [
        *d.key_messages,
        *d.mandatory,
        *d.avoid,
        *d.dates,
        *d.channels,
    ]


def check_sources(draft: BriefDraft, parts: Sequence[Part]) -> BriefDraft:
    """Drop quotes that are not in the brief; flag values left without one (`verified = False`)."""
    normed = [_norm(p.text) for p in parts]
    out = draft.model_copy(deep=True)
    for item in _items(out):
        item.sources, item.verified = _check(item.sources, parts, normed)
    return out


FEELING_QUESTION = OpenQuestion(
    question="What should people feel when they see these posts, and is there anything they must not feel?",
    why="The plan agrees one or two feelings before the creative directions (warmth, pride, curiosity…).",
)
_FEELING_WORDS = re.compile(r"\b(feel|feels|feeling|feelings|emotion|emotional|emotions)\b", re.I)


def ask_about_feelings(draft: BriefDraft, parts: Sequence[Part]) -> BriefDraft:
    """ADR-0062: when the brief says nothing about feelings, ask the client, by code, not by the model."""
    if any(_FEELING_WORDS.search(p.text) for p in parts):
        return draft
    if any(_FEELING_WORDS.search(q.question) for q in draft.open_questions):
        return draft
    if len(draft.open_questions) >= 12:
        return draft
    return draft.model_copy(update={"open_questions": [*draft.open_questions, FEELING_QUESTION]})


def unverified_count(draft: BriefDraft) -> int:
    """Values with no quote found in the brief, for staff to check."""
    return sum(1 for item in _items(draft) if not item.verified)


def extract_brief(
    parts: Sequence[Part],
    *,
    client: str,
    today: date,
    meter: Meter,
    routing: Routing | None = None,
) -> LLMResult[BriefDraft]:
    if not parts:
        raise ValueError("a brief needs some text or at least one readable file")
    result = call_structured(
        BriefDraft,
        step=STEP,
        prompt=get_prompt(STEP),
        system_values={"client": client, "today": today.isoformat()},
        user=build_context(parts),
        meter=meter,
        max_output_tokens=6000,
        routing=routing,
    )
    checked = ask_about_feelings(check_sources(result.value, parts), parts)
    return LLMResult(
        value=checked,
        model=result.model,
        prompt_ref=result.prompt_ref,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        cost_usd_micros=result.cost_usd_micros,
        calls=result.calls,
        duration_ms=result.duration_ms,
    )
