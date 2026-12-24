"""Competitors' ads behind one interface (ADR-0010): the manual adapter and Meta's official one.

``AdLibrary.search`` takes a competitor and returns what that library holds for it, as typed
``CompetitorAd`` rows with a note saying what was found or why nothing was. Adapters:

* ``manual``: the ads staff pasted for the competitor. Always on, free, no key.
* ``meta_official``: Meta's Ad Library API (``ads_archive``). Switched off without a key: the provider
  ``meta_ad_library`` must be set in Settings (Providers and keys), and until it is, no call is made.
  The API returns commercial ads only for the EU and UK, so for Singapore competitors an empty answer
  is the normal case, and is reported as such, never filled in.

Not built, because ADR-0010 makes them wait for a spike and a legal review: the third-party
``ad_intel_provider`` and Google Ads Transparency. Ad text is untrusted input (ADR-0023): it is stored
and quoted as data. The access token is never stored, logged or put in a model's context (ADR-0028),
and Meta's ``ad_snapshot_url`` (which carries the token in its query) is never kept; the library link
is built from the ad's id instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Protocol

import httpx
import yaml
from pydantic import BaseModel
from sqlalchemy.orm import Session

from athena.config import find_upwards
from athena.schemas.brand import AdSourceName, CompetitorAd, CompetitorHandle
from athena.secrets.crypto import SecretsUnavailable
from athena.secrets.providers import resolve

PROVIDER = "meta_ad_library"
MAX_ADS = 20


class MetaAdConfig(BaseModel):
    base_url: str
    version: str
    countries: list[str]
    active_status: str = "ALL"
    ad_type: str = "ALL"
    limit: int = 10
    fields: str
    library_link: str
    coverage_note: str


class AdLibraryConfig(BaseModel):
    checked: str
    meta_official: MetaAdConfig


@lru_cache
def ad_config() -> AdLibraryConfig:
    path = find_upwards("config/ad_library.yaml")
    return AdLibraryConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


class AdLibraryError(Exception):
    """A library refused or could not answer; the message says what to do."""


@dataclass
class AdSearch:
    ads: list[CompetitorAd]
    status: str  # read, empty
    note: str
    calls: int = 0  # requests made, for the meter


class AdLibrary(Protocol):
    name: AdSourceName

    def search(self, competitor: CompetitorHandle) -> AdSearch: ...


class ManualAdLibrary:
    """The ads staff pasted for a competitor."""

    name: AdSourceName = "manual"

    def search(self, competitor: CompetitorHandle) -> AdSearch:
        ads = [
            CompetitorAd(
                ad_id="",
                competitor=competitor.name,
                source="manual",
                url=a.url.strip() or None,
                headline=a.headline.strip(),
                text=a.text.strip(),
                started=a.started.isoformat() if a.started else None,
                note=a.note,
            )
            for a in competitor.ads[:MAX_ADS]
        ]
        return AdSearch(
            ads,
            "read" if ads else "empty",
            f"{len(ads)} ad{'s' if len(ads) != 1 else ''} entered by the team"
            if ads
            else "No ads entered by hand.",
        )


def _first(v: Any) -> str:
    return str(v[0]) if isinstance(v, list) and v else ""


@dataclass
class MetaAdLibrary:
    """Meta's official Ad Library API through the Graph API."""

    token: str = field(repr=False)
    transport: httpx.BaseTransport | None = None
    name: AdSourceName = "meta_official"

    def search(self, competitor: CompetitorHandle) -> AdSearch:
        cfg = ad_config().meta_official
        params = {
            "search_terms": competitor.name,
            "ad_reached_countries": "[" + ",".join(f'"{c}"' for c in cfg.countries) + "]",
            "ad_active_status": cfg.active_status,
            "ad_type": cfg.ad_type,
            "fields": cfg.fields,
            "limit": str(min(cfg.limit, MAX_ADS)),
        }
        url = f"{cfg.base_url}/{cfg.version}/ads_archive"
        try:
            with httpx.Client(transport=self.transport, timeout=30.0) as client:
                r = client.get(url, headers={"Authorization": f"Bearer {self.token}"}, params=params)
        except httpx.HTTPError as exc:
            raise AdLibraryError(f"Meta's Ad Library could not be reached ({type(exc).__name__}).") from exc
        try:
            data: dict[str, Any] = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 400 or "error" in data:
            err: dict[str, Any] = data.get("error") or {}
            msg = str(err.get("message") or f"answered {r.status_code}")[:200]
            if r.status_code in (401, 403) or err.get("code") in (102, 190, 10, 200):
                raise AdLibraryError(
                    f"Meta refused the Ad Library key ({msg}). Check the key in Settings, Providers and "
                    "keys; the Meta account must have confirmed its identity to use the Ad Library API."
                )
            raise AdLibraryError(f"Meta's Ad Library refused the request: {msg}")
        rows = [x for x in data.get("data") or [] if isinstance(x, dict)]
        ads: list[CompetitorAd] = []
        for row in rows[: cfg.limit]:
            ad_id = str(row.get("id") or "")
            stop = row.get("ad_delivery_stop_time")
            ads.append(
                CompetitorAd(
                    ad_id="",
                    competitor=competitor.name,
                    source="meta_official",
                    url=cfg.library_link.format(id=ad_id) if ad_id else None,
                    headline=_first(row.get("ad_creative_link_titles"))[:200],
                    text=(
                        _first(row.get("ad_creative_bodies"))
                        or _first(row.get("ad_creative_link_descriptions"))
                    )[:2000],
                    started=str(row["ad_delivery_start_time"])[:10]
                    if row.get("ad_delivery_start_time")
                    else None,
                    active=(stop is None) if row.get("ad_delivery_start_time") else None,
                    platforms=[str(p).lower() for p in row.get("publisher_platforms") or []][:8],
                    note=f"From Meta's Ad Library, page {row.get('page_name') or 'unnamed'}.",
                )
            )
        if not ads:
            return AdSearch([], "empty", cfg.coverage_note, calls=1)
        return AdSearch(ads, "read", f"{len(ads)} ads from Meta's Ad Library", calls=1)


def meta_token(session: Session) -> str | None:
    """The Ad Library key, or None: the adapter stays off without it."""
    try:
        found = resolve(session, PROVIDER)
    except SecretsUnavailable:
        return None
    return found.value.get_secret_value() if found else None


def libraries(session: Session) -> tuple[list[AdLibrary], list[str]]:
    """The adapters to ask, and the plain reasons any are off. Manual is always first."""
    out: list[AdLibrary] = [ManualAdLibrary()]
    off: list[str] = []
    token = meta_token(session)
    if token:
        out.append(MetaAdLibrary(token, transport=transport))
    else:
        off.append(
            "Meta's Ad Library is off: add its key in Settings, Providers and keys, to search it. "
            "You can still paste ads you find on Meta's Ad Library website."
        )
    return out, off


transport: httpx.BaseTransport | None = None  # a seam for tests
