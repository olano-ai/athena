"""Campaign planning artifacts (ADR-0029, ADR-0038, ADR-0039, ADR-0015).

From the confirmed Brief: CreativeDirections → (strategy pick, by a person) → CampaignStrategy →
ContentCalendar → Concepts, each with PostCopy per placement, all before Gate 1. LLM outputs are
the ``*Draft`` models; brand rules, mandatory lines and dates are merged mechanically.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from athena.schemas.brief import Channel

# --- strategy -----------------------------------------------------------------------------------


class Direction(BaseModel):
    lens: str = Field(max_length=40)
    name: str = Field(max_length=60, description="A short name staff can refer to.")
    big_idea: str = Field(max_length=300, description="The single idea the whole campaign carries.")
    tone: str = Field(max_length=200)
    visual_direction: str = Field(max_length=400, description="What the pictures look like.")
    sample_headlines: list[str] = Field(default_factory=list[str], max_length=3)
    why_it_fits: str = Field(default="", max_length=300, description="Grounded in the brief and the brand.")
    emotion: str = Field(default="", max_length=60, description="The feeling the posts leave (ADR-0062).")
    message: str = Field(default="", max_length=200, description="What the viewer takes away.")


class AudienceView(BaseModel):
    who: str = Field(max_length=300)
    cares_about: list[str] = Field(default_factory=list[str], max_length=5)
    where_they_scroll: list[str] = Field(default_factory=list[str], max_length=5)


class StrategyAlignment(BaseModel):
    """ADR-0062: brand, audience, emotion and message, agreed before the creative directions.

    Written by ``strategy.align`` and confirmed (or edited) by a person at ``awaiting_alignment``;
    an edit is a new version authored by that person. Everything after it reads it."""

    positioning: str = Field(max_length=240, description="The brand's position, in one sentence.")
    brand_traits: list[str] = Field(default_factory=list[str], max_length=5)
    audience: AudienceView
    emotions: list[str] = Field(min_length=1, max_length=2, description="What the viewer should feel.")
    avoid_emotions: list[str] = Field(default_factory=list[str], max_length=3)
    think: str = Field(max_length=240, description="What the viewer should think afterwards.")
    do: str = Field(max_length=160, description="What the viewer should do afterwards.")
    stand_apart: str = Field(default="", max_length=300, description="How to differ from competitors.")
    edited_by: str | None = None


def alignment_text(a: StrategyAlignment) -> str:
    """The confirmed alignment as prompt text for the steps after it."""
    lines = [
        "\n\nAgreed alignment (confirmed by the team; every direction must fit it):",
        f"- Brand: {a.positioning}" + (f" Traits: {', '.join(a.brand_traits)}." if a.brand_traits else ""),
        f"- Audience: {a.audience.who}"
        + (f" They care about {', '.join(a.audience.cares_about)}." if a.audience.cares_about else "")
        + (
            f" They scroll on {', '.join(a.audience.where_they_scroll)}."
            if a.audience.where_they_scroll
            else ""
        ),
        f"- Make them feel: {', '.join(a.emotions)}"
        + (f". Never make them feel: {', '.join(a.avoid_emotions)}." if a.avoid_emotions else "."),
        f"- Afterwards they should think: {a.think} And do: {a.do}",
    ]
    if a.stand_apart:
        lines.append(f"- Stand apart: {a.stand_apart}")
    return "\n".join(lines)


class CreativeDirections(BaseModel):
    """The three most distinct directions, written by the pick call from one draft per lens."""

    directions: list[Direction] = Field(min_length=2, max_length=3)
    note: str = Field(default="", max_length=300, description="How they differ, for staff.")


class StrategyPick(BaseModel):
    """The person's choice at the strategy pick (ADR-0016, ADR-0029). Written by staff, not a model."""

    direction_index: int = Field(ge=0, le=2)
    blend_with: int | None = Field(default=None, ge=0, le=2)
    edits: str = Field(default="", max_length=1500)
    own_ideas: str = Field(default="", max_length=1500)
    picked_by: str = ""


class StepNotes(BaseModel):
    """The team's instructions for one regenerated plan step (ADR-0063). Written by staff, not a model."""

    step: str = Field(max_length=40)
    instructions: str = Field(default="", max_length=1500)
    by: str = ""
    from_run: str = ""  # the run this one was regenerated from


class ChannelRole(BaseModel):
    channel: str = Field(max_length=40)
    role: str = Field(max_length=200)


class StrategyDraft(BaseModel):
    audience: str = Field(max_length=400)
    proposition: str = Field(max_length=200, description="The single-minded proposition.")
    big_idea: str = Field(max_length=300)
    tone: str = Field(max_length=200)
    visual_direction: str = Field(max_length=400)
    channels: list[ChannelRole] = Field(default_factory=list[ChannelRole], max_length=8)
    funnel: str = Field(default="", max_length=300)
    kpis: list[str] = Field(default_factory=list[str], max_length=6)
    pillars: list[str] = Field(default_factory=list[str], max_length=5, description="Content themes.")
    emotion: str = Field(default="", max_length=60, description="The feeling the posts leave (ADR-0062).")
    message: str = Field(default="", max_length=200, description="What the viewer takes away.")


class CampaignStrategy(StrategyDraft):
    direction_name: str = ""
    mandatory: list[str] = Field(default_factory=list[str])  # from the Brief, verbatim
    avoid: list[str] = Field(default_factory=list[str])
    offer: str = ""


# --- calendar -----------------------------------------------------------------------------------


class Slot(BaseModel):
    id: str
    date: str  # ISO date
    channel: Channel
    ratios: list[str]
    moment: str | None = None
    theme: str = ""
    pillar: str = ""


class SlotTheme(BaseModel):
    slot_id: str
    theme: str = Field(max_length=160)
    pillar: str = Field(default="", max_length=60)


class SlotThemes(BaseModel):
    themes: list[SlotTheme] = Field(max_length=40)


class ContentCalendar(BaseModel):
    start: str
    end: str
    slots: list[Slot]
    moments: list[str] = Field(default_factory=list[str], description="Moments inside the dates.")
    notes: list[str] = Field(default_factory=list[str], description="What was trimmed or skipped, and why.")


# --- concepts and copy ----------------------------------------------------------------------------

FrameRoleName = Literal["cover", "hook", "body", "proof", "offer", "cta"]


class FrameBrief(BaseModel):
    role: FrameRoleName = "cover"
    headline: str = Field(max_length=90)
    subline: str = Field(default="", max_length=160)
    visual_note: str = Field(max_length=400, description="What the picture shows.")
    # ADR-0061: "film" is a shot the client films (a shot list for a reel they shoot): never generated,
    # composited or charged; production skips it and the export lists it in shot-list.txt.
    media: Literal["photo", "generate", "film"] = "generate"
    photo_id: str | None = Field(default=None, description="A media-library photo id, when media is photo.")


class ConceptDraft(BaseModel):
    slot_id: str
    hook: str = Field(max_length=120)
    angle: str = Field(max_length=300)
    format: Literal["single_image", "carousel"] = "single_image"
    frames: list[FrameBrief] = Field(min_length=1, max_length=5)
    template_family: str = Field(default="", max_length=60)
    cta: str = Field(default="", max_length=30)
    # ADR-0038: the planner proposes a reel cut from the post's frames, with its reason. Advice only:
    # nothing is made until a person asks at Gate 2. Additive with defaults, so stored concepts
    # without it still read and Concept stays schema version 1 (as in schemas/publishing.py).
    reel: bool = False
    reel_why: str = Field(default="", max_length=160)


class ConceptBatch(BaseModel):
    concepts: list[ConceptDraft] = Field(max_length=10)


class Concept(ConceptDraft):
    """A planned post, pinned to a calendar slot (ADR-0029). Validated mechanically after the call."""

    id: str
    date: str
    channel: str
    # ADR-0038: several frames planned for a story slot become a story sequence, set mechanically
    # after the call (the planner's own choices stay single image or carousel).
    format: Literal["single_image", "carousel", "story_sequence"] = "single_image"  # pyright: ignore[reportIncompatibleVariableOverride]
    ratios: list[str]
    notes: list[str] = Field(default_factory=list[str], description="What Athena corrected, and why.")


class PlacementCopy(BaseModel):
    placement: str = Field(max_length=40)
    caption: str = Field(max_length=2200)
    hashtags: list[str] = Field(default_factory=list[str], max_length=15)
    alt_text: str = Field(default="", max_length=250)


class PostCopyDraft(BaseModel):
    placements: list[PlacementCopy] = Field(min_length=1, max_length=4)


class LintFinding(BaseModel):
    rule: str
    detail: str


class PostCopy(BaseModel):
    """ADR-0039: the copy for one concept, per placement, linted before Gate 1."""

    concept_id: str
    placements: list[PlacementCopy]
    lint: list[LintFinding] = Field(default_factory=list[LintFinding])
    rewritten: bool = False


# --- gates (ADR-0016, ADR-0042) -------------------------------------------------------------------

GateAction = Literal["approve", "reject", "edit", "request_changes"]
# Why a post was rejected (ADR-0016), optional; they feed the feedback store later (ADR-0026).
RejectReason = Literal["off_brand", "wrong_message", "quality", "not_relevant"]


Stage = Literal["internal", "client"]
DecisionChannel = Literal["app", "link", "email", "document", "meeting"]


class GateDecision(BaseModel):
    """A decision on one concept at a gate and stage (ADR-0016, ADR-0042). Immutable; the latest per
    concept, gate and stage counts. Client decisions record how they reached us and their words."""

    gate: Literal[1, 2]
    concept_id: str
    action: GateAction
    comment: str = Field(default="", max_length=2000)
    by: str = ""
    stage: Stage = "internal"
    channel: DecisionChannel = "app"
    quote: str = Field(default="", max_length=2000)
    round: int | None = None
    reasons: list[RejectReason] = Field(default_factory=list[RejectReason], max_length=4)
    # ADR-0054: the client's own files this decision came from (upload ids), e.g. a marked-up PDF.
    source_files: list[str] = Field(default_factory=list[str], max_length=10)


class FeedbackItem(BaseModel):
    concept_id: str
    decision: Literal["approve", "request_changes", "reject"]
    quote: str = Field(max_length=2000)
    summary: str = Field(default="", max_length=300)
    verified: bool = Field(
        default=True, description="Set by Athena: false when the quote is not in the feedback."
    )


class FeedbackReading(BaseModel):
    """feedback.extract (ADR-0054): proposed client decisions, each with the client's own words."""

    items: list[FeedbackItem] = Field(default_factory=list[FeedbackItem], max_length=40)
    unmatched: list[str] = Field(default_factory=list[str], max_length=20)


class ExportPackage(BaseModel):
    """ADR-0043 manual_export: one ZIP of the approved posts, captions and the calendar."""

    blob_sha256: str
    filename: str
    posts: int
    files: list[str]


# --- multilingual copy (ADR-0041) -------------------------------------------------------------------


class FrameText(BaseModel):
    headline: str = Field(max_length=90)
    subline: str = Field(default="", max_length=160)


class LocalisedDraft(BaseModel):
    """What ``copy.localise`` writes: the post adapted into one language, field by field."""

    frames: list[FrameText] = Field(
        min_length=1, max_length=5, description="On-picture text, frame by frame."
    )
    placements: list[PlacementCopy] = Field(min_length=1, max_length=4)


class FeelRisk(BaseModel):
    placement: str
    emotion: str = Field(description="One of the feelings to avoid, copied exactly.")
    why: str = Field(max_length=240, description="The words that risk it, and how.")


class FeelCheck(BaseModel):
    """What ``copy.feel`` finds: captions that risk a feeling the alignment says to avoid (ADR-0062)."""

    risks: list[FeelRisk] = Field(default_factory=list[FeelRisk], max_length=6)


class BackCheck(BaseModel):
    """What ``copy.backcheck`` finds when it reads the adapted copy back into English."""

    back_translation: str = Field(max_length=4000)
    added: list[str] = Field(
        default_factory=list[str], max_length=10, description="Facts, numbers or offers added."
    )
    missing: list[str] = Field(default_factory=list[str], max_length=10, description="Ones left out.")


class LocalisedCopy(BaseModel):
    """A post's copy in another language (ADR-0041), adapted from the English and back-checked."""

    concept_id: str
    language: Literal["zh", "ms", "ta"]
    frames: list[FrameText]
    placements: list[PlacementCopy]
    back_check: BackCheck
    repaired: bool = False
    lint: list[LintFinding] = Field(default_factory=list[LintFinding])
    reviewed_locale: bool = False  # a native speaker has reviewed this locale's pack and glossary


# --- research (ADR-0010) ---------------------------------------------------------------------------


class WebSource(BaseModel):
    """One thing research read, kept so every finding can point at where it came from."""

    id: str
    title: str = Field(max_length=300)
    url: str = Field(max_length=1000)
    excerpt: str = Field(default="", max_length=1200)
    query: str = Field(default="", max_length=200)
    retrieved_at: str  # ISO date


class FollowUp(BaseModel):
    queries: list[str] = Field(default_factory=list[str], max_length=4, description="Short web searches.")


class Competitor(BaseModel):
    name: str = Field(max_length=120)
    positioning: str = Field(default="", max_length=300)
    offers: str = Field(default="", max_length=300)
    source_ids: list[str] = Field(default_factory=list[str], max_length=4)


class Finding(BaseModel):
    text: str = Field(max_length=300)
    source_ids: list[str] = Field(default_factory=list[str], max_length=4)


class ResearchAngle(BaseModel):
    insight: str = Field(max_length=300)
    why_now: str = Field(default="", max_length=200)
    source_ids: list[str] = Field(default_factory=list[str], max_length=4)
    risk: str = Field(default="", max_length=200)


class ResearchDraft(BaseModel):
    """What ``research.synthesize`` writes; every finding cites source ids it was given."""

    market_snapshot: str = Field(max_length=800)
    competitors: list[Competitor] = Field(default_factory=list[Competitor], max_length=6)
    audience_language: list[Finding] = Field(default_factory=list[Finding], max_length=8)
    trends: list[Finding] = Field(default_factory=list[Finding], max_length=8)
    risks: list[str] = Field(
        default_factory=list[str], max_length=6, description="Claims we cannot make (ADR-0060)."
    )
    angles: list[ResearchAngle] = Field(default_factory=list[ResearchAngle], max_length=10)


class KeywordDemand(BaseModel):
    """ADR-0010: a phrase people search for on Google Singapore and how often (DataForSEO, monthly)."""

    keyword: str
    seed: str
    monthly_searches: int | None = None
    cpc_usd: float | None = None
    competition: str | None = None  # LOW, MEDIUM or HIGH for Google Ads
    intent: str | None = None  # informational, commercial, transactional or navigational


class ResearchBrief(ResearchDraft):
    sources: list[WebSource] = Field(default_factory=list[WebSource])
    # Filled by code from DataForSEO, never by a model; empty when no DataForSEO login is set.
    search_demand: list[KeywordDemand] = Field(default_factory=list[KeywordDemand])
    dropped: int = 0  # findings removed because they cited no source we have
    degraded: str | None = None  # why research ran with less than planned
