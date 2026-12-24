"""Suggest a client's competitors from a few web searches (ADR-0071).

Searches run on Parallel (free server first, ADR-0057), one typed call proposes competitors with
their website and Instagram handle where a result shows them, and every suggestion must cite a
result; ones that cite none, or are already on the list, are dropped. Staff choose which to add.
Search results are untrusted input (ADR-0023).
"""

from __future__ import annotations

import hashlib
import uuid

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.api.llm_help import with_llm
from athena.db.tables import Artifact, Workspace
from athena.llm import call_structured, quote_untrusted
from athena.metering.ledger import Usage, capture
from athena.prompts.registry import get_prompt
from athena.schemas.brand import CompetitorSet, CompetitorSuggestionsDraft
from athena.steps import research
from athena.steps.social import handle_of

ESTIMATE_USD_MICROS = 30_000  # a few searches and one mid-tier call


class SuggestedCompetitor(BaseModel):
    name: str
    website: str | None = None
    instagram: str | None = None
    why: str = ""
    sources: list[str] = Field(default_factory=list[str], description="The search results it rests on.")


class CompetitorSuggestions(BaseModel):
    suggestions: list[SuggestedCompetitor] = Field(default_factory=list[SuggestedCompetitor])
    searched: list[str] = Field(default_factory=list[str])
    dropped: int = Field(
        default=0, description="Suggestions that cited no search result, or were already listed."
    )
    errors: list[str] = Field(default_factory=list[str])


def queries(ws: Workspace, offerings: list[str]) -> list[str]:
    out = [f"{ws.name} competitors Singapore"]
    for o in offerings[:2]:
        out += [f"best {o} Singapore", f"{o} brands Singapore Instagram"]
    return out[:5]


def _latest_body(db: Session, ws_id: uuid.UUID, kind: str) -> list[dict[str, object]]:
    rows = db.scalars(
        select(Artifact)
        .where(Artifact.workspace_id == ws_id, Artifact.kind == kind)
        .order_by(Artifact.created_at.desc())
    ).all()
    return [dict(r.body) for r in rows]


def _norm(s: str | None) -> str:
    return (
        (s or "").lower().removeprefix("https://").removeprefix("http://").removeprefix("www.").strip("/@ ")
    )


def suggest(db: Session, ws: Workspace) -> CompetitorSuggestions:
    offerings = list(dict.fromkeys(str(b.get("name") or "") for b in _latest_body(db, ws.id, "OfferingKit")))
    offerings = [o for o in offerings if o]
    listed = _latest_body(db, ws.id, "CompetitorSet")
    have = CompetitorSet.model_validate(listed[0]).competitors if listed else []
    known = {_norm(x) for c in have for x in (c.name, c.website, c.handle) if x} | {
        _norm(ws.name),
        _norm(ws.website_url),
    }
    asked = queries(ws, offerings)
    searcher = research.search_client()
    try:
        paid = bool(searcher._key())  # pyright: ignore[reportPrivateUsage]
    except Exception:  # noqa: BLE001
        paid = False
    key = f"competitor.suggest:{uuid.uuid4()}"
    tenant, ws_id = ws.tenant_id, ws.id

    def meter(label: str) -> None:
        with_paid = paid and label in getattr(searcher, "paid", ())
        from athena.db.engine import get_sessionmaker

        with get_sessionmaker().begin() as s:
            capture(
                s,
                Usage(
                    idempotency_key=hashlib.sha256(f"{key}|{label}".encode()).hexdigest(),
                    tenant_id=tenant,
                    workspace_id=ws_id,
                    provider="parallel",
                    endpoint="search",
                    units=1,
                    unit_type="searches",
                    cost_usd_micros=research.SEARCH_USD_MICROS if with_paid else 0,
                    funding_source="agency",
                ),
            )

    sources, errors = research.run_searches(asked, searcher, meter)
    out = CompetitorSuggestions(searched=asked, errors=errors)
    if not sources:
        return out
    by_id = {s.id: s for s in sources}
    listing = "\n\n".join(f"[{s.id}] {s.title}\n{s.url}\n{s.excerpt}" for s in sources)
    about = f"Client: {ws.name}" + (f" ({ws.website_url})" if ws.website_url else "")
    about += f"\nWhat it offers: {', '.join(offerings) or 'see its website'}"
    draft = with_llm(
        db,
        ws,
        ESTIMATE_USD_MICROS,
        lambda m: (
            call_structured(
                CompetitorSuggestionsDraft,
                step="competitor.suggest",
                prompt=get_prompt("competitor.suggest"),
                system_values={"client": ws.name},
                user=f"{about}\n\n" + quote_untrusted(listing, source="web search results"),
                meter=m,
                max_output_tokens=1500,
            ).value
        ),
        what="suggest competitors",
    )
    for c in draft.competitors:
        cited = [by_id[i].url for i in c.sources if i in by_id]
        names = {_norm(c.name), _norm(c.website), _norm(c.instagram)} - {""}
        if not cited or names & known:
            out.dropped += 1
            continue
        known |= names
        out.suggestions.append(
            SuggestedCompetitor(
                name=c.name,
                website=c.website,
                instagram=handle_of("instagram", c.instagram) if c.instagram else None,
                why=c.why,
                sources=cited,
            )
        )
    return out
