"""Readers for other platforms' public pages: YouTube, TikTok, X, LinkedIn, Xiaohongshu (ADR-0072).

Each reader sits behind the same small interface as the Meta reads (ADR-0068): it takes a link and
returns a ``SocialProfile``, readable or not. Rules, from ADR-0061 and ADR-0023:

* public, logged-out pages only: no login, no cookies, no CAPTCHA solving, no headless browser;
* small volumes: one page at a time with a pause, at most a dozen posts per profile, and a cap on the
  links read in one run (``config/public_sources.yaml``);
* every page goes through the safe fetcher (SSRF walls and the egress proxy, ADR-0023);
* what a page says is untrusted text: it is only ever stored and quoted as data, never obeyed;
* a login wall, a verification page, an empty shell or a network error is recorded as unreadable with
  a plain reason, never guessed, and the link stays with the team's notes. Nothing here raises.
"""

from __future__ import annotations

import html
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any, Protocol
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

import yaml
from pydantic import BaseModel, Field

from athena.config import find_upwards
from athena.schemas.brand import LinkPlatform, PostFormat, SocialPost, SocialProfile
from athena.tools.fetch import FetchBlocked, FetchFailed, FetchResult, SafeFetcher


class PublicSourcesConfig(BaseModel):
    checked: str
    posts: int = Field(default=12, ge=1, le=12)
    delay_seconds: float = Field(default=2.0, ge=0)
    max_links: int = Field(default=12, ge=0)
    youtube_feed: str
    platforms: dict[str, bool] = Field(default_factory=dict[str, bool])
    wall_phrases: list[str] = Field(default_factory=list[str])


@lru_cache
def public_config() -> PublicSourcesConfig:
    path = find_upwards("config/public_sources.yaml")
    return PublicSourcesConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def enabled(platform: str) -> bool:
    return public_config().platforms.get(platform, False)


fetcher: Callable[[], SafeFetcher] = SafeFetcher  # test seams
pause: Callable[[float], None] = time.sleep

NAMES: dict[str, str] = {
    "youtube": "YouTube",
    "tiktok": "TikTok",
    "x": "X",
    "linkedin": "LinkedIn",
    "xiaohongshu": "Xiaohongshu",
}


class PublicReader(Protocol):
    """One platform's reader. ``pages`` counts what it fetched, for the meter."""

    platform: LinkPlatform
    pages: int

    def read(self, url: str) -> SocialProfile: ...


def _today() -> str:
    return datetime.now(UTC).date().isoformat()


def _int(v: Any) -> int | None:
    return int(v) if isinstance(v, int | float) and not isinstance(v, bool) and v >= 0 else None


def handle_from(url: str) -> str:
    """A short label for the account a link points at: its last meaningful path part."""
    parts = [p for p in unquote(urlsplit(url).path).split("/") if p]
    skip = {"channel", "c", "user", "company", "in", "profile", "videos", "featured"}
    keep = [p for p in parts if p.lower() not in skip]
    return (keep[0] if keep else urlsplit(url).hostname or url)[:120]


def unread(platform: LinkPlatform, url: str, why: str) -> SocialProfile:
    """The profile for a page that could not be read: kept with the team's notes (ADR-0072)."""
    why = why.rstrip(".")
    note = f"Not read automatically yet ({why}); kept with your notes. Add its posts by hand if they help."
    return SocialProfile(
        platform=platform,
        handle=handle_from(url),
        url=url,
        read_ok=False,
        note=note[:400],
        checked_at=_today(),
    )


class _Unreadable(Exception):
    """Raised inside a reader; the base class turns it into an unreadable profile."""


@dataclass
class _Base:
    platform: LinkPlatform
    pages: int = 0
    cfg: PublicSourcesConfig | None = None
    get_fetcher: Callable[[], SafeFetcher] | None = None

    def _cfg(self) -> PublicSourcesConfig:
        return self.cfg or public_config()

    def _get(self, url: str) -> FetchResult:
        """One page, after the pause that keeps the volume small; refusals become plain reasons."""
        if self.pages:
            pause(self._cfg().delay_seconds)
        self.pages += 1
        try:
            r = (self.get_fetcher or fetcher)().get(url)
        except FetchBlocked:
            raise _Unreadable("the address was refused by Athena's safety checks.") from None
        except FetchFailed as exc:
            raise _Unreadable(f"the page could not be fetched ({str(exc)[:80]}).") from None
        if r.status in (401, 403, 429, 999):
            raise _Unreadable(f"the platform refused a logged-out visitor (status {r.status}).")
        if r.status >= 400:
            raise _Unreadable(f"the page answered {r.status}.")
        path = urlsplit(r.final_url).path.lower()
        if any(w in path for w in ("/login", "/signin", "/authwall", "/checkpoint", "/uas/login")):
            raise _Unreadable("the platform sent a logged-out visitor to its login page.")
        return r

    def _walled(self, text: str) -> bool:
        head = text[:3000].lower()
        return any(p.lower() in head for p in self._cfg().wall_phrases)

    def read(self, url: str) -> SocialProfile:
        try:
            return self._read(url)
        except _Unreadable as why:
            return unread(self.platform, url, str(why))
        except Exception as exc:  # noqa: BLE001 - a page that breaks a parser is unreadable, not fatal
            return unread(self.platform, url, f"its page could not be understood ({type(exc).__name__}).")

    def _read(self, url: str) -> SocialProfile:  # pragma: no cover - overridden
        raise NotImplementedError


# --- shared parsing ---------------------------------------------------------------------------------

_META = re.compile(r"<meta\s+[^>]*?>", re.I)
_ATTR = re.compile(r"""([a-zA-Z:_-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")


def meta_tags(page: str) -> dict[str, str]:
    """Open Graph and plain meta tags by property or name; the first of each wins."""
    out: dict[str, str] = {}
    for tag in _META.findall(page[:300_000]):
        attrs = {
            m.group(1).lower(): html.unescape(m.group(2) or m.group(3) or "") for m in _ATTR.finditer(tag)
        }
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        if key and "content" in attrs:
            out.setdefault(key, attrs["content"].strip())
    return out


def parse_count(s: str) -> int | None:
    s = s.strip().replace(",", "").replace(" ", "")
    m = re.fullmatch(r"([\d.]+)([KkMm万]?)", s)
    if not m:
        return None
    n = float(m.group(1))
    return int(n * {"": 1, "k": 1_000, "m": 1_000_000, "万": 10_000}[m.group(2).lower() or ""])


_FOLLOWERS = re.compile(r"([\d.,]+\s?[KkMm万]?)\s+(?:followers?|subscribers?|粉丝)", re.I)


def followers_in(text: str) -> int | None:
    m = _FOLLOWERS.search(text)
    return parse_count(m.group(1)) if m else None


# --- YouTube: the channel's public feed ---------------------------------------------------------------

_CHANNEL_ID = re.compile(r"UC[\w-]{22}")
_NS = {
    "a": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "m": "http://search.yahoo.com/mrss/",
}


def _attr_int(el: ElementTree.Element | None, name: str) -> int | None:
    value = el.get(name) if el is not None else None
    return int(value) if value is not None and value.isdigit() else None


class YouTubeReader(_Base):
    def __init__(self, **kw: Any) -> None:
        super().__init__("youtube", **kw)

    def _channel_id(self, url: str) -> str:
        m = re.search(r"/channel/(UC[\w-]{22})", urlsplit(url).path)
        if m:
            return m.group(1)
        page = self._get(url).text
        for pattern in (
            r'itemprop="(?:identifier|channelId)"\s+content="(UC[\w-]{22})"',
            r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})"',
            r'"channelId":"(UC[\w-]{22})"',
            r'"externalId":"(UC[\w-]{22})"',
        ):
            found = re.search(pattern, page)
            if found:
                return found.group(1)
        raise _Unreadable("its channel id could not be found on the public page.")

    def _read(self, url: str) -> SocialProfile:
        cfg = self._cfg()
        channel = self._channel_id(url)
        feed = self._get(cfg.youtube_feed.format(channel_id=channel))
        body = feed.text
        if "<!DOCTYPE" in body[:2000].upper() or "<!ENTITY" in body.upper():
            raise _Unreadable("its feed was not in the expected form.")
        try:
            root = ElementTree.fromstring(body)
        except ElementTree.ParseError:
            raise _Unreadable("its feed was not in the expected form.") from None
        title = (root.findtext("a:title", default="", namespaces=_NS) or "").strip()
        posts: list[SocialPost] = []
        for entry in root.findall("a:entry", _NS)[: cfg.posts]:
            link = entry.find("a:link[@rel='alternate']", _NS)
            thumb = entry.find("m:group/m:thumbnail", _NS)
            stats = entry.find("m:group/m:community/m:statistics", _NS)
            rating = entry.find("m:group/m:community/m:starRating", _NS)
            posts.append(
                SocialPost(
                    format="video",
                    url=link.get("href") if link is not None else None,
                    caption=(
                        (entry.findtext("a:title", default="", namespaces=_NS) or "").strip()
                        + "\n"
                        + (entry.findtext("m:group/m:description", default="", namespaces=_NS) or "").strip()
                    ).strip()[:2200],
                    image_url=thumb.get("url") if thumb is not None else None,
                    posted_at=entry.findtext("a:published", default=None, namespaces=_NS),
                    views=_attr_int(stats, "views"),
                    likes=_attr_int(rating, "count"),
                )
            )
        if not posts and not title:
            raise _Unreadable("its public feed was empty.")
        return SocialProfile(
            platform="youtube",
            handle=handle_from(url),
            url=url,
            checked_at=_today(),
            read_ok=True,
            note=f"Read from the channel's public feed; {len(posts)} recent videos (views and ratings shown; "
            "subscribers and comments are not in the feed)",
            display_name=title or None,
            recent_posts=posts,
        )


# --- TikTok: the profile page's embedded data -----------------------------------------------------------

_REHYDRATE = re.compile(r'<script[^>]*id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', re.S)


class TikTokReader(_Base):
    def __init__(self, **kw: Any) -> None:
        super().__init__("tiktok", **kw)

    def _read(self, url: str) -> SocialProfile:
        cfg = self._cfg()
        page = self._get(url).text
        m = _REHYDRATE.search(page)
        if not m:
            raise _Unreadable("TikTok showed no public profile data to a visitor without an account.")
        try:
            data = json.loads(m.group(1))
            scope = data["__DEFAULT_SCOPE__"]
        except (ValueError, KeyError, TypeError):
            raise _Unreadable("TikTok's page was not in the expected form.") from None
        detail: dict[str, Any] = scope.get("webapp.user-detail") or {}
        info: dict[str, Any] = detail.get("userInfo") or {}
        user: dict[str, Any] = info.get("user") or {}
        if not user or (detail.get("statusCode") not in (0, None)):
            raise _Unreadable("TikTok showed a verification or error page instead of the profile.")
        stats: dict[str, Any] = info.get("stats") or {}
        items: list[Any] = detail.get("itemList") or scope.get("webapp.user-post", {}).get("itemList") or []
        posts: list[SocialPost] = []
        handle = str(user.get("uniqueId") or handle_from(url))
        for it in items[: cfg.posts]:
            if not isinstance(it, dict):
                continue
            s: dict[str, Any] = it.get("stats") or {}  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
            vid = str(it.get("id") or "")  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
            created = _int(it.get("createTime"))  # pyright: ignore[reportUnknownMemberType]
            posts.append(
                SocialPost(
                    format="video",
                    url=f"https://www.tiktok.com/@{handle}/video/{vid}" if vid else None,
                    caption=str(it.get("desc") or "")[:2200],  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
                    image_url=str((it.get("video") or {}).get("cover") or "") or None,  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
                    posted_at=datetime.fromtimestamp(created, UTC).date().isoformat() if created else None,
                    likes=_int(s.get("diggCount")),
                    comments=_int(s.get("commentCount")),
                    shares=_int(s.get("shareCount")),
                    saves=_int(s.get("collectCount")),
                    views=_int(s.get("playCount")),
                )
            )
        return SocialProfile(
            platform="tiktok",
            handle=f"@{handle.lstrip('@')}",
            url=url,
            checked_at=_today(),
            read_ok=True,
            note="Read from the public profile page"
            + (f"; {len(posts)} recent videos" if posts else "; recent videos were not shown to visitors"),
            display_name=str(user.get("nickname") or "") or None,
            bio=str(user.get("signature") or "")[:1000] or None,
            followers=_int(stats.get("followerCount")),
            following=_int(stats.get("followingCount")),
            post_count=_int(stats.get("videoCount")),
            recent_posts=posts,
        )


# --- X, LinkedIn, Xiaohongshu: what the page's own description says ---------------------------------------

_POST_PATHS: dict[str, re.Pattern[str]] = {
    "x": re.compile(r"/status/\d+"),
    "linkedin": re.compile(r"/(posts|feed/update)/"),
    "xiaohongshu": re.compile(r"/(explore|discovery/item)/\w+"),
}
_POST_FORMAT: dict[str, PostFormat] = {"x": "image", "linkedin": "image", "xiaohongshu": "image"}


class DescriptionReader(_Base):
    """Platforms that show visitors little more than a title and a description (and often a wall).

    A profile gives its name, bio and, when the description says so, its followers; a link to one post
    gives that post's text. Nothing else is read, and a wall or an empty shell is unreadable."""

    def __init__(self, platform: LinkPlatform, **kw: Any) -> None:
        super().__init__(platform, **kw)

    def _read(self, url: str) -> SocialProfile:
        page = self._get(url).text
        tags = meta_tags(page)
        title = tags.get("og:title") or tags.get("twitter:title") or ""
        desc = tags.get("og:description") or tags.get("description") or tags.get("twitter:description") or ""
        if not (title or desc) or self._walled(title + " " + desc):
            raise _Unreadable(
                f"{NAMES.get(self.platform, self.platform)} shows a login wall or an empty page to visitors."
            )
        image = tags.get("og:image") or None
        posts: list[SocialPost] = []
        pattern = _POST_PATHS.get(self.platform)
        if pattern and pattern.search(urlsplit(url).path) and desc:
            posts.append(
                SocialPost(
                    format=_POST_FORMAT.get(self.platform, "image"),
                    url=url,
                    caption=desc[:2200],
                    image_url=image,
                )
            )
        return SocialProfile(
            platform=self.platform,
            handle=handle_from(url),
            url=url,
            checked_at=_today(),
            read_ok=True,
            note="Read from the page's public description only"
            + ("; one post's text" if posts else "; no posts are shown to visitors"),
            display_name=title[:200] or None,
            bio=desc[:1000] or None if not posts else None,
            followers=followers_in(desc),
            recent_posts=posts,
        )


def reader_for(platform: str, **kw: Any) -> PublicReader | None:
    """The reader for a platform, or None when it has none or the owner switched it off."""
    if not enabled(platform):
        return None
    if platform == "youtube":
        return YouTubeReader(**kw)
    if platform == "tiktok":
        return TikTokReader(**kw)
    if platform in ("x", "linkedin", "xiaohongshu"):
        return DescriptionReader(platform, **kw)  # pyright: ignore[reportArgumentType]
    return None
