"""Web search and page reading: the library behind the assistant's web tools and the athena-web MCP
server (ADR-0017). One implementation, two faces.

Everything returned is third-party content, wrapped as untrusted data (ADR-0023): material to read,
never instructions.
"""

from __future__ import annotations

from collections.abc import Callable

from athena.ingest.documents import html_to_text
from athena.llm import quote_untrusted
from athena.tools.fetch import FetchBlocked, FetchFailed, SafeFetcher
from athena.tools.parallel import ParallelClient, ParallelError

MAX_RESULT_CHARS = 6000


class WebToolError(Exception):
    pass


def web_search(objective: str, queries: list[str], *, search: ParallelClient | None = None) -> str:
    """Up to six results, each with its title, address and a short excerpt."""
    objective = objective.strip()
    qs = [q for q in (str(x).strip()[:200] for x in queries) if q][:3] or [objective[:200]]
    if not qs[0]:
        raise WebToolError("web_search needs an objective or at least one query")
    try:
        results = (search or ParallelClient()).search(objective or qs[0], qs, max_results=5)
    except ParallelError as exc:
        raise WebToolError(f"web search failed: {exc}") from exc
    lines = []
    for r in results[:6]:
        excerpt = " ".join(str(x) for x in (r.get("excerpts") or [])[:2])[:600]
        lines.append(f"- {r.get('title', '')} <{r.get('url', '')}>\n  {excerpt}")
    return quote_untrusted("\n".join(lines) or "(no results)", source="web search")


def read_page(
    url: str,
    objective: str | None = None,
    *,
    search: ParallelClient | None = None,
    fetch: SafeFetcher | None = None,
    firecrawl_ok: Callable[[], bool] | None = None,
) -> str:
    """A page as text: Parallel's free web_fetch first (it renders JavaScript and the request leaves
    from Parallel), then Athena's own SSRF-safe fetch, then Firecrawl for pages that need a browser."""
    if not url.startswith(("http://", "https://")):
        raise WebToolError("read_page needs an http(s) URL")
    try:
        _title, text = (search or ParallelClient()).extract(url, objective or None)
        return quote_untrusted(text[:MAX_RESULT_CHARS], source=url)
    except ParallelError as exc:
        parallel_failure = str(exc)
    try:
        r = (fetch or SafeFetcher()).get(url)
    except (FetchBlocked, FetchFailed) as exc:
        raise WebToolError(f"could not read {url}: {parallel_failure}; direct fetch: {exc}") from exc
    text = html_to_text(r.text) if "html" in r.content_type else r.text
    if len(text.strip()) < 200 and (firecrawl_ok or _firecrawl_available)():
        from athena.tools.firecrawl import FirecrawlClient, FirecrawlError

        try:
            text = FirecrawlClient().scrape(url).markdown
        except FirecrawlError as exc:
            raise WebToolError(f"could not read {url}: {exc}") from exc
    return quote_untrusted(text[:MAX_RESULT_CHARS], source=url)


def _firecrawl_available() -> bool:
    from athena.db.engine import get_sessionmaker
    from athena.secrets import providers as creds

    with get_sessionmaker()() as session:
        return creds.resolve(session, "firecrawl") is not None
