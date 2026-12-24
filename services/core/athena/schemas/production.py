"""Producing a post: request → PromptSpec → plate → composited Asset → QAReport (ADR-0012, ADR-0013,
ADR-0014, ADR-0037, ADR-0040, ADR-0047).

Two plate sources share one path. A **supplied** plate is the client's own photo, cropped to the
ratio. A **generated** plate comes from an image model: ``spec.compile`` turns the idea into a scene
(the only LLM call), brand constraints are merged mechanically, a pure renderer turns the spec into
the provider's payload, and the metered adapter runs it. Both are then composited with a template
from the base layout library and checked.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Ratio = Literal["1:1", "4:5", "9:16", "16:9"]
SIZES: dict[str, tuple[int, int]] = {
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
}
Language = Literal["en", "zh", "ms", "ta"]
Purpose = Literal["draft", "final"]
FrameRole = Literal["cover", "hook", "body", "proof", "offer", "cta"]
PostFormat = Literal["single_image", "carousel", "story_sequence"]
# ADR-0028: who pays for a generation call. "client" needs a client-connected account (Phase 3).
FundingSource = Literal["agency", "client", "person_higgsfield"]


class TextLayers(BaseModel):
    headline: str = Field(min_length=1, max_length=90)
    subline: str | None = Field(default=None, max_length=160)
    cta: str | None = Field(default=None, max_length=30)
    badge: str | None = Field(default=None, max_length=24, description='A short tag, e.g. "$58" or "New".')
    legal: str | None = Field(default=None, max_length=200)


class PostRequest(BaseModel):
    """What staff asked for: one post in one ratio, from a supplied photo or a generated image."""

    work_item_id: str
    # photo: a supplied photo; generate: a new image; plate: re-lay out an existing plate (free);
    # edit: an image-model edit of an existing plate (ADR-0054 "Edit with AI").
    source: Literal["photo", "generate", "plate", "edit"] = "photo"
    file_id: str | None = None  # the supplied photo
    ratio: Ratio
    family: str
    text: TextLayers
    language: Language = "en"
    offering: str | None = None
    # Generated plates (ADR-0012, ADR-0047)
    idea: str = Field(default="", max_length=600, description="What the image should show, in staff's words.")
    purpose: Purpose = "final"
    product_file_ids: list[str] = Field(default_factory=list[str], max_length=3)
    funding_source: FundingSource = "agency"
    funding_user_id: str | None = None  # person_higgsfield: whose plan pays, chosen by them
    # Carousels (ADR-0038): which frame this is, and the frame-1 work item of the same ratio whose
    # picture this frame takes as its continuity reference.
    frame_index: int = 0
    frame_count: int = 1
    frame_role: FrameRole | None = None
    continuity_of: str | None = None
    concept_id: str | None = None  # set when the post was planned in a campaign (ADR-0029)
    # Versions (ADR-0054): a later request for the same frame and ratio replaces the earlier one.
    version: int = 1
    supersedes: str | None = None  # the work item this version replaces
    plate_sha256: str | None = None  # for source plate and edit: the plate to start from
    edit_instruction: str = Field(default="", max_length=400)
    preset_id: str | None = None  # ADR-0048: make the plate with this Higgsfield template, by name
    preset_use: str = ""  # what for: one of the uses listed in config/preset_routes.yaml
    change_note: str = Field(default="", max_length=300)  # ADR-0054: what this version changed, for compare


class BrandTokens(BaseModel):
    """BrandKit values the compositor binds to template tokens (ADR-0040). Injected mechanically."""

    primary: str = "#111111"
    secondary: str = "#444444"
    accent: str = "#d4a017"
    background: str = "#ffffff"
    text: str = "#111111"
    heading_font: str = "Inter"
    body_font: str = "Inter"
    google_fonts: list[str] = Field(default_factory=list[str])
    logo_sha256: str | None = None
    logo_mime: str | None = None


class Reference(BaseModel):
    blob_sha256: str
    mime: str
    role: Literal["plate", "product", "style", "continuity", "edit"]
    note: str = Field(default="", max_length=160, description="What it shows, for the renderer to say.")


class PaletteEntry(BaseModel):
    hex: str = Field(pattern=r"^#[0-9a-f]{6}$")
    role: str
    name: str = Field(default="", max_length=40, description="A plain colour name, e.g. terracotta.")


class BrandConstraints(BaseModel):
    """Computed from the BrandKit by ``brand_constraints()``, never written by an LLM (ADR-0012)."""

    palette: list[PaletteEntry] = Field(default_factory=list[PaletteEntry])
    visual_style: str = Field(default="", max_length=400)
    dos: list[str] = Field(default_factory=list[str], max_length=12)
    donts: list[str] = Field(default_factory=list[str], max_length=12)
    no_logos: bool = True  # logos are composited (ADR-0013); the model must never draw one
    no_text: bool = True  # text is composited unless the spec opts in to in-image text


class SceneSpec(BaseModel):
    """What ``spec.compile`` decides (the LLM's whole output). Short, bounded decisions, not a prompt.

    It has no brand field on purpose: brand constraints are merged after the call (ADR-0012).
    """

    subject: str = Field(max_length=300, description="What or who is shown, and how it looks.")
    scene: str = Field(default="", max_length=300, description="Setting, props, time of day, place cues.")
    composition: str = Field(
        default="",
        max_length=300,
        description="Framing, camera angle, where the subject sits, negative space.",
    )
    lighting: str = Field(default="", max_length=160)
    style: str = Field(
        default="", max_length=200, description="Medium and art direction, e.g. editorial photo."
    )
    mood: str = Field(default="", max_length=120)
    avoid: list[str] = Field(default_factory=list[str], max_length=8)
    rationale: str = Field(default="", max_length=300, description="Why this fits the idea and the brand.")


class PresetBlock(BaseModel):
    """ADR-0048: the plate comes from a Higgsfield Marketing Studio preset, not from structured fields.
    Asked for by name by a person; product photos are Athena's own references, injected mechanically."""

    family: Literal["marketing_studio_image"] = "marketing_studio_image"
    preset_id: str
    label: str = ""
    use: str
    ratio: str
    ai_persona: bool = Field(default=False, description="An avatar or AI persona: labelled everywhere.")


class PromptSpec(BaseModel):
    """ADR-0012. For supplied plates only the ratio, text, template, brand and references are used."""

    media_source: Literal["supplied", "generated"]
    purpose: Purpose = "final"
    aspect_ratio: Ratio
    text_mode: Literal["composited", "in_image"] = "composited"
    text_layers: TextLayers
    language: Language = "en"
    template_family: str
    template_version: str
    brand: BrandTokens
    # ADR-0040: the client's extra CSS for this family, copied from the kit when the spec was made.
    layout_css: str = ""
    brand_library_version: int | None = None
    references: list[Reference] = Field(default_factory=list[Reference])
    # Generated plates
    idea: str = Field(default="", max_length=600)
    subject: str = Field(default="", max_length=300)
    scene: str = Field(default="", max_length=300)
    composition: str = Field(default="", max_length=400)
    lighting: str = Field(default="", max_length=160)
    style: str = Field(default="", max_length=300)
    mood: str = Field(default="", max_length=120)
    avoid: list[str] = Field(default_factory=list[str], max_length=16)
    safe_zones: list[str] = Field(
        default_factory=list[str], description="Areas to keep plain, where text and logo are composited."
    )
    brand_constraints: BrandConstraints | None = None
    funding_source: FundingSource = "agency"
    funding_user_id: str | None = None
    preset: PresetBlock | None = None  # ADR-0048: a preset route, only when a person asked for it
    attempt: int = 0  # 0 = first generation; 1 and 2 = fix-loop retries (ADR-0014)
    fix_notes: list[str] = Field(default_factory=list[str], description="What each retry changed, in words.")


class PreparedPlate(BaseModel):
    blob_sha256: str
    mime: str
    width: int
    height: int
    crop: tuple[int, int, int, int]  # x, y, width, height in the source, after EXIF rotation
    source_width: int
    source_height: int
    upscaled: bool = False
    plate_source: Literal["uploaded", "generated", "derived"] = "uploaded"


class GenerationRecord(BaseModel):
    """One image-model call, for provenance and the cost view (ADR-0005, ADR-0012, ADR-0020)."""

    provider: str
    model_id: str
    renderer: str  # e.g. gpt_image@1.0
    prompt: str
    size: str  # what the provider was asked for, e.g. 1088x1360 or 4:5 at 1K
    quality: str
    references: int
    input_tokens: int
    output_tokens: int
    cost_usd_micros: int
    funding_source: FundingSource
    duration_ms: int
    attempt: int
    skipped: list[str] = Field(default_factory=list[str], description="Models passed over, and why.")
    ai_persona: bool = False  # ADR-0048: an avatar or AI persona is in the picture


class Asset(BaseModel):
    """A finished image plus the layered manifest that lets it be re-laid out without regenerating."""

    blob_sha256: str
    mime: str = "image/png"
    width: int
    height: int
    aspect_ratio: Ratio
    plate_source: Literal["uploaded", "generated", "derived"]
    plate_sha256: str
    template_family: str
    template_version: str
    layers: dict[str, object]
    overflow: list[str] = Field(default_factory=list[str], description="Text slots that did not fit.")
    attempt: int = 0
    image_hash: str | None = None  # ADR-0060: fingerprint, compared with competitors' pictures


DefectCode = Literal[
    "off_palette",
    "text_mismatch",
    "anatomy",
    "product_drift",
    "ai_look",
    "pseudo_logo",
    "cluttered_safe_zone",
    "off_concept",
    "unsupported_claim",
    "safety",
    "too_small",
]
FixHint = Literal["spec_patch", "inpaint_region", "switch_provider", "rewrite_copy", "escalate", "none"]


class Defect(BaseModel):
    """ADR-0014: a typed, actionable finding. Minor defects are shown; major ones drive the fix loop."""

    code: DefectCode
    severity: Literal["minor", "major", "blocker"]
    evidence: str = Field(max_length=300)
    fix_hint: FixHint = "none"


class QACheck(BaseModel):
    name: str
    passed: bool
    advisory: bool = False
    detail: str = ""
    score: float | None = None


class QAReport(BaseModel):
    passed: bool
    checks: list[QACheck]
    attempt: int = 0
    defects: list[Defect] = Field(default_factory=list[Defect])


CriticCriterion = Literal["brand_adherence", "concept_fidelity", "ai_look", "pseudo_logo", "integration"]


class CriticScore(BaseModel):
    criterion: CriticCriterion
    score: int = Field(ge=1, le=5)
    evidence: str = Field(max_length=300)


class CriticDefect(BaseModel):
    code: Literal[
        "ai_look", "anatomy", "pseudo_logo", "off_concept", "product_drift", "text_mismatch", "safety"
    ]
    severity: Literal["minor", "major", "blocker"]
    evidence: str = Field(max_length=300)


class CriticReport(BaseModel):
    """The vision critic's answer (ADR-0014 check 6). A V-tier model not from the generator's family."""

    scores: list[CriticScore] = Field(max_length=5)
    defects: list[CriticDefect] = Field(default_factory=list[CriticDefect], max_length=6)
    summary: str = Field(default="", max_length=300)


class SetFrame(BaseModel):
    index: int
    work_item_id: str
    asset_artifact_id: str | None = None  # None when the frame did not produce an image
    state: str


class AssetSet(BaseModel):
    """ADR-0038: the frames of one post in one ratio, in order. Single posts get a one-frame set.
    Immutable; replacing a frame makes a new version with the other frames unchanged."""

    format: PostFormat
    aspect_ratio: Ratio
    frames: list[SetFrame]
    concept_id: str | None = None  # the campaign post, when the set belongs to one
    language: str = "en"
    continuity: list[QACheck] = Field(default_factory=list[QACheck])


class AssetEditPlan(BaseModel):
    """What "Edit with AI" will do to one picture (ADR-0054 section 6). One of three typed changes."""

    kind: Literal["text_layout", "replace_photo", "edit_image"]
    headline: str | None = Field(default=None, max_length=90, description="New headline, or null to keep it.")
    subline: str | None = Field(default=None, max_length=160)
    cta: str | None = Field(default=None, max_length=30)
    badge: str | None = Field(default=None, max_length=24)
    template_family: str | None = Field(default=None, max_length=60, description="Another template, or null.")
    photo_file_id: str | None = Field(default=None, description="For replace_photo: the attached photo's id.")
    instruction: str = Field(
        default="", max_length=400, description="For edit_image: what to change in the picture."
    )
    summary: str = Field(max_length=300, description="What will change, for the person to confirm.")


def current_requests(requests: list[PostRequest]) -> list[PostRequest]:
    """The newest version of each frame: drop every request a later version replaced (ADR-0054)."""
    replaced = {r.supersedes for r in requests if r.supersedes}
    return [r for r in requests if r.work_item_id not in replaced]


# --- video (ADR-0008) ----------------------------------------------------------------------------


class VideoRequest(BaseModel):
    """What staff asked for: one picture brought to life as a short clip (a Reel or a Story)."""

    work_item_id: str
    source_item_id: str = Field(description="The finished picture whose plate is the first frame.")
    keyframe_sha256: str
    ratio: Ratio
    motion: str = Field(min_length=3, max_length=600, description="How the scene moves, in plain words.")
    duration: int = Field(default=5, ge=3, le=15)
    purpose: Purpose = "final"
    sound: bool = Field(default=False, description="Generated sound on the clip (priced by Higgsfield).")
    funding_source: FundingSource = "agency"
    concept_id: str | None = None
    # ADR-0038: a shot of a multi-shot reel. Such clips belong to the reel, not to the picture.
    reel_id: str | None = None
    shot_index: int = 0


class VideoJob(BaseModel):
    """ADR-0008: a submitted image-to-video request, waiting at the provider."""

    request_id: str
    status_url: str
    model: str
    endpoint: str
    seconds: int
    cost_usd_micros: int  # Higgsfield's estimate for this exact request (ADR-0064)
    submitted_at: datetime


class VideoAsset(BaseModel):
    blob_sha256: str
    mime: str = "video/mp4"
    duration: int
    ratio: str
    keyframe_sha256: str
    model: str
    request_id: str
    cost_usd: float


# --- multi-shot reels (ADR-0038) -----------------------------------------------------------------

Transition = Literal["cut", "fade"]


class ReelShot(BaseModel):
    """One shot of a reel: a finished frame of the post, brought to life as a clip."""

    index: int
    source_item_id: str = Field(description="The finished frame whose picture is the shot's first frame.")
    video_item_id: str = Field(description="The clip's work item.")
    motion: str = Field(min_length=3, max_length=600)
    duration: int = Field(ge=3, le=15)


class ReelRequest(BaseModel):
    """What staff asked for: several frames of one post cut together as one reel."""

    work_item_id: str = Field(description="The reel's own work item; it waits for every shot.")
    ratio: Ratio
    shots: list[ReelShot] = Field(min_length=2, max_length=10)
    transition: Transition = "fade"
    purpose: Purpose = "draft"
    funding_source: FundingSource = "agency"
    concept_id: str | None = None
    # A shot that stopped is made again as a new version of this request (immutable, ADR-0005): the
    # same reel, the stopped shot pointing at a new clip, every other shot unchanged.
    version: int = Field(default=1, ge=1)
    # ADR-0038: an end card, the last shot's finished frame held still (its picture at request time).
    end_card_item_id: str | None = None
    end_card_sha256: str | None = None


class ReelAsset(BaseModel):
    """The assembled reel: shots joined in order with the template's transition (ADR-0038)."""

    blob_sha256: str
    mime: str = "video/mp4"
    duration: float
    ratio: str
    shots: int
    transition: Transition
    checks: list[QACheck] = Field(default_factory=list[QACheck])
    cost_usd: float = Field(description="What the shots cost at Higgsfield; assembling costs nothing.")
    end_card: bool = False


class PresetBatch(BaseModel):
    """ADR-0048: up to eight candidate plates from one Ads Studio request, for "more options".
    Choosing one starts an ordinary picture from that plate: compositing, QA and claims as always."""

    request_id: str
    brief: str
    candidates: list[str] = Field(
        description="Stored plate blobs (sha256), in the order Higgsfield gave them."
    )
    cost_usd_micros: int
    renderer: str
    source_item_id: str


class BatchRequest(BaseModel):
    """ADR-0048: ask for more options for one finished picture, as one Ads Studio request."""

    work_item_id: str = Field(description="The batch's own work item.")
    source_item_id: str = Field(description="The picture the options are for.")
    count: int = Field(ge=1, le=8)
    use: str
    ratio: Ratio
    brand_name: str = ""
    audience: str = ""
