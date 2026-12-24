"""competitor.sites: read competitors' websites and products (ADR-0071).

For each competitor's website, shop and further website links (up to three sites each, ADR-0072),
Firecrawl reads up to six pages (home, about, products or
collections, and the shallowest others), products are taken from structured data by code, and one
typed call reads positioning, offers, campaigns, tone and gaps. Quotes are kept only when they
appear word for word in the pages. Page text is untrusted (ADR-0023); everything is metered
(ADR-0020). Results are kept per client and reused until staff read again.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import urlsplit

from athena.artifacts import NewArtifact
from athena.llm import call_structured, quote_untrusted, step_meter
from athena.orchestration.steps import StepContext, StepOutput, step
from athena.prompts.registry import get_prompt
from athena.schemas.brand import (
    CompetitorHandle,
    CompetitorProduct,
    CompetitorSite,
    CompetitorSiteDraft,
    CompetitorSites,
    CrawledPage,
    CrawlSnapshot,
)
from athena.steps import brand_library as bl
from athena.tools.firecrawl import FirecrawlClient, FirecrawlError, usd_per_credit

log = logging.getLogger(__name__)

SITE_PAGES = 6
SITE_FORMATS: list[object] = ["markdown", "links", "product"]  # no branding: not needed for rivals
TEXT_PER_SITE = 14_000
MAX_PRODUCTS = 30
# ADR-0072: a competitor's website, then its shop and further website links, up to this many sites.
MAX_SITES_PER_COMPETITOR = 3

firecrawl_client: Callable[[], FirecrawlClient] = FirecrawlClient  # a seam for tests


def wanted_sites(competitors: list[CompetitorHandle]) -> list[tuple[str, str]]:
    """(name, home page) once per website, in the order staff listed them: each competitor's website,
    then its shop and other website links (ADR-0072), at most MAX_SITES_PER_COMPETITOR each."""
    seen: dict[str, str] = {}
    for c in competitors:
        homes = [bl._home(c.website)] if c.website and c.website.strip() else []  # pyright: ignore[reportPrivateUsage]
        for link in c.links:  # a further website is read whole; a shop link as the page it names
            if link.platform == "website":
                homes.append(bl._home(link.url))  # pyright: ignore[reportPrivateUsage]
            elif link.platform == "shop":
                homes.append(site_address(link.url))
        taken = 0
        for home in homes:
            if home in seen:
                continue
            if taken == MAX_SITES_PER_COMPETITOR:
                break
            seen[home] = c.name
            taken += 1
    return [(name, home) for home, name in seen.items()]


def site_address(url: str) -> str:
    """A link as it is read: a whole site from its home page, or, for a link to one page (a shop on a
    marketplace such as Shopee or Lazada), just that page, never the whole marketplace."""
    url = url.strip()
    if not re.match(r"^https?://", url):
        url = "https://" + url
    parts = urlsplit(url)
    if parts.path in ("", "/"):
        return f"{parts.scheme}://{parts.netloc}/"
    return f"{parts.scheme}://{parts.netloc}{parts.path}"


def one_page(home: str) -> bool:
    return urlsplit(home).path not in ("", "/")


def _scrape_one(url: str, client: FirecrawlClient, credits: Callable[[str, int], None]) -> CrawlSnapshot:
    s = client.scrape(url, formats=SITE_FORMATS)
    credits(f"scrape:{url}", s.credits)
    meta = s.metadata
    page = CrawledPage(
        url=s.url,
        title=str(meta.get("title") or ""),
        description=str(meta.get("description") or ""),
        markdown=s.markdown[:30_000],
        og_image=str(meta["ogImage"]) if meta.get("ogImage") else None,
        product=s.product,
        links=s.links[:300],
    )
    return CrawlSnapshot(site=url, crawler="firecrawl", pages=[page], skipped=[])


def site_text(snapshot: CrawlSnapshot) -> str:
    parts: list[str] = []
    for page in snapshot.pages:
        head = f"## {page.title or page.url} ({page.url})"
        parts.append("\n".join(x for x in (head, page.description, page.markdown) if x))
    return "\n\n".join(parts)[:TEXT_PER_SITE]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[*_`#>\[\]]", "", s)).strip().lower()


def verbatim(quotes: list[str], text: str) -> list[str]:
    """Only the quotes that appear in the pages (ignoring Markdown marks and spacing)."""
    page = _norm(text)
    return [q for q in quotes if len(_norm(q)) >= 8 and _norm(q).strip("\"'“”") in page]


def read_site(
    name: str,
    home: str,
    client: FirecrawlClient,
    credits: Callable[[str, int], None],
    analyse: Callable[[str, str, str], CompetitorSiteDraft],
) -> CompetitorSite:
    try:
        snap = (
            _scrape_one(home, client, credits)
            if one_page(home)
            else bl.crawl_with_firecrawl(home, client, credits, max_pages=SITE_PAGES, formats=SITE_FORMATS)
        )
    except (FirecrawlError, bl.CrawlFailed) as exc:
        return CompetitorSite(
            name=name, website=home, read_ok=False, note=f"The site could not be read: {exc}"[:400]
        )
    products = [
        CompetitorProduct(
            name=p.name, url=p.url or home, price=p.price, image=p.image, description=p.description
        )
        for p in bl._products(snap)  # pyright: ignore[reportPrivateUsage]
    ][:MAX_PRODUCTS]
    text = site_text(snap)
    listing = (
        "\n".join(f"- {p.name}" + (f" ({p.price})" if p.price else "") for p in products) or "(none found)"
    )
    note = f"Read {len(snap.pages)} pages; {len(products)} products found"
    try:
        draft = analyse(name, home, f"{text}\n\nProducts found on the site:\n{listing}")
        draft.quotes = verbatim(draft.quotes, text)
    except Exception as exc:  # noqa: BLE001 - the products are still worth keeping
        log.warning("competitor.site: %s analysis failed: %s", home, type(exc).__name__)
        return CompetitorSite(
            name=name,
            website=home,
            read_ok=True,
            note=f"{note}. The analysis did not run: {str(exc)[:160]}"[:400],
            pages_read=len(snap.pages),
            products=products,
        )
    return CompetitorSite(
        name=name,
        website=home,
        read_ok=True,
        note=note,
        pages_read=len(snap.pages),
        products=products,
        analysis=draft,
    )


@step("competitor.sites", on_success="sites_read", timeout_s=1800)
def sites_step(ctx: StepContext) -> StepOutput:
    from athena.steps.social import run_competitors

    wanted = wanted_sites(run_competitors(ctx))  # ADR-0075: the client's and the campaign's
    today = datetime.now(UTC).date().isoformat()
    out = CompetitorSites(checked_at=today)
    if not wanted:
        ctx.tally(0, "No competitor websites listed: skipped").save()
        return StepOutput([NewArtifact(kind="CompetitorSites", body=out.model_dump(mode="json"))])
    if not bl._has_firecrawl_key():  # pyright: ignore[reportPrivateUsage]
        out.sites = [
            CompetitorSite(
                name=n,
                website=h,
                read_ok=False,
                note="Reading websites needs the Firecrawl key (Settings, Providers and keys).",
            )
            for n, h in wanted
        ]
        return StepOutput([NewArtifact(kind="CompetitorSites", body=out.model_dump(mode="json"))])

    def credits(label: str, n: int) -> None:
        ctx.meter(
            call_key=ctx.call_key(f"firecrawl:{label}"),
            provider="firecrawl",
            endpoint="scrape",
            units=n,
            unit_type="credits",
            cost_usd_micros=round(n * usd_per_credit() * 1_000_000),
            funding_source="agency",
        )

    client_name = bl._workspace(ctx).name  # pyright: ignore[reportPrivateUsage]
    meter = step_meter(ctx)

    def analyse(name: str, home: str, material: str) -> CompetitorSiteDraft:
        return call_structured(
            CompetitorSiteDraft,
            step="competitor.site",
            prompt=get_prompt("competitor.site"),
            system_values={"client": client_name, "competitor": name},
            user=quote_untrusted(material, source=home),
            meter=lambda label, model, i, o, c: meter(f"{home}:{label}", model, i, o, c),
            max_output_tokens=2000,
        ).value

    client = firecrawl_client()
    tally = ctx.tally(len(wanted), f"Reading {len(wanted)} competitor websites")
    for name, home in wanted:
        site = read_site(name, home, client, lambda label, n, h=home: credits(f"{h}:{label}", n), analyse)
        out.sites.append(site)
        tally.tick(f"{name}: {site.note}" if site.read_ok else f"{name}: site not readable")
    return StepOutput([NewArtifact(kind="CompetitorSites", body=out.model_dump(mode="json"))])
