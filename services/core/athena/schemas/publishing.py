"""Scheduling and publishing (ADR-0043): one ScheduledPost per approved post and placement.

The artifact is versioned like every other: a state change or a content change writes a new version
of the same lineage, so the history of who scheduled, published or cancelled it stays readable.

Schema version note: ``video`` was added to ScheduledPost after its first release (ADR-0043). It is
optional with no default value, so every earlier version still validates and means "pictures only";
the artifact's schema_version stays 1 because nothing that read the old shape can misread the new one.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

PostState = Literal["ready", "scheduled", "published", "failed", "cancelled", "needs_republish"]
Publisher = Literal["manual_export", "scheduler_csv", "meta_graph"]


class ScheduledImage(BaseModel):
    blob_sha256: str
    ratio: str
    frame_index: int = 0
    work_item_id: str


class ScheduledVideo(BaseModel):
    """The finished video or reel a post goes out with (ADR-0008, ADR-0038): one per post."""

    blob_sha256: str
    ratio: str
    duration: float = Field(description="Seconds.")
    work_item_id: str = Field(description="The clip's or the reel's work item.")
    keyframe_sha256: str = Field(
        default="", description="A still to show as the thumbnail, when there is one."
    )


class ScheduledPost(BaseModel):
    campaign_id: str
    concept_id: str
    placement: str = Field(max_length=40, description="e.g. instagram_feed")
    channel: str = Field(max_length=40, description="The network: instagram, facebook, linkedin…")
    scheduled_at: datetime  # with the Singapore offset
    format: str
    hook: str = Field(max_length=300)
    caption: str = Field(max_length=2200)
    hashtags: list[str] = Field(default_factory=list[str])
    alt_text: str = Field(default="", max_length=250)
    images: list[ScheduledImage] = Field(default_factory=list[ScheduledImage])
    video: ScheduledVideo | None = Field(
        default=None, description="A finished video or reel for a reel or story placement."
    )
    state: PostState = "ready"
    publisher: Publisher = "manual_export"
    external_ref: str | None = Field(default=None, max_length=500, description="The published post's link.")
    note: str = Field(default="", max_length=300)
    by: str | None = None
