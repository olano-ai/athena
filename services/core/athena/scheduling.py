"""ScheduledPost bookkeeping (ADR-0043): default times, allowed state changes, current versions.

Every change is a new version of the post's lineage. A person moves the state: "scheduled
elsewhere" when it is queued in another tool, "published" with the post's link, "failed" or
"cancelled". Nothing here publishes.
"""

from __future__ import annotations

import os
import uuid
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.config import find_upwards, get_settings
from athena.db.tables import Artifact
from athena.schemas.publishing import PostState, ScheduledPost
from athena.storage import get_store
from athena.storage.blobs import blob_key


class SchedulingConfig(BaseModel):
    utc_offset: str = "+08:00"
    default_times: dict[str, str] = {}
    fallback_time: str = "12:00"
    link_days: int = 7
    video_placements: dict[str, list[str]] = {}
    late_minutes: int = 120

    @property
    def tz(self) -> timezone:
        sign = -1 if self.utc_offset.startswith("-") else 1
        hours, minutes = (int(x) for x in self.utc_offset.lstrip("+-").split(":"))
        return timezone(sign * timedelta(hours=hours, minutes=minutes))


@lru_cache
def scheduling_config() -> SchedulingConfig:
    path = Path(os.environ.get("ATHENA_SCHEDULING_CONFIG") or find_upwards("config/scheduling.yaml"))
    return SchedulingConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


def default_time(placement: str, day: str) -> datetime:
    cfg = scheduling_config()
    hh, mm = (int(x) for x in cfg.default_times.get(placement, cfg.fallback_time).split(":"))
    return datetime.combine(date.fromisoformat(day), time(hh, mm), tzinfo=cfg.tz)


def channel_of(placement: str) -> str:
    return placement.split("_", 1)[0]


# What a person may do from each state. "ready" again means "take it off the other tool's queue".
MOVES: dict[str, set[str]] = {
    "ready": {"scheduled", "published", "cancelled"},
    "scheduled": {"published", "failed", "cancelled", "ready"},
    "needs_republish": {"scheduled", "published", "cancelled", "ready"},
    "failed": {"scheduled", "published", "cancelled", "ready"},
    "cancelled": {"ready"},
    "published": set(),
}


def can_move(src: PostState, dst: PostState) -> bool:
    return dst in MOVES.get(src, set())


def current(db: Session, tenant_id: uuid.UUID, workspace_id: uuid.UUID | None = None) -> list[Artifact]:
    """The latest version of every ScheduledPost lineage (of one client, or of every client)."""
    q = select(Artifact).where(Artifact.tenant_id == tenant_id, Artifact.kind == "ScheduledPost")
    if workspace_id is not None:
        q = q.where(Artifact.workspace_id == workspace_id)
    latest: dict[uuid.UUID, Artifact] = {}
    for a in db.scalars(q.order_by(Artifact.version)):
        latest[a.lineage_id] = a
    return list(latest.values())


def content_changed(old: ScheduledPost, new: ScheduledPost) -> bool:
    keys = ("caption", "hashtags", "alt_text", "images", "video", "scheduled_at")
    return any(getattr(old, k) != getattr(new, k) for k in keys)


def image_url(tenant_id: uuid.UUID, sha256: str) -> str:
    """A link another tool can fetch: signed for ``link_days``, absolute even with the local store."""
    url = get_store().signed_url(blob_key(tenant_id, sha256), seconds=scheduling_config().link_days * 86400)
    if url.startswith("/"):
        url = get_settings().public_url.rstrip("/") + url
    return url


def video_url(tenant_id: uuid.UUID, sha256: str) -> str:
    """The video's link for Meta: the same signed public link as a picture's."""
    return image_url(tenant_id, sha256)


def now_local() -> datetime:
    return datetime.now(scheduling_config().tz)
