"""The signed client review link (ADR-0042): what staff manage and what the client sees.

``ReviewPage`` is deliberately small. It carries only posts the team has approved at this gate and
only what a client may see: the picture, the words, their own earlier decision. It never carries a
cost, a model, a QA detail, an internal rejection or comment, or anything of another client.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

LinkStatus = Literal["active", "expired", "revoked", "closed"]


class ClientLinksSettings(BaseModel):
    """The switch in Settings and why it may not be on yet."""

    enabled: bool = Field(description="The setting itself (console value, else ATHENA_CLIENT_LINKS_ENABLED).")
    usable: bool = Field(description="Links work right now: switched on and a signing key is set.")
    can_sign: bool
    note: str = Field(description="Plain words on why links are off or what is missing.")
    updated_by: str | None = None


class ClientLinksIn(BaseModel):
    enabled: bool


class ReviewLinkIn(BaseModel):
    label: str = Field(min_length=1, max_length=120, description="Who it is for, e.g. the reviewer's name.")
    email: str | None = Field(default=None, max_length=200)
    days: int = Field(default=7, ge=1, le=30)


class ReviewLinkOut(BaseModel):
    id: str
    gate: Literal[1, 2]
    label: str
    email: str | None = None
    status: LinkStatus
    created_by: str
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None
    last_viewed_at: datetime | None = None
    views: int = 0
    items: int = 0  # posts on the link right now
    decided: int = 0  # of those, the ones the client has decided
    url: str | None = Field(default=None, description="Copy this. Absent once the link no longer works.")


class ReviewLinks(BaseModel):
    """The links of a campaign's current gate, with whether new ones can be made."""

    enabled: bool
    can_create: bool
    note: str = ""  # why not, in plain words
    gate: Literal[1, 2] | None = None
    links: list[ReviewLinkOut] = Field(default_factory=list[ReviewLinkOut])


class ReviewFrame(BaseModel):
    headline: str
    subline: str = ""
    photo_url: str | None = None
    # ADR-0061: the shot the client is asked to film. Set only for those frames; the planner's notes
    # for pictures Athena makes stay internal.
    to_film: str | None = None


class ReviewPicture(BaseModel):
    ratio: str
    frame_index: int
    url: str
    language: str = "en"


class ReviewCopy(BaseModel):
    placement: str
    caption: str
    hashtags: list[str] = Field(default_factory=list[str])


class ReviewItem(BaseModel):
    id: str  # the post's id within this run
    date: str
    channel: str
    hook: str
    format: str
    frames: list[ReviewFrame]
    copy_: list[ReviewCopy] = Field(default_factory=list[ReviewCopy], alias="copy")
    pictures: list[ReviewPicture] = Field(default_factory=list[ReviewPicture])
    decision: Literal["approve", "reject"] | None = None  # the client's own, if any
    comment: str = ""  # the client's own words

    model_config = {"populate_by_name": True}


class ReviewPage(BaseModel):
    client_name: str
    campaign_name: str
    gate: Literal[1, 2]
    stage_title: str  # "Concepts" or "Finished posts"
    reviewer: str
    expires_at: datetime
    open: bool  # false once the agency has moved the campaign on: view only
    items: list[ReviewItem]
    waiting: int  # posts without a decision yet


class ReviewDecisionIn(BaseModel):
    action: Literal["approve", "reject"]
    comment: str = Field(default="", max_length=2000)
