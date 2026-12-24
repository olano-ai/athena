"""Firecrawl client: map a site and scrape pages, with measured branding (ADR-0009, ADR-0052).

The key resolves at call time (DigitalOcean first, then the console, ADR-0053). Every call reports
the credits it used so the caller can meter it (ADR-0020). Page content is untrusted (ADR-0023).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import httpx

from athena.db.engine import get_sessionmaker
from athena.secrets import providers as creds

API = "https://api.firecrawl.dev/v2"
SCRAPE_FORMATS: list[Any] = ["markdown", "links", "branding", "product"]


class FirecrawlError(Exception):
    def __init__(self, message: str, *, status: int | None = None, unsupported_site: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.unsupported_site = unsupported_site


UNSUPPORTED = ("not support", "no longer supported", "unsupported_site")


def _error_text(r: httpx.Response) -> str:
    """Firecrawl's own error message and code, when the body is JSON."""
    try:
        body = r.json()
    except ValueError:
        return ""
    if not isinstance(body, dict):
        return ""
    return " ".join(str(body.get(k) or "") for k in ("error", "code")).strip()


@dataclass(frozen=True)
class Scraped:
    url: str
    markdown: str
    links: list[str]
    metadata: dict[str, Any]
    branding: dict[str, Any] | None
    product: dict[str, Any] | None
    credits: int
    images: list[str] = field(default_factory=list[str])


def usd_per_credit() -> float:
    price = creds.provider_catalogue()["firecrawl"].price
    return price.usd if price else 0.0


@dataclass
class FirecrawlClient:
    key: str | None = None
    transport: httpx.BaseTransport | None = None
    timeout_s: float = 60.0
    calls: list[str] = field(default_factory=list[str])

    def _key(self) -> str:
        if self.key:
            return self.key
        with get_sessionmaker()() as session:
            resolved = creds.resolve(session, "firecrawl")
        if resolved is None:
            raise FirecrawlError("No Firecrawl key is set (Settings, Providers and keys).")
        return resolved.value.get_secret_value()

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(path)
        with httpx.Client(transport=self.transport, timeout=self.timeout_s) as http:
            try:
                r = http.post(f"{API}{path}", headers={"Authorization": f"Bearer {self._key()}"}, json=body)
            except httpx.HTTPError as exc:
                raise FirecrawlError(f"Firecrawl could not be reached ({type(exc).__name__}).") from exc
        if r.status_code == 401:
            raise FirecrawlError("Firecrawl rejected the key.", status=401)
        if r.status_code == 403:
            # 403 means either a site Firecrawl refuses by policy (Instagram, Facebook and other social
            # networks) or a key without permission for this feature. Only the body tells them apart.
            detail = _error_text(r)
            if any(s in detail.lower() for s in UNSUPPORTED):
                raise FirecrawlError("Firecrawl does not read this site.", status=403, unsupported_site=True)
            raise FirecrawlError(
                "Firecrawl refused the request" + (f": {detail[:200]}" if detail else "."), status=403
            )
        if r.status_code == 402:
            raise FirecrawlError("The Firecrawl account has no credits left.", status=402)
        if r.status_code == 429:
            raise FirecrawlError("Firecrawl's rate limit was hit; try again in a minute.", status=429)
        if r.status_code >= 400:
            raise FirecrawlError(f"Firecrawl answered {r.status_code}.", status=r.status_code)
        data: dict[str, Any] = r.json()
        if not data.get("success", True):
            raise FirecrawlError(str(data.get("error") or "Firecrawl reported a failure."))
        return data

    def map(self, url: str, *, limit: int = 200) -> tuple[list[str], int]:
        """The site's URLs, mostly from its sitemap. One credit per call."""
        data = self._post("/map", {"url": url, "limit": limit})
        links = [x["url"] if isinstance(x, dict) else str(x) for x in data.get("links", [])]
        return [str(u) for u in links], 1

    def scrape(self, url: str, *, formats: list[Any] | None = None) -> Scraped:
        data = self._post(
            "/scrape", {"url": url, "formats": formats or SCRAPE_FORMATS, "onlyMainContent": False}
        )
        d: dict[str, Any] = data.get("data") or {}
        meta: dict[str, Any] = d.get("metadata") or {}
        credits = meta.get("creditsUsed")
        return Scraped(
            url=str(meta.get("sourceURL") or url),
            markdown=str(d.get("markdown") or ""),
            links=[str(u) for u in d.get("links") or []],
            metadata=meta,
            branding=d.get("branding") if isinstance(d.get("branding"), dict) else None,
            product=d.get("product") if isinstance(d.get("product"), dict) else None,
            credits=int(credits) if isinstance(credits, int | float) else 1,
            images=[str(u) for u in d.get("images") or [] if isinstance(u, str)],
        )
