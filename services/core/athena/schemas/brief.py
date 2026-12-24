"""The campaign brief, as read from the client's text and files (ADR-0054).

`brief.extract` returns a `BriefDraft`: every filled field quotes where it came from, and anything
the brief does not say becomes an open question instead of a guess. Staff then confirm it as a
`Brief` artifact. Quotes are checked mechanically against the source text: a quote that is not in
the source is dropped, and a field left without a source is flagged for staff to check.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Channel = Literal[
    "instagram_feed",
    "instagram_story",
    "instagram_reel",
    "facebook_feed",
    "facebook_story",
    "tiktok",
    "linkedin",
    "xiaohongshu",
    "other",
]
Language = Literal["en", "zh", "ms", "ta"]


class Source(BaseModel):
    """Where a value came from: the file (or "Brief text"), the page or slide, and the exact words."""

    file: str = Field(max_length=255)
    ref: str = Field(max_length=80, description='For example "PDF p.2", "PowerPoint slide 4", "Email".')
    quote: str = Field(max_length=400, description="The client's exact words, copied from the source.")


class Sourced(BaseModel):
    value: str = Field(max_length=1200)
    sources: list[Source] = Field(default_factory=list[Source], max_length=4)
    verified: bool = Field(
        default=True, description="Set by Athena, not the model: false when no quote was found in the source."
    )


class DatedItem(BaseModel):
    label: str = Field(
        max_length=200, description='What happens then, for example "First post" or "Promo ends".'
    )
    date: str = Field(
        max_length=40, description="ISO date (YYYY-MM-DD) when the brief gives one, else its words."
    )
    sources: list[Source] = Field(default_factory=list[Source], max_length=4)
    verified: bool = True


class ChannelItem(BaseModel):
    channel: Channel
    detail: str | None = Field(default=None, max_length=200, description='For example "3 posts a week".')
    sources: list[Source] = Field(default_factory=list[Source], max_length=4)
    verified: bool = True


class OpenQuestion(BaseModel):
    question: str = Field(max_length=300, description="A question for the client, in plain words.")
    why: str = Field(max_length=300, description="What we cannot plan without the answer.")


class BriefDraft(BaseModel):
    """What `brief.extract` read from a brief. Empty fields are fine; invented values are not."""

    campaign_name: Sourced | None = None
    objective: Sourced | None = None
    audience: Sourced | None = None
    offer: Sourced | None = Field(default=None, description="The product, service or promotion, with prices.")
    key_messages: list[Sourced] = Field(default_factory=list[Sourced], max_length=12)
    mandatory: list[Sourced] = Field(
        default_factory=list[Sourced], max_length=12, description="Must-haves: logos, legal lines, hashtags."
    )
    avoid: list[Sourced] = Field(default_factory=list[Sourced], max_length=12)
    dates: list[DatedItem] = Field(default_factory=list[DatedItem], max_length=20)
    channels: list[ChannelItem] = Field(default_factory=list[ChannelItem], max_length=12)
    languages: list[Language] = Field(default_factory=list[Language], max_length=4)
    budget: Sourced | None = None
    tone: Sourced | None = None
    open_questions: list[OpenQuestion] = Field(default_factory=list[OpenQuestion], max_length=12)


class Answer(BaseModel):
    question: str = Field(max_length=300)
    answer: str = Field(max_length=1200)


class Brief(BriefDraft):
    """The confirmed brief: the draft as staff edited it, plus the answers they already have."""

    answers: list[Answer] = Field(default_factory=list[Answer], max_length=12)


# --- AI help while staff check a brief -------------------------------------------------------

Basis = Literal["brief", "brand_library", "assumption"]
SuggestField = Literal["objective", "audience", "offer", "tone", "key_messages", "mandatory", "avoid"]


class SuggestedAnswer(BaseModel):
    question: str = Field(max_length=300, description="The open question, copied exactly.")
    answer: str = Field(max_length=600)
    basis: Basis = Field(description="Where the answer comes from. 'assumption' when it is a best guess.")
    source: str = Field(default="", max_length=200, description='E.g. "Brand library: audiences" or "Email".')


class SuggestedField(BaseModel):
    field: SuggestField
    value: str = Field(max_length=600)
    basis: Basis
    source: str = Field(default="", max_length=200)


class BriefSuggestions(BaseModel):
    """What `brief.suggest` proposes. Nothing is saved until staff accept it."""

    answers: list[SuggestedAnswer] = Field(default_factory=list[SuggestedAnswer], max_length=12)
    fields: list[SuggestedField] = Field(default_factory=list[SuggestedField], max_length=12)


class TidiedText(BaseModel):
    """What `brief.tidy` returns for pasted text: the same content, cleaned up."""

    title: str = Field(
        max_length=120, description="A short name for the text, e.g. 'Email from Mei Ling, 5 Nov'."
    )
    text: str = Field(max_length=20_000)
    removed: list[str] = Field(
        default_factory=list[str],
        max_length=10,
        description="What was taken out, e.g. 'signatures', 'quoted replies'.",
    )
