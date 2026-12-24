"""Read Instagram and Facebook through Meta's Graph API (ADR-0068).

The client's own Instagram professional account and Facebook Page are read with the token from the
client's connection (ADR-0043), sealed at rest and never logged or put in a model's context
(ADR-0028). Competitors' Instagram accounts are read with Business Discovery through the same
account. Fields, limits and the API version live in config/publishers/meta_graph.yaml. Captions and
biographies are untrusted (ADR-0023).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from athena.publishers.meta_graph import ReadConfig, graph_config
from athena.schemas.brand import PostFormat, SocialPost, SocialProfile

MAX_POSTS = 12  # SocialProfile.recent_posts holds at most 12
PERMISSION_CODES = {10, 200, 210, 230, 283}
EXPIRED_CODES = {102, 190}


class MetaReadError(Exception):
    """Meta refused or could not answer; the message says what to do."""


def read_config() -> ReadConfig:
    cfg = graph_config().read
    if cfg is None:
        raise MetaReadError("Reading through Meta is not configured (meta_graph.yaml has no read section).")
    return cfg


def _int(v: Any) -> int | None:
    return int(v) if isinstance(v, int | float) and not isinstance(v, bool) else None


def _summary(v: Any) -> int | None:
    if isinstance(v, dict):
        s = v.get("summary")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        if isinstance(s, dict):
            return _int(s.get("total_count"))  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
    return None


_FORMATS: dict[str, PostFormat] = {"IMAGE": "image", "CAROUSEL_ALBUM": "carousel", "VIDEO": "video"}


def instagram_post(m: dict[str, Any]) -> SocialPost:
    kind = str(m.get("media_type") or "")
    image = m.get("thumbnail_url") if kind == "VIDEO" else m.get("media_url")
    return SocialPost(
        format=_FORMATS.get(kind),
        url=str(m["permalink"]) if m.get("permalink") else None,
        caption=str(m.get("caption") or "")[:2200],
        likes=_int(m.get("like_count")),
        comments=_int(m.get("comments_count")),
        image_url=str(image) if image else None,
        video_url=str(m["media_url"]) if kind == "VIDEO" and m.get("media_url") else None,
        posted_at=str(m["timestamp"]) if m.get("timestamp") else None,
    )


def facebook_post(p: dict[str, Any]) -> SocialPost:
    images = [i for i in p.get("images") or [] if isinstance(i, dict) and i.get("source")]
    best = max(images, key=lambda i: _int(i.get("width")) or 0, default=None)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    return SocialPost(
        url=str(p["link"]) if p.get("link") else None,
        caption=str(p.get("name") or "")[:2200],
        likes=_summary(p.get("reactions")),
        comments=_summary(p.get("comments")),
        image_url=str(best["source"]) if best else None,  # pyright: ignore[reportUnknownArgumentType]
        posted_at=str(p["created_time"]) if p.get("created_time") else None,
    )


def _media(data: dict[str, Any]) -> list[dict[str, Any]]:
    media = data.get("media")
    rows = media.get("data") if isinstance(media, dict) else None  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    return [m for m in rows or [] if isinstance(m, dict)]  # pyright: ignore[reportUnknownVariableType]


def _today() -> str:
    return datetime.now(UTC).date().isoformat()


def _ig_profile(data: dict[str, Any], note: str, posts: int) -> SocialProfile:
    username = str(data.get("username") or "").lstrip("@")
    found = [instagram_post(m) for m in _media(data)][:posts]
    return SocialProfile(
        platform="instagram",
        handle=f"@{username}",
        url=f"https://www.instagram.com/{username}/",
        checked_at=_today(),
        read_ok=True,
        note=f"{note}; {len(found)} recent posts" if found else f"{note}; no posts yet",
        display_name=str(data["name"]) if data.get("name") else None,
        bio=str(data["biography"])[:1000] if data.get("biography") else None,
        followers=_int(data.get("followers_count")),
        following=_int(data.get("follows_count")),
        post_count=_int(data.get("media_count")),
        recent_posts=found,
    )


@dataclass
class MetaReader:
    token: str
    transport: httpx.BaseTransport | None = None
    calls: list[str] = field(default_factory=list[str])

    def _get(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        cfg = graph_config()
        self.calls.append(path)
        url = f"{cfg.base_url}/{cfg.version}/{path.lstrip('/')}"
        try:
            with httpx.Client(transport=self.transport, timeout=30.0) as client:
                r = client.get(url, headers={"Authorization": f"Bearer {self.token}"}, params=params)
        except httpx.HTTPError as exc:
            raise MetaReadError(f"Meta could not be reached ({type(exc).__name__}).") from exc
        try:
            data: dict[str, Any] = r.json()
        except ValueError:
            data = {}
        if r.status_code < 400 and "error" not in data:
            return data
        err: dict[str, Any] = data.get("error") or {}
        msg = str(err.get("message") or f"answered {r.status_code}")[:200]
        code = _int(err.get("code"))
        if r.status_code == 401 or code in EXPIRED_CODES:
            raise MetaReadError(f"Meta refused the connection ({msg}). Reconnect the client's Page.")
        if code in PERMISSION_CODES:
            raise MetaReadError(f"The connection lacks a permission Meta needs for this ({msg}).")
        raise MetaReadError(f"Meta refused it: {msg}")

    def instagram(self, ig_user_id: str) -> SocialProfile:
        """The connected Instagram professional account and its recent posts."""
        cfg = read_config()
        n = min(cfg.posts, MAX_POSTS)
        data = self._get(
            ig_user_id,
            {"fields": f"{cfg.ig_profile_fields},media.limit({n}){{{cfg.ig_media_fields}}}"},
        )
        return _ig_profile(data, "Read through the connected account", n)

    def discover(self, ig_user_id: str, username: str) -> SocialProfile:
        """Another business or creator account, through Business Discovery on the connected one."""
        cfg = read_config()
        n = min(cfg.posts, MAX_POSTS)
        name = username.strip().lstrip("@")
        fields = f"{cfg.ig_profile_fields},media.limit({n}){{{cfg.ig_media_fields}}}"
        data = self._get(ig_user_id, {"fields": f"business_discovery.username({name}){{{fields}}}"})
        found = data.get("business_discovery")
        if not isinstance(found, dict):
            raise MetaReadError(f"Meta returned nothing for @{name}.")
        return _ig_profile(found, "Read through Business Discovery", n)  # pyright: ignore[reportUnknownArgumentType]

    def own_instagram_id(self) -> str:
        """The Instagram professional account behind this token: a Page token's linked account, or
        the first linked account among a user token's Pages."""
        try:
            me = self._get("me", {"fields": "instagram_business_account"})
            found = me.get("instagram_business_account")
            if isinstance(found, dict) and found.get("id"):  # pyright: ignore[reportUnknownMemberType]
                return str(found["id"])  # pyright: ignore[reportUnknownArgumentType]
        except MetaReadError:
            pass  # a user token: the field is not on the user node
        pages = self._get("me/accounts", {"fields": "instagram_business_account"})
        for page in pages.get("data") or []:
            ig = page.get("instagram_business_account") if isinstance(page, dict) else None  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
            if isinstance(ig, dict) and ig.get("id"):  # pyright: ignore[reportUnknownMemberType]
                return str(ig["id"])  # pyright: ignore[reportUnknownArgumentType]
        raise MetaReadError("No Instagram professional account is linked to the research token's Page.")

    def facebook(self, page_id: str) -> SocialProfile:
        """The connected Facebook Page and the photos it uploaded."""
        cfg = read_config()
        n = min(cfg.posts, MAX_POSTS)
        page = self._get(page_id, {"fields": cfg.page_fields})
        photos = self._get(
            f"{page_id}/photos", {"type": "uploaded", "fields": cfg.page_photo_fields, "limit": str(n)}
        )
        rows = [p for p in photos.get("data") or [] if isinstance(p, dict)]  # pyright: ignore[reportUnknownVariableType]
        found = [facebook_post(p) for p in rows][:n]  # pyright: ignore[reportUnknownArgumentType]
        username = str(page.get("username") or "")
        return SocialProfile(
            platform="facebook",
            handle=f"@{username}" if username else page_id,
            url=str(page.get("link") or f"https://www.facebook.com/{username or page_id}/"),
            checked_at=_today(),
            read_ok=True,
            note="Read through the connected Page"
            + (f"; {len(found)} recent photos" if found else "; no uploaded photos"),
            display_name=str(page["name"]) if page.get("name") else None,
            bio=str(page["about"])[:1000] if page.get("about") else None,
            followers=_int(page.get("followers_count")) or _int(page.get("fan_count")),
            recent_posts=found,
        )
