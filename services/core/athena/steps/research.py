"""research.run (ADR-0010): what the market looks like before the creative directions are written.

Three bounded stages, each a fixed shape (ADR-0003):

1. collect: a fixed set of web searches built from the brief and the brand library (no model);
2. explore: one T2 call proposes up to four follow-up searches from what came back, which are run;
3. synthesize: one T1 call writes the ResearchBrief, citing source ids it was given.

At most ten searches in all. Every result becomes a numbered source before any model sees it, and
web content is quoted as data, never instructions (ADR-0023). Findings that cite no source we hold
are dropped and counted. If search is unavailable, the plan carries on without research and says so.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from athena.artifacts import NewArtifact
from athena.llm import call_structured, quote_untrusted, step_meter
from athena.orchestration.steps import StepContext, StepOutput, step
from athena.prompts.registry import get_prompt
from athena.schemas.planning import (
    FollowUp,
    KeywordDemand,
    ResearchBrief,
    ResearchDraft,
    WebSource,
)

MAX_FIRST = 6
MAX_FOLLOW = 4
PER_QUERY = 4
SEARCH_USD_MICROS = 1_000  # about US$0.001 a search with a Parallel key (checked 2026-11-07); free without


def search_client() -> Any:  # a seam for tests
    from athena.tools.parallel import ParallelClient

    return ParallelClient()


TREND_TERMS = 3  # the most searched phrases whose year in Google Trends research reads


def seo_client() -> Any:  # a seam for tests
    from athena.tools.dataforseo import DataForSEOClient

    return DataForSEOClient()


def collect_seo(
    seo: Any, product: str, client: str, meter: Callable[[str, str, float], None], start: int
) -> tuple[list[KeywordDemand], list[WebSource], list[str]]:
    """ADR-0010: what people search for on Google Singapore, what Google shows them and how interest
    moved over the year, from DataForSEO, by code (no model chooses the calls). Google's top results
    and each phrase's year in Google Trends become numbered sources the research can cite; demand is
    kept as data. A failed call is reported, not fatal."""
    from urllib.parse import quote_plus

    from athena.tools.dataforseo import DataForSEOError, trend_note

    today = datetime.now(UTC).date().isoformat()
    demand: list[KeywordDemand] = []
    sources: list[WebSource] = []
    errors: list[str] = []
    seed = product or client  # without a product, how often people search for the client itself
    if seed:
        try:
            demand, cost = seo.keyword_suggestions(seed, limit=10)
            meter("keyword_suggestions", seed, cost)
        except DataForSEOError as exc:
            errors.append(f"search demand: {str(exc)[:160]}")
    query = f"{product} Singapore" if product else f"{client} Singapore"
    try:
        results, cost = seo.serp(query, limit=5)
        meter("serp_organic", query, cost)
        for res in results:
            sources.append(
                WebSource(
                    id=f"S{start + len(sources)}",
                    title=res.title,
                    url=res.url,
                    excerpt=f'Google Singapore result {res.rank} for "{query}". {res.description}'[:1200],
                    query=f"Google: {query}",
                    retrieved_at=today,
                )
            )
    except DataForSEOError as exc:
        errors.append(f"Google results: {str(exc)[:160]}")
    # How interest in the most searched phrases moved over the year (Google Trends), one source each.
    terms = [d.keyword for d in demand if d.monthly_searches][:TREND_TERMS] or ([seed] if seed else [])
    if terms:
        try:
            trends, cost = seo.trends(terms)
            meter("google_trends", ", ".join(terms), cost)
            for tr in trends:
                sources.append(
                    WebSource(
                        id=f"S{start + len(sources)}",
                        title=f'Google Trends in Singapore: "{tr.keyword}", past 12 months'[:300],
                        url=f"https://trends.google.com/trends/explore?geo=SG&q={quote_plus(tr.keyword)}",
                        excerpt=f'"{tr.keyword}": {trend_note(tr.points)}.'[:1200],
                        query=f"Trends: {tr.keyword}"[:200],
                        retrieved_at=today,
                    )
                )
        except DataForSEOError as exc:
            errors.append(f"Google Trends: {str(exc)[:160]}")
    return demand, sources, errors


def _demand_listing(demand: list[KeywordDemand]) -> str:
    return "\n".join(
        f"- {d.keyword}: "
        + (f"{d.monthly_searches} searches a month" if d.monthly_searches is not None else "searches unknown")
        + (f", {d.intent}" if d.intent else "")
        + (f", cost per click US${d.cpc_usd:.2f}" if d.cpc_usd is not None else "")
        for d in demand
    )


def first_queries(client: str, brief: Any, offerings: list[str]) -> list[str]:
    """Deterministic searches from what we know: the client, its products, the offer, the audience."""
    product = (offerings[0] if offerings else "") or (
        brief.products[0].value if getattr(brief, "products", None) else ""
    )
    out = [
        f"{client} Singapore",
        f"{client} reviews",
        f"{product} Singapore" if product else "",
        f"{product} promotion Singapore 2026" if product else "",
        f"{brief.offer.value} Singapore" if getattr(brief, "offer", None) else "",
        f"{brief.audience.value} Singapore trends" if getattr(brief, "audience", None) else "",
    ]
    seen: list[str] = []
    for q in out:
        q = " ".join(q.split())[:120]
        if q and q.lower() not in {s.lower() for s in seen}:
            seen.append(q)
    return seen[:MAX_FIRST]


def run_searches(
    queries: list[str], client: Any, meter: Callable[[str], None], start: int = 1
) -> tuple[list[WebSource], list[str]]:
    """Run searches in parallel; every result becomes a numbered WebSource. Returns sources and errors."""
    today = datetime.now(UTC).date().isoformat()

    def one(q: str) -> tuple[str, list[dict[str, Any]] | Exception]:
        try:
            return q, client.search(q, [q], max_results=PER_QUERY)
        except Exception as exc:  # noqa: BLE001 - a failed search is reported, not fatal
            return q, exc

    sources: list[WebSource] = []
    errors: list[str] = []
    seen: set[str] = set()
    with ThreadPoolExecutor(max_workers=4) as pool:
        for q, res in pool.map(one, queries):
            meter(q)
            if isinstance(res, Exception):
                errors.append(f"{q}: {str(res)[:120]}")
                continue
            for r in res[:PER_QUERY]:
                url = str(r.get("url") or "")
                if not url or url in seen:
                    continue
                seen.add(url)
                excerpt = " ".join(str(x) for x in (r.get("excerpts") or [])[:2])[:1200]
                sources.append(
                    WebSource(
                        id=f"S{start + len(sources)}",
                        title=str(r.get("title") or url)[:300],
                        url=url[:1000],
                        excerpt=excerpt,
                        query=q,
                        retrieved_at=today,
                    )
                )
    return sources, errors


def _listing(sources: list[WebSource]) -> str:
    return "\n\n".join(f"[{s.id}] {s.title} <{s.url}>\n{s.excerpt}" for s in sources)


def verify(draft: ResearchDraft, sources: list[WebSource]) -> tuple[ResearchDraft, int]:
    """Keep only findings that cite at least one source we hold; count what was dropped."""
    ids = {s.id for s in sources}
    dropped = 0

    def keep(items: list[Any]) -> list[Any]:
        nonlocal dropped
        out = []
        for it in items:
            it.source_ids = [i for i in it.source_ids if i in ids]
            if it.source_ids:
                out.append(it)
            else:
                dropped += 1
        return out

    draft.competitors = keep(draft.competitors)
    draft.audience_language = keep(draft.audience_language)
    draft.trends = keep(draft.trends)
    draft.angles = keep(draft.angles)
    return draft, dropped


@step("research.run", on_success="research_ready", timeout_s=600)
def research_step(ctx: StepContext) -> StepOutput:
    from athena.steps.planning import (  # pyright: ignore[reportPrivateUsage]
        _brief,  # pyright: ignore[reportPrivateUsage]
        _client,  # pyright: ignore[reportPrivateUsage]
        _request,  # pyright: ignore[reportPrivateUsage]
        brief_text,
        library_context,
        team_notes,
    )

    req = _request(ctx)
    brief = _brief(ctx, req)
    client = _client(ctx)
    library, _kit = library_context(ctx)
    offerings = [ln[2:].split(" (")[0].split(":")[0] for ln in library.splitlines() if ln.startswith("- ")]
    has_key = True
    try:
        has_key = bool(search_client()._key())  # pyright: ignore[reportPrivateUsage]
    except Exception:  # noqa: BLE001
        has_key = False

    def meter(label: str) -> None:
        ctx.meter(
            call_key=ctx.call_key(f"search:{label}"),
            provider="parallel",
            endpoint="search",
            units=1,
            unit_type="searches",
            # Free server first; only searches that fell back to the paid key cost anything.
            cost_usd_micros=SEARCH_USD_MICROS if has_key and label in getattr(searcher, "paid", ()) else 0,
            funding_source="agency",
        )

    searcher = search_client()
    first = first_queries(client, brief, offerings)
    seo = seo_client()
    use_seo = seo.available()
    tally = ctx.tally(
        len(first) + 2 + (1 if use_seo else 0),
        f"Searching the web: {len(first)} searches on competitors, offers and trends",
    )
    sources, errors = run_searches(first, searcher, meter)
    for q in first:
        tally.tick(q)
    demand: list[KeywordDemand] = []
    if use_seo:
        from athena.tools.dataforseo import PROVIDER, usd_micros

        def seo_meter(endpoint: str, label: str, cost: float) -> None:
            ctx.meter(
                call_key=ctx.call_key(f"seo:{endpoint}:{label}"),
                provider=PROVIDER,
                endpoint=endpoint,
                units=1,
                unit_type="requests",
                cost_usd_micros=usd_micros(cost),  # what DataForSEO says this call cost
                funding_source="agency",
            )

        products: list[Any] = getattr(brief, "products", None) or []
        product = (offerings[0] if offerings else "") or (str(products[0].value) if products else "")
        tally.say("Looking up search demand, Google's top results and Google Trends in Singapore")
        demand, seo_sources, seo_errors = collect_seo(seo, product, client, seo_meter, len(sources) + 1)
        known = {s.url for s in sources}
        sources += [s for s in seo_sources if s.url not in known]
        errors += seo_errors
        trend_count = sum(1 for s in seo_sources if s.query.startswith("Trends: "))
        tally.tick(
            note=f"{len(demand)} search phrases, {len(seo_sources) - trend_count} Google results, "
            f"{trend_count} Google Trends"
        )
    llm_meter = step_meter(ctx)
    material = brief_text(brief) + "\n\nBrand library:\n" + library + team_notes(ctx, "research")
    if sources:
        follow = call_structured(
            FollowUp,
            step="research.gaps",
            prompt=get_prompt("research.gaps"),
            system_values={"client": client},
            user=quote_untrusted(
                material + "\n\nFirst searches found:\n" + "\n".join(f"- {s.title}" for s in sources),
                source="brief, brand library and search titles",
            ),
            meter=llm_meter,
            max_output_tokens=400,
        ).value
        follow_ups = [q for q in follow.queries if q.strip()][:MAX_FOLLOW]
        tally.tick()
        tally.say(
            f"{len(sources)} sources so far; {len(follow_ups)} follow-up searches",
            total=len(first) + len(follow_ups) + 2,
        )
        more, more_errors = run_searches(follow_ups, searcher, meter, start=len(sources) + 1)
        for q in follow_ups:
            tally.tick(q)
        known = {s.url for s in sources}
        sources += [s for s in more if s.url not in known]
        errors += more_errors
    if not sources:
        brief_out = ResearchBrief(
            market_snapshot="No research this time: web search was not available.",
            degraded="; ".join(errors)[:500] or "No search results.",
        )
        return StepOutput(
            [NewArtifact(kind="ResearchBrief", body=brief_out.model_dump(mode="json"))],
            event="research_degraded",
        )
    tally.say(f"Reading {len(sources)} sources and writing the research brief")
    draft = call_structured(
        ResearchDraft,
        step="research.synthesize",
        prompt=get_prompt("research.synthesize"),
        system_values={"client": client},
        user=quote_untrusted(
            material
            + (
                "\n\nSearch demand on Google Singapore (DataForSEO, monthly):\n" + _demand_listing(demand)
                if demand
                else ""
            )
            + "\n\nSources:\n"
            + _listing(sources),
            source="brief, library, search demand and web sources",
        ),
        meter=llm_meter,
        max_output_tokens=4000,
    ).value
    tally.tick(note=f"Read {len(sources)} sources")
    draft, dropped = verify(draft, sources)
    out = ResearchBrief(
        **draft.model_dump(),
        sources=sources,
        search_demand=demand,
        dropped=dropped,
        degraded=("Some searches failed: " + "; ".join(errors))[:500] if errors else None,
    )
    return StepOutput([NewArtifact(kind="ResearchBrief", body=out.model_dump(mode="json"))])
