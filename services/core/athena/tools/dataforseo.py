"""DataForSEO (ADR-0017, ADR-0010): search demand and Google results for Singapore.

Two curated calls, both live (no task queue):

- ``keyword_suggestions``: phrases that contain a seed, with Google's monthly searches, cost per
  click, competition and search intent (DataForSEO Labs);
- ``serp``: Google Singapore's organic results for a query, in order;
- ``trends``: Google Trends interest in Singapore, week by week over the past 12 months, for up to
  five phrases at once (Keywords Data).

The login and password come from Settings (pasted as LOGIN:PASSWORD) or App Platform's
ATHENA_DATAFORSEO_LOGIN and ATHENA_DATAFORSEO_PASSWORD; they are never logged or put in a prompt
(ADR-0028). Each reply states its own cost in USD, which the caller meters (ADR-0020). Endpoint paths
live in config/providers.yaml (CLAUDE.md rule 10). Results are third-party data: titles and
descriptions from Google go into prompts only as quoted, untrusted material (ADR-0023).
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel

from athena.db.engine import get_sessionmaker
from athena.schemas.planning import KeywordDemand
from athena.secrets import providers as creds

PROVIDER = "dataforseo"
SINGAPORE = 2702  # DataForSEO's location code for Singapore
LANGUAGE = "en"


class DataForSEOError(Exception):
    pass


class SerpResult(BaseModel):
    """One organic Google result, as Google showed it."""

    rank: int
    title: str
    url: str
    domain: str
    description: str = ""


@dataclass(frozen=True)
class Trend:
    """How interest in one phrase moved: (week starting, interest 0-100 against the busiest week)."""

    keyword: str
    points: list[tuple[str, int]]


# DataForSEO's own codes (its docs, "Errors", checked 2026-11-12), said in plain words for staff.
_REASONS = {
    40100: "DataForSEO did not accept the login and password: check them in Settings, Providers",
    40101: "DataForSEO did not accept the login and password: check them in Settings, Providers",
    40200: "the DataForSEO balance has run out: top it up in the DataForSEO dashboard",
    40210: "the DataForSEO balance has run out: top it up in the DataForSEO dashboard",
    40202: "DataForSEO is rate-limiting this account; try again in a minute",
}


def _reason(code: int, message: str) -> str:
    return _REASONS.get(code) or f"DataForSEO answered {code}: {' '.join(str(message).split())[:160]}"


@dataclass
class DataForSEOClient:
    transport: httpx.BaseTransport | None = None
    timeout_s: float = 60.0
    credentials: str | None = None  # a test seam; otherwise read at call time

    def _login(self) -> str | None:
        if self.credentials is not None:
            return self.credentials or None
        with get_sessionmaker()() as session:
            resolved = creds.resolve(session, PROVIDER)
        return resolved.value.get_secret_value() if resolved else None

    def available(self) -> bool:
        """Whether a login is set; nothing is called."""
        try:
            value = self._login()
        except Exception:  # noqa: BLE001 - no database or no master key: treat as not set
            return False
        return bool(value and ":" in value)

    def _post(self, endpoint: str, task: dict[str, Any]) -> tuple[dict[str, Any], float]:
        """One live task; returns its first result and what DataForSEO charged, in USD."""
        login = self._login()
        if not login or ":" not in login:
            raise DataForSEOError(
                "no DataForSEO login is set: add it in Settings, Providers as LOGIN:PASSWORD"
            )
        info = creds.provider_catalogue()[PROVIDER]
        url = info.endpoints["base"] + info.endpoints[endpoint]
        auth = base64.b64encode(login.encode()).decode()
        try:
            with httpx.Client(transport=self.transport, timeout=self.timeout_s) as http:
                r = http.post(url, headers={"Authorization": f"Basic {auth}"}, json=[task])
        except httpx.HTTPError as exc:
            raise DataForSEOError(f"DataForSEO could not be reached ({type(exc).__name__})") from exc
        try:
            body = r.json()
        except ValueError as exc:
            raise DataForSEOError(f"DataForSEO answered {r.status_code} with an unreadable reply") from exc
        top = int(body.get("status_code") or r.status_code)
        if top != 20000:
            raise DataForSEOError(_reason(top, body.get("status_message", "")))
        tasks = body.get("tasks") or [{}]
        t = tasks[0]
        code = int(t.get("status_code") or 0)
        cost = float(t.get("cost") or body.get("cost") or 0.0)
        if code != 20000:
            raise DataForSEOError(_reason(code, t.get("status_message", "")))
        result = (t.get("result") or [None])[0] or {}
        return result, cost

    def keyword_suggestions(self, seed: str, limit: int = 10) -> tuple[list[KeywordDemand], float]:
        """Up to ``limit`` phrases containing ``seed``, most searched first."""
        seed = " ".join(seed.split())[:80]
        if not seed:
            return [], 0.0
        result, cost = self._post(
            "keyword_suggestions",
            {
                "keyword": seed,
                "location_code": SINGAPORE,
                "language_code": LANGUAGE,
                "limit": max(1, min(limit, 50)),
                "order_by": ["keyword_info.search_volume,desc"],
            },
        )
        out: list[KeywordDemand] = []
        for item in result.get("items") or []:
            info = item.get("keyword_info") or {}
            out.append(
                KeywordDemand(
                    keyword=str(item.get("keyword") or "")[:120],
                    seed=seed,
                    monthly_searches=info.get("search_volume"),
                    cpc_usd=info.get("cpc"),
                    competition=info.get("competition_level"),
                    intent=(item.get("search_intent_info") or {}).get("main_intent"),
                )
            )
        return [k for k in out if k.keyword], cost

    def serp(self, query: str, limit: int = 5) -> tuple[list[SerpResult], float]:
        """Google Singapore's top organic results for ``query``."""
        query = " ".join(query.split())[:120]
        if not query:
            return [], 0.0
        result, cost = self._post(
            "serp_organic",
            {"keyword": query, "location_code": SINGAPORE, "language_code": LANGUAGE, "depth": 10},
        )
        out: list[SerpResult] = []
        for item in result.get("items") or []:
            if item.get("type") != "organic" or not item.get("url"):
                continue
            url, domain = _real_address(item)
            title = str(item.get("title") or url)
            if item.get("website_name"):
                title = f"{title} ({item['website_name']})"
            out.append(
                SerpResult(
                    rank=int(item.get("rank_group") or len(out) + 1),
                    title=title[:300],
                    url=url[:1000],
                    domain=domain[:200],
                    description=(_extras(item) + " ".join(str(item.get("description") or "").split()))[:600],
                )
            )
        return out[:limit], cost

    def trends(self, keywords: list[str]) -> tuple[list[Trend], float]:
        """Google Trends interest in Singapore over the past 12 months, for up to five phrases."""
        keywords = [" ".join(k.split())[:100] for k in keywords if k.strip()][:5]
        if not keywords:
            return [], 0.0
        result, cost = self._post(
            "google_trends",
            {"keywords": keywords, "location_code": SINGAPORE, "time_range": "past_12_months"},
        )
        graph = next((i for i in result.get("items") or [] if i.get("type") == "google_trends_graph"), None)
        if not graph:
            return [], cost
        names = [str(k) for k in graph.get("keywords") or keywords]
        series: list[list[tuple[str, int]]] = [[] for _ in names]
        for point in graph.get("data") or []:
            if point.get("missing_data"):
                continue
            for i, v in enumerate((point.get("values") or [])[: len(names)]):
                if isinstance(v, int | float):
                    series[i].append((str(point.get("date_from") or ""), int(v)))
        return [Trend(n, s) for n, s in zip(names, series, strict=True) if s], cost


def trend_note(points: list[tuple[str, int]]) -> str:
    """How interest moved, in words a person can check against the numbers: the busiest week, the
    year's average and the last four weeks."""
    values = [v for _, v in points]
    peak_week, peak = max(points, key=lambda p: p[1])
    avg = sum(values) / len(values)
    recent = values[-4:]
    recent_avg = sum(recent) / len(recent)
    if avg and recent_avg >= avg * 1.2:
        direction = "rising: the last four weeks are above the year's average"
    elif avg and recent_avg <= avg * 0.8:
        direction = "falling: the last four weeks are below the year's average"
    else:
        direction = "steady: the last four weeks are close to the year's average"
    return (
        f"Busiest week starting {peak_week} (interest {peak} of 100); year average {round(avg)}; "
        f"last four weeks average {round(recent_avg)}; {direction}"
    )


def _real_address(item: dict[str, Any]) -> tuple[str, str]:
    """Google sometimes gives a google.com/goto redirect instead of the page; its breadcrumb then
    starts with the real site (checked 2026-11-12), which is a better link to cite."""
    url = str(item["url"])
    host = urlparse(url).hostname or ""
    crumb = str(item.get("breadcrumb") or "").split(" › ")[0].strip()
    if host.endswith("google.com") and crumb.startswith(("http://", "https://")):
        url = crumb
        host = urlparse(crumb).hostname or host
    return url, host.removeprefix("www.")


def _extras(item: dict[str, Any]) -> str:
    """A price and a rating, when Google shows them: useful to research, and checkable."""
    bits: list[str] = []
    price = item.get("price") or {}
    if price.get("displayed_price"):
        bits.append(f"Price shown: {price['displayed_price']}.")
    rating = item.get("rating") or {}
    if rating.get("value") is not None and rating.get("rating_max"):
        votes = f" from {rating['votes_count']} reviews" if rating.get("votes_count") else ""
        bits.append(f"Rated {rating['value']}/{rating['rating_max']}{votes}.")
    return " ".join(bits) + (" " if bits else "")


def usd_micros(cost: float) -> int:
    return max(0, round(cost * 1_000_000))


# The athena-seo MCP server's tools (ADR-0017): each call passes the agency's own monthly cap first
# (ADR-0058) and is metered to the agency at the cost DataForSEO states (ADR-0020).
ESTIMATE_USD_MICROS = 15_000  # the dearest call, keyword suggestions with ten results, about US$0.013


def _metered(endpoint: str, label: str, call: Any) -> Any:
    import hashlib
    import uuid
    from datetime import UTC, datetime

    from athena.config import get_settings
    from athena.metering.ledger import Usage, capture, check_agency_month, month_key

    with get_sessionmaker()() as session:
        check = check_agency_month(session, month_key(datetime.now(UTC)), ESTIMATE_USD_MICROS)
    if not check.ok:
        raise DataForSEOError(
            "the agency's monthly spending cap is reached: raise it in Settings, Spend, "
            "or wait for next month"
        )
    items, cost = call()
    with get_sessionmaker().begin() as session:
        capture(
            session,
            Usage(
                idempotency_key=hashlib.sha256(
                    f"mcp.seo:{endpoint}:{label}:{uuid.uuid4()}".encode()
                ).hexdigest(),
                tenant_id=uuid.UUID(get_settings().tenant_id),
                provider=PROVIDER,
                endpoint=endpoint,
                units=1,
                unit_type="requests",
                cost_usd_micros=usd_micros(cost),
                funding_source="agency",
            ),
        )
    return items, cost


def search_demand(seed: str, *, client: DataForSEOClient | None = None) -> str:
    """Phrases containing ``seed`` that people search on Google Singapore, with monthly searches."""
    from athena.llm import quote_untrusted

    c = client or DataForSEOClient()
    items, cost = _metered("keyword_suggestions", seed, lambda: c.keyword_suggestions(seed, limit=15))
    lines = [
        f"- {k.keyword}: "
        + (f"{k.monthly_searches} searches a month" if k.monthly_searches is not None else "searches unknown")
        + (f", {k.intent}" if k.intent else "")
        + (f", cost per click US${k.cpc_usd:.2f}" if k.cpc_usd is not None else "")
        for k in items
    ]
    body = "\n".join(lines) or "(no search phrases found)"
    return quote_untrusted(f"{body}\n(DataForSEO charged US${cost:.4f})", source="DataForSEO keyword data")


def google_results(query: str, *, client: DataForSEOClient | None = None) -> str:
    """Google Singapore's top organic results for ``query``, in order."""
    from athena.llm import quote_untrusted

    c = client or DataForSEOClient()
    items, cost = _metered("serp_organic", query, lambda: c.serp(query, limit=10))
    lines = [f"{r.rank}. {r.title} <{r.url}>\n   {r.description}" for r in items]
    body = "\n".join(lines) or "(no results)"
    return quote_untrusted(
        f"{body}\n(DataForSEO charged US${cost:.4f})", source="Google results via DataForSEO"
    )


def google_trends(keywords: list[str], *, client: DataForSEOClient | None = None) -> str:
    """How interest in up to five phrases moved on Google Singapore over the past 12 months."""
    from athena.llm import quote_untrusted

    c = client or DataForSEOClient()
    label = ", ".join(keywords)[:200]
    items, cost = _metered("google_trends", label, lambda: c.trends(keywords))
    lines = [f'- "{t.keyword}": {trend_note(t.points)}' for t in items]
    body = "\n".join(lines) or "(no trend data)"
    return quote_untrusted(
        f"{body}\n(DataForSEO charged US${cost:.4f})", source="Google Trends via DataForSEO"
    )
