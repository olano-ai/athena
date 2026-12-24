"""meta_graph: publish to a client's Instagram professional account and Facebook Page (ADR-0043).

Only after a person presses Publish (ADR-0042). The calls are planned by pure functions (what to
send, in order) and sent by ``MetaGraphPublisher``, which polls Instagram containers until they
are ready. The Page access token comes from the client's encrypted connection (ADR-0028) and is
never logged. Endpoints and the API version live in config/publishers/meta_graph.yaml.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import httpx
import yaml
from pydantic import BaseModel

from athena.config import find_upwards
from athena.schemas.publishing import ScheduledPost


class ReadConfig(BaseModel):
    """What to read for profiles, photos and competitors (ADR-0068)."""

    posts: int = 12
    ig_profile_fields: str
    ig_media_fields: str
    page_fields: str
    page_photo_fields: str


class VideoLimit(BaseModel):
    """What Meta takes for one kind of video post. An empty ``ratios`` list means any ratio."""

    ratios: list[str] = []
    min_seconds: float = 0
    max_seconds: float


class VideoConfig(BaseModel):
    """Video limits (ADR-0043). Vendor facts: they live in the YAML with the date they were checked."""

    checked: str
    share_reel_to_feed: bool = True
    instagram_reel: VideoLimit
    instagram_story: VideoLimit
    facebook_video: VideoLimit


class GraphConfig(BaseModel):
    base_url: str
    version: str
    checked: str
    poll_seconds: float = 15
    poll_max_seconds: float = 300
    poll_max_seconds_video: float = 600
    max_carousel: int = 10
    read: ReadConfig | None = None
    video: VideoConfig | None = None


@lru_cache
def graph_config() -> GraphConfig:
    path = find_upwards("config/publishers/meta_graph.yaml")
    return GraphConfig.model_validate(yaml.safe_load(path.read_text()))


class PublishError(Exception):
    """Meta refused or did not finish; the message says what to do."""


def caption(p: ScheduledPost) -> str:
    return p.caption + ("\n\n" + " ".join(p.hashtags) if p.hashtags else "")


def frames(p: ScheduledPost) -> list[str]:
    return [i.blob_sha256 for i in sorted(p.images, key=lambda i: i.frame_index)]


VIDEO_NAMES = {
    "instagram_reel": "Instagram Reels",
    "instagram_story": "Instagram stories",
    "facebook_video": "Facebook videos",
}


def video_problem(p: ScheduledPost, kind: str) -> str | None:
    """Why Meta would refuse this post's video, in plain words, or None. ``kind`` is one of
    instagram_reel, instagram_story, facebook_video; the limits come from the config."""
    v, cfg = p.video, graph_config().video
    if v is None or cfg is None:
        return None
    limit: VideoLimit = getattr(cfg, kind)
    name = VIDEO_NAMES[kind]
    if limit.ratios and v.ratio not in limit.ratios:
        return (
            f"{name} need a {' or '.join(limit.ratios)} video; this one is {v.ratio}. "
            "Make the video again in the right shape"
        )
    if not limit.min_seconds <= v.duration <= limit.max_seconds:
        return (
            f"{name} take videos between {limit.min_seconds:g} and {limit.max_seconds:g} seconds; "
            f"this one is {v.duration:g}. Make a shorter or longer video"
        )
    return None


def video_kind(p: ScheduledPost) -> str:
    """Which of the video limits applies to this post."""
    if p.channel == "facebook":
        return "facebook_video"
    return "instagram_story" if p.placement.endswith("_story") else "instagram_reel"


@dataclass(frozen=True)
class Container:
    """One Instagram media container to create: its parameters, whether it is a carousel child
    (they are listed before the container that is published) and whether it holds a video."""

    params: dict[str, str]
    video: bool = False


def instagram_plan(
    p: ScheduledPost, urls: list[str], ai_made: bool, video_url: str | None = None
) -> list[list[Container]]:
    """What to create and publish, in order. Each inner list ends with the container to publish;
    the containers before it are its carousel children. A story sequence is one story per frame.
    A post with a video is one Reel, or one video story, and never mixes pictures in."""
    if p.video is not None:
        if not video_url:
            raise PublishError("this post's video has no link yet")
        story = p.placement.endswith("_story")
        if problem := video_problem(p, "instagram_story" if story else "instagram_reel"):
            raise PublishError(problem)
        if story:
            return [[Container({"video_url": video_url, "media_type": "STORIES"}, video=True)]]
        cfg = graph_config().video
        feed = {"share_to_feed": "true"} if cfg is not None and cfg.share_reel_to_feed else {}
        flag = {"is_ai_generated": "true"} if ai_made else {}
        reel = {"video_url": video_url, "media_type": "REELS", "caption": caption(p), **feed, **flag}
        return [[Container(reel, video=True)]]
    if not urls:
        raise PublishError("this post has no pictures yet")
    ai = {"is_ai_generated": "true"} if ai_made else {}
    if p.placement.endswith("_story"):
        return [[Container({"image_url": u, "media_type": "STORIES"})] for u in urls]
    if len(urls) == 1:
        return [[Container({"image_url": urls[0], "caption": caption(p), **ai})]]
    cap = graph_config().max_carousel
    if len(urls) > cap:
        raise PublishError(f"Instagram carousels take at most {cap} pictures")
    children = [Container({"image_url": u, "is_carousel_item": "true"}) for u in urls]
    return [[*children, Container({"media_type": "CAROUSEL", "caption": caption(p), **ai})]]


@dataclass
class MetaGraphPublisher:
    token: str
    transport: httpx.BaseTransport | None = None
    sleep: Callable[[float], None] = time.sleep
    calls: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    def _send(self, method: str, path: str, params: dict[str, Any]) -> dict[str, Any]:
        cfg = graph_config()
        url = f"{cfg.base_url}/{cfg.version}/{path.lstrip('/')}"
        self.calls.append((method, path))
        headers = {"Authorization": f"Bearer {self.token}"}
        with httpx.Client(transport=self.transport, timeout=30.0) as client:
            if method == "GET":
                r = client.get(url, headers=headers, params=params)
            else:
                r = client.post(url, headers=headers, json=params)
        try:
            data: dict[str, Any] = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 400 or "error" in data:
            err = data.get("error") or {}
            msg = str(err.get("message") or f"answered {r.status_code}")[:200]
            if r.status_code in (401, 403) or err.get("code") in (190, 102):
                raise PublishError(f"Meta refused the connection ({msg}). Reconnect the client's Page.")
            raise PublishError(f"Meta refused it: {msg}")
        return data

    def check(self, page_id: str) -> str:
        """The Page's name, proving the token works for it."""
        return str(self._send("GET", page_id, {"fields": "name"}).get("name") or page_id)

    def _wait(self, container_id: str, video: bool = False) -> None:
        cfg = graph_config()
        limit = cfg.poll_max_seconds_video if video else cfg.poll_max_seconds
        waited = 0.0
        while True:
            status = str(self._send("GET", container_id, {"fields": "status_code"}).get("status_code"))
            if status in ("FINISHED", "PUBLISHED"):
                return
            if status in ("ERROR", "EXPIRED"):
                what = (
                    "video. Check that it is an MP4 Instagram can open, then try again"
                    if video
                    else "picture"
                )
                raise PublishError(f"Instagram could not prepare the {what} ({status.lower()})")
            if waited >= limit:
                raise PublishError("Instagram took too long to prepare the post; try again later")
            self.sleep(cfg.poll_seconds)
            waited += cfg.poll_seconds

    def publish_instagram(
        self,
        ig_user_id: str,
        p: ScheduledPost,
        urls: list[str],
        ai_made: bool,
        video_url: str | None = None,
    ) -> list[str]:
        published: list[str] = []
        for group in instagram_plan(p, urls, ai_made, video_url):
            *children, top = group
            child_ids: list[str] = []
            for c in children:
                cid = str(self._send("POST", f"{ig_user_id}/media", c.params)["id"])
                self._wait(cid)
                child_ids.append(cid)
            params = dict(top.params)
            if child_ids:
                params["children"] = ",".join(child_ids)
            container = str(self._send("POST", f"{ig_user_id}/media", params)["id"])
            self._wait(container, video=top.video)
            published.append(
                str(self._send("POST", f"{ig_user_id}/media_publish", {"creation_id": container})["id"])
            )
        return published

    def publish_facebook(
        self, page_id: str, p: ScheduledPost, urls: list[str], video_url: str | None = None
    ) -> list[str]:
        if p.placement.endswith("_story"):
            raise PublishError(
                "Facebook stories are not published through Athena yet; use the scheduler files"
            )
        if p.video is not None:
            if not video_url:
                raise PublishError("this post's video has no link yet")
            if problem := video_problem(p, "facebook_video"):
                raise PublishError(problem)
            body = {"file_url": video_url, "description": caption(p)}
            return [str(self._send("POST", f"{page_id}/videos", body)["id"])]
        if not urls:
            raise PublishError("this post has no pictures yet")
        if len(urls) == 1:
            data = self._send("POST", f"{page_id}/photos", {"url": urls[0], "caption": caption(p)})
            return [str(data.get("post_id") or data["id"])]
        photo_ids = [
            str(self._send("POST", f"{page_id}/photos", {"url": u, "published": False})["id"]) for u in urls
        ]
        data = self._send(
            "POST",
            f"{page_id}/feed",
            {"message": caption(p), "attached_media": [{"media_fbid": i} for i in photo_ids]},
        )
        return [str(data["id"])]
