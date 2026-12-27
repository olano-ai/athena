"""Request and response bodies of the internal API."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from athena.schemas.brand import (
    BrandKit,
    ColourCandidate,
    CompanyProfile,
    CompetitorEvidence,
    CompetitorPick,
    FontCandidate,
    LibraryDiff,
    LogoCandidate,
    OfferingKit,
    SocialProfile,
    SourceLink,
)
from athena.schemas.brief import Brief, BriefDraft
from athena.schemas.planning import (
    CampaignStrategy,
    Concept,
    ContentCalendar,
    CreativeDirections,
    LocalisedCopy,
    PostCopy,
    ResearchBrief,
    StepNotes,
    StrategyAlignment,
    StrategyPick,
)
from athena.schemas.production import (
    FrameRole,
    FundingSource,
    Language,
    PostFormat,
    Purpose,
    QACheck,
    QAReport,
    Ratio,
    TextLayers,
)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=80, description="The person's email address.")
    password: str = Field(min_length=1, max_length=256)


PASSWORD_MIN = 10


class SetupRequest(BaseModel):
    """ADR-0080: the first admin of a fresh install, from the setup screen."""

    email: str = Field(min_length=3, max_length=80, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    display_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=PASSWORD_MIN, max_length=256)


class AccountLinkInfo(BaseModel):
    """What an invite or reset link is for, so the page can greet the person before they choose."""

    email: str
    display_name: str
    purpose: Literal["invite", "reset"]


class SetPasswordRequest(BaseModel):
    token: str = Field(min_length=16, max_length=200)
    password: str = Field(min_length=PASSWORD_MIN, max_length=256)


class Me(BaseModel):
    username: str
    display_name: str
    role: Literal["admin", "approver", "producer"]
    working_as: str | None = Field(default=None, description="The person's first name, for greetings.")
    view: Literal["client", "staff", "advanced"] = "staff"  # what this request may see (ADR-0033)


class AuthMethods(BaseModel):
    password: bool
    google: bool
    setup_needed: bool = Field(
        default=False, description="No admin exists yet: the sign-in page shows the setup screen (ADR-0080)."
    )


class Health(BaseModel):
    status: Literal["ok"]
    database: Literal["ok"]
    tenant: Literal["ok", "missing"] = "ok"  # ADR-0019: the connection carries the organisation


class ProviderStatus(BaseModel):
    """What staff may know about a provider credential. Never the value (ADR-0053)."""

    provider: str
    label: str
    used_for: str
    kind: Literal["api_key", "oauth"]
    env_var: str | None = None
    # Which key calls use right now (ADR-0053): DigitalOcean's, the one stored in Athena, or none.
    source: Literal["env", "console", "missing"]
    env_set: bool = False
    env_suffix: str | None = None
    stored: bool = False  # a key or login is stored in Athena
    stored_readable: bool = True  # False when the server's encryption key changed since it was saved
    use_stored: bool = False  # when both exist: True uses Athena's, False uses DigitalOcean's
    keyless: bool = False  # works without any key (free, rate-limited)
    account_label: str | None = None
    suffix: str | None = None
    set_by: str | None = None
    set_at: datetime | None = None
    checked: bool | None = None
    check_note: str | None = None
    can_store: bool


class SetKeyRequest(BaseModel):
    value: str = Field(min_length=8, max_length=4000)


class KeyCheck(BaseModel):
    ok: bool | None
    note: str
    source: Literal["env", "console"] | None = None


class UseKeyRequest(BaseModel):
    use: Literal["env", "console"]


class WebSearchSettings(BaseModel):
    """How the assistant and research reach the web (ADR-0057)."""

    order: Literal["free_first", "paid_first", "paid_only"]
    source: Literal["default", "saved"] = Field(description="Saved in Settings, or App Platform's default.")
    has_key: bool = Field(description="A Parallel key is set, so the paid route is available.")
    updated_by: str | None = None
    updated_at: datetime | None = None


class WebSearchSettingsIn(BaseModel):
    order: Literal["free_first", "paid_first", "paid_only"] | None = Field(
        description="null goes back to App Platform's default (ATHENA_PARALLEL_FREE_FIRST, free first)."
    )


class DeviceLogin(BaseModel):
    """Show the link and the code; the subscriber approves in ChatGPT, then the app polls."""

    verification_url: str
    user_code: str
    device_auth_id: str
    interval: int


class DeviceLoginPoll(BaseModel):
    device_auth_id: str = Field(min_length=1, max_length=200)
    user_code: str = Field(min_length=1, max_length=40)


class DeviceLoginResult(BaseModel):
    status: Literal["pending", "connected"]
    provider: ProviderStatus | None = None


class ModelOption(BaseModel):
    ref: str
    provider: str
    label: str
    family: str
    usd_per_mtok_in: float
    usd_per_mtok_out: float
    checked: str
    capabilities: list[str]
    available: bool
    reasoning: list[Literal["low", "medium", "high"]] = Field(
        default_factory=list[Literal["low", "medium", "high"]]
    )


TaskName = Literal["T1", "T2", "T3", "CHAT", "CHAT_FAST", "V", "IMAGE", "VIDEO"]


class TaskRoute(BaseModel):
    task: TaskName
    label: str
    description: str
    needs: list[str]
    primary: str
    fallbacks: list[str]
    reasoning: Literal["low", "medium", "high"] | None = None
    source: Literal["default", "saved"]


class RoutingVersionInfo(BaseModel):
    id: int
    saved_by: str
    created_at: datetime
    note: str | None = None


class ModelSettings(BaseModel):
    catalogue: list[ModelOption]
    tasks: list[TaskRoute]
    current: RoutingVersionInfo | None = None
    history: list[RoutingVersionInfo]
    evaluated: bool = False  # no eval harness yet: every choice is "not evaluated yet" (ADR-0011)


class RouteChoice(BaseModel):
    primary: str = Field(min_length=3, max_length=200)
    fallbacks: list[str] = Field(default_factory=list, max_length=3)
    reasoning: Literal["low", "medium", "high"] | None = None


class SaveModelsRequest(BaseModel):
    routes: dict[TaskName, RouteChoice]
    note: str | None = Field(default=None, max_length=300)


class ClientIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    website_url: str | None = Field(default=None, max_length=500, pattern=r"^https?://[^\s]+$")
    instagram: str | None = Field(default=None, max_length=200)
    facebook: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=5000)
    round_allowance: int = Field(default=2, ge=0, le=20)
    round_outcome: Literal["include", "billable", "admin", "decline"] = "billable"
    client_review: Literal["none", "gate_2", "gate_1_and_2"] = "gate_2"
    # Auto mode (ADR-0034)
    auto_gate1: bool = False
    auto_gate1_hours: int = Field(default=24, ge=1, le=168)
    auto_gate2: bool = False
    auto_regenerate: bool = False
    languages: list[Literal["zh", "ms", "ta"]] = Field(
        default_factory=list[Literal["zh", "ms", "ta"]], max_length=3
    )


class StageAssignees(BaseModel):
    """ADR-0042: the staff who hold each review stage for a client (empty: anyone at the agency)."""

    internal: list[str] = Field(default_factory=list[str], max_length=10)  # app_user ids
    client: list[str] = Field(default_factory=list[str], max_length=10)  # who chases the client


class ClientPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    website_url: str | None = Field(default=None, max_length=500, pattern=r"^https?://[^\s]+$")
    instagram: str | None = Field(default=None, max_length=200)
    facebook: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=5000)
    round_allowance: int | None = Field(default=None, ge=0, le=20)
    round_outcome: Literal["include", "billable", "admin", "decline"] | None = None
    client_review: Literal["none", "gate_2", "gate_1_and_2"] | None = None
    auto_gate1: bool | None = None
    auto_gate1_hours: int | None = Field(default=None, ge=1, le=168)
    auto_gate2: bool | None = None
    auto_regenerate: bool | None = None
    languages: list[Literal["zh", "ms", "ta"]] | None = Field(default=None, max_length=3)
    links: list[SourceLink] | None = Field(default=None, max_length=20)  # ADR-0072
    stage_assignees: StageAssignees | None = None  # ADR-0042
    archived: bool | None = None


class Client(ClientIn):
    id: str
    archived: bool
    links: list[SourceLink] = Field(default_factory=list[SourceLink])  # ADR-0072
    stage_assignees: StageAssignees = Field(default_factory=lambda: StageAssignees())  # ADR-0042
    created_by: str | None = None
    created_at: datetime
    files: int = 0


class FileInfo(BaseModel):
    id: str
    filename: str
    kind: Literal["pdf", "pptx", "docx", "email", "text", "image", "video"]
    mime: str
    size: int
    purpose: Literal["brief", "feedback", "brand", "media"]
    refs: list[str]
    preview: str
    rights_attested: bool
    shows_people: bool | None = None
    people_consent: bool = False
    tags: list[str] = Field(default_factory=list[str])
    offering: str | None = None
    thumb_url: str | None = None  # a short-lived link, for images only
    source_url: str | None = None  # where an imported photo came from (ADR-0069)
    uploaded_by: str
    created_at: datetime


class FilePatch(BaseModel):
    """Describe a photo or clip in the media library (ADR-0037)."""

    tags: list[str] | None = Field(default=None, max_length=20)
    offering: str | None = Field(default=None, max_length=160)
    shows_people: bool | None = None
    people_consent: bool | None = None
    rights_attested: bool | None = None


class SignedUrl(BaseModel):
    url: str
    expires_in: int


# --- campaigns and briefs (ADR-0054) --------------------------------------------------------


class BriefRequest(BaseModel):
    """Start a campaign from the client's brief: pasted text and/or files already uploaded."""

    text: str = Field(default="", max_length=60_000)
    file_ids: list[str] = Field(default_factory=list[str], max_length=20)
    asset_ids: list[str] = Field(
        default_factory=list[str], max_length=40, description="Photos and videos for this campaign."
    )
    name: str | None = Field(default=None, max_length=200)


class BriefSourceFile(BaseModel):
    id: str
    filename: str
    refs: list[str]


class BriefReading(BaseModel):
    """How the draft was made: the model, the prompt, and what it cost."""

    prompt: str
    model: str
    cost_usd: float
    duration_ms: int
    unverified: int  # values with no quote found in the brief


class CampaignInfo(BaseModel):
    id: str
    client_id: str
    name: str
    status: Literal["brief_draft", "briefed"]
    created_by: str
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None
    deleted_by: str | None = None


class CampaignAssetInfo(BaseModel):
    file: FileInfo
    role: Literal["product", "reference", "other"]
    note: str | None = None


class PlanStart(BaseModel):
    """Start planning a briefed campaign. Dates default to the brief's; cadence to config/planning.yaml."""

    start: date | None = None
    end: date | None = None
    cadence: dict[str, int] = Field(default_factory=dict[str, int])
    research: bool = False  # ADR-0010: search the market before the directions (a few cents)
    # ADR-0061: the competitor findings this plan uses; left out, every finding of the latest read.
    competitors: CompetitorPick | None = None


class PickRequest(BaseModel):
    direction_index: int = Field(ge=0, le=2)
    blend_with: int | None = Field(default=None, ge=0, le=2)
    edits: str = Field(default="", max_length=1500)
    own_ideas: str = Field(default="", max_length=1500)


class RoundView(BaseModel):
    """A revision round (ADR-0054)."""

    number: int
    concept_ids: list[str]
    outcome: str
    status: str
    within_allowance: bool
    opened_by: str
    opened_at: datetime
    closed_at: datetime | None = None
    feedback: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])


class VideoClip(BaseModel):
    """A short clip made from a picture (ADR-0008)."""

    id: str
    state: str
    duration: int
    url: str | None = None
    cost_usd: float | None = None
    model: str | None = None
    error: str | None = None  # why it needs attention


class ConceptItem(BaseModel):
    """One made picture of a planned post: a frame in a ratio (after Gate 1)."""

    id: str
    ratio: str
    frame_index: int
    state: str
    url: str | None = None
    qa_passed: bool | None = None
    error: str | None = None
    version: int = 1
    previous_id: str | None = None
    previous_url: str | None = None  # ADR-0054: the picture this version replaced, to compare
    change: str | None = None  # what this version changed: the edit asked for, or "Made again"
    image_hash: str | None = None  # ADR-0060: the picture's fingerprint
    out_of_date: list[str] = Field(default_factory=list[str])  # why, after a brand change (ADR-0031)
    videos: list[VideoClip] = Field(default_factory=list[VideoClip])  # ADR-0008
    language: str = "en"  # ADR-0041: the language of its on-picture text
    can_regenerate: bool = False  # a generated picture, finished or stopped: a fresh one can be made
    regenerate_usd: float | None = None
    funding_source: str = "agency"  # ADR-0028: who pays; a plan that failed can continue on the agency


class CompetitorMatch(BaseModel):
    """A competitor post close to one of ours (ADR-0060): shown at the gates, never a block."""

    name: str
    url: str | None = None
    excerpt: str = ""
    score: float


class StepLogLine(BaseModel):
    """ADR-0067: one thing a step did: an AI model it asked, a retry, a fallback, an error."""

    title: str
    status: str
    note: str = ""
    started_at: datetime | None = None
    finished_at: datetime | None = None


class StepView(BaseModel):
    """One step of a plan's run as the progress panel shows it (latest attempt per step)."""

    step: str
    status: str  # queued | running | succeeded | failed | cancelled
    started_at: datetime | None = None
    finished_at: datetime | None = None
    done: int = 0
    total: int = 0
    note: str = ""
    items: list[str] = Field(default_factory=list[str])
    ai_calls: int = 0
    cost_usd: float = 0.0
    attempt: int = 0  # 0 the first time; more when the worker had to start it again
    log: list[StepLogLine] = Field(default_factory=list[StepLogLine])  # what it did, oldest first


class ReelShotInfo(BaseModel):
    """One shot of a reel: a frame of the post brought to life (ADR-0038)."""

    index: int
    source_item_id: str  # the finished frame
    clip_id: str  # the shot's own work item
    state: str
    duration: int
    motion: str
    error: str | None = None
    can_retry: bool = (
        False  # a stopped shot of a reel that is still open: POST .../retry makes just this one again
    )
    # ADR-0038, ADR-0063: the frame's finished picture changed after this shot was made from it.
    out_of_date: bool = False


class ReelInfo(BaseModel):
    """A multi-shot reel made from frames of one post (ADR-0038)."""

    id: str
    concept_id: str | None = None  # the campaign concept it was made from, when there is one
    state: str  # waiting | assembling | ready | needs_attention | cancelled
    ratio: str
    transition: str
    shots: list[ReelShotInfo]
    url: str | None = None
    duration: float | None = None
    cost_usd: float | None = None
    checks: list[QACheck] = Field(default_factory=list[QACheck])
    error: str | None = None
    steps: list[StepView] = Field(default_factory=list[StepView])  # ADR-0067: each shot, then the join
    # Why the reel no longer matches its frames, in plain words (ADR-0038): marked, never remade.
    out_of_date: list[str] = Field(default_factory=list[str])
    end_card: bool = False  # ends on the last frame held still (ADR-0038)


class ConceptView(BaseModel):
    concept: Concept
    gate1: str | None = None  # the latest internal decision at Gate 1
    gate2: str | None = None
    reasons: list[str] = Field(default_factory=list[str])  # why the latest internal decision rejected it
    client1: str | None = None  # the latest client decision at Gate 1 (ADR-0042)
    client2: str | None = None
    client_quote: str | None = None  # the client's latest words about this post
    changes_requested: int = 0
    items: list[ConceptItem] = Field(default_factory=list[ConceptItem])
    copy_: PostCopy | None = Field(default=None, alias="copy")
    estimate_usd: float = 0.0
    photo_urls: dict[str, str] = Field(default_factory=dict[str, str], description="photo id → thumbnail")
    translations: list[LocalisedCopy] = Field(default_factory=list[LocalisedCopy])  # ADR-0041
    continuity: list[QACheck] = Field(default_factory=list[QACheck])  # ADR-0038: a carousel's set checks
    competitor_matches: list[CompetitorMatch] = Field(default_factory=list[CompetitorMatch])  # ADR-0060
    picture_matches: list[CompetitorMatch] = Field(default_factory=list[CompetitorMatch])  # ADR-0060
    # ADR-0038: reels cut from this post's finished frames, oldest first (made after Gate 1 approved it)
    reels: list[ReelInfo] = Field(default_factory=list[ReelInfo])
    # ADR-0038: several frames and a video placement, so it could be cut into a reel. Advice only.
    reel_suggested: bool = False
    # Who suggested it: the planner, with its reason (reel_why on the concept), or the frame rule.
    reel_source: Literal["planner", "rule"] | None = None

    model_config = {"populate_by_name": True}


class RerunOption(BaseModel):
    """A plan step that can be regenerated now (ADR-0063), or why not."""

    key: str
    label: str
    step: str
    allowed: bool
    reason: str = ""
    estimate_usd: float = 0.0
    only: bool = False  # ADR-0063: can run alone, keeping the later steps' output (marked out of date)


class RerunRequest(BaseModel):
    step: str = Field(max_length=40)
    instructions: str = Field(default="", max_length=1500)
    only: bool = False  # this step only: keep the later steps' output and mark it out of date


class PlanView(BaseModel):
    run_id: str
    state: str
    created_at: datetime
    start: str
    end: str
    cost_usd: float
    error: str | None = None
    directions: CreativeDirections | None = None
    pick: StrategyPick | None = None
    strategy: CampaignStrategy | None = None
    calendar: ContentCalendar | None = None
    concepts: list[ConceptView] = Field(default_factory=list[ConceptView])
    estimate_usd: float = 0.0  # Gate 1: generated frames × ratios at the final ceiling
    export_url: str | None = None
    export_files: int = 0
    schedule_channels: list[str] = Field(default_factory=list[str])  # networks with posts to schedule
    hootsuite_channels: list[str] = Field(default_factory=list[str])  # those Hootsuite's import can take
    regulated: str | None = None  # ADR-0024: the client's regulated category, for the compliance reminder
    research: ResearchBrief | None = None  # ADR-0010
    alignment: StrategyAlignment | None = None  # ADR-0062: the latest version
    competitors: CompetitorEvidence | None = None  # ADR-0061: the findings pinned to this plan
    client_review: str = "gate_2"
    # ADR-0041: other languages the brief or the client asks for, and the price to adapt each post.
    languages_wanted: list[str] = Field(default_factory=list[str])
    localise_usd: float = 0.0
    rounds: list[RoundView] = Field(default_factory=list["RoundView"])
    round_allowance: int = 2
    steps: list[StepView] = Field(default_factory=list["StepView"])  # the run's steps, oldest first
    rerun: list[RerunOption] = Field(default_factory=list["RerunOption"])  # ADR-0063
    # ADR-0063/0031: steps whose input the team edited after they ran; they keep their output.
    out_of_date: list[str] = Field(default_factory=list[str])
    edited: list[str] = Field(default_factory=list[str])  # steps the team edited by hand
    regenerated: StepNotes | None = None  # what the team asked for when they last regenerated a step


class MonthView(BaseModel):
    """One month of an always-on campaign (ADR-0029)."""

    month: str
    run_id: str
    state: str
    started_by: str


ReviewDepth = Literal["none", "gate_2", "gate_1_and_2"]


class CampaignReview(BaseModel):
    """ADR-0042: what the client reviews for one campaign; null goes back to the client's setting."""

    client_review: ReviewDepth | None = None


class CampaignDetail(CampaignInfo):
    client_name: str
    mode: Literal["campaign", "always_on"] = "campaign"
    months: list[MonthView] = Field(default_factory=list[MonthView])
    brief_text: str
    files: list[BriefSourceFile]
    draft: BriefDraft | None = None
    reading: BriefReading | None = None
    brief: Brief | None = None
    brief_version: int | None = None
    assets: list[CampaignAssetInfo] = Field(default_factory=list[CampaignAssetInfo])
    plan: PlanView | None = None
    review_override: ReviewDepth | None = (
        None  # ADR-0042: this campaign's own choice; None follows the client
    )
    waiting_on: str | None = None  # ADR-0042: who holds the stage while the campaign waits for a person
    waiting_stage: Literal["internal", "client"] | None = None


class AddAssets(BaseModel):
    file_ids: list[str] = Field(min_length=1, max_length=40)
    role: Literal["product", "reference", "other"] = "product"
    note: str | None = Field(default=None, max_length=300)


class PastedText(BaseModel):
    """Raw text copied from anywhere (an email thread, a chat), kept as a file of the client."""

    title: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=60_000)
    purpose: Literal["brief", "feedback", "brand"] = "brief"


class TidyRequest(BaseModel):
    text: str = Field(min_length=1, max_length=60_000)


class SuggestRequest(BaseModel):
    """The brief as staff are editing it, so suggestions fit what is on screen."""

    brief: Brief


class ConfirmBrief(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    brief: Brief


# --- brand library (ADR-0009, ADR-0030) ----------------------------------------------------


class Library(BaseModel):
    brand_kit: BrandKit
    company: CompanyProfile
    offerings: list[OfferingKit] = Field(max_length=40)


class LibraryBuild(BaseModel):
    run_id: str
    state: str  # crawling | measuring | interpreting | awaiting_review | confirmed | failed | cancelled
    error: str | None = None
    crawler: Literal["firecrawl", "basic"] | None = None
    pages: list[str] = Field(default_factory=list[str])
    skipped: list[str] = Field(default_factory=list[str])
    cost_usd: float = 0
    started_at: datetime
    updated_at: datetime
    steps: list[StepView] = Field(
        default_factory=list[StepView], description="Each step of the build, with what it is doing."
    )


class Candidates(BaseModel):
    """What was measured, so staff can choose another colour, font or logo."""

    colours: list[ColourCandidate]
    fonts: list[FontCandidate]
    logos: list[LogoCandidate]
    questions: list[str] = Field(default_factory=list[str])


class BrandLibraryView(BaseModel):
    client_id: str
    website_url: str | None
    build: LibraryBuild | None = None
    draft: Library | None = None
    candidates: Candidates | None = None
    confirmed: Library | None = None
    diff: LibraryDiff | None = None  # draft against the confirmed library, after a refresh
    version: int | None = None
    confirmed_by: str | None = None
    confirmed_at: datetime | None = None
    logo_url: str | None = None
    social: list[SocialProfile] = Field(default_factory=list[SocialProfile])
    relaid_out: int = 0  # pictures re-laid out for free after this save (ADR-0031)


class ConfirmLibrary(BaseModel):
    library: Library


# --- posts from supplied media (ADR-0037, ADR-0040) ----------------------------------------


class LayoutFamily(BaseModel):
    name: str
    version: str
    label: str
    description: str
    ratios: list[str]


class FrameIn(BaseModel):
    """One frame of a carousel (ADR-0038): its own picture and text."""

    source: Literal["photo", "generate"] = "photo"
    file_id: str | None = None
    idea: str = Field(default="", max_length=600)
    product_file_ids: list[str] = Field(default_factory=list[str], max_length=3)
    role: FrameRole | None = None
    text: TextLayers


class PostSetRequest(BaseModel):
    """Posts from one of the client's photos (``source: photo``) or from an idea (``source: generate``).
    With ``frames``, a carousel: each frame has its own picture and text, in every chosen ratio."""

    source: Literal["photo", "generate"] = "photo"
    file_id: str | None = None
    ratios: list[Ratio] = Field(min_length=1, max_length=4)
    family: str = Field(min_length=1, max_length=60)
    text: TextLayers
    language: Language = "en"
    offering: str | None = Field(default=None, max_length=160)
    # Generation (ADR-0012, ADR-0047, ADR-0028)
    idea: str = Field(default="", max_length=600)
    purpose: Purpose = "final"
    product_file_ids: list[str] = Field(default_factory=list[str], max_length=3)
    funding_source: FundingSource = "agency"
    confirm_plan_spend: bool = Field(
        default=False, description="For person_higgsfield: they saw it spends their Higgsfield credits."
    )
    preset_id: str | None = Field(default=None, max_length=120)  # ADR-0048: a Higgsfield template, by name
    preset_use: str = Field(default="", max_length=60)
    frames: list[FrameIn] = Field(default_factory=list[FrameIn], max_length=10)


class GenerationDetail(BaseModel):
    """Which model made a plate and what it cost; shown by role (ADR-0033)."""

    provider: str | None = None  # Advanced view only
    model: str | None = None  # Advanced view only
    renderer: str | None = None  # Advanced view only
    quality: str
    cost_usd: float
    duration_ms: int
    attempt: int
    prompt: str | None = None  # Advanced view only
    skipped: list[str] = Field(default_factory=list[str])
    fix_notes: list[str] = Field(default_factory=list[str])


class BatchCandidate(BaseModel):
    index: int
    url: str


class BatchInfo(BaseModel):
    """More options for a picture from Higgsfield's Ads Studio (ADR-0048)."""

    id: str
    state: str  # generating | ready | needs_attention | cancelled
    count: int
    candidates: list[BatchCandidate] = Field(default_factory=list[BatchCandidate])
    cost_usd: float | None = None
    error: str | None = None
    steps: list[StepView] = Field(default_factory=list[StepView])


class PostItem(BaseModel):
    id: str
    ratio: str
    state: str  # compiling | preparing | generating | qa | fixing | ready | needs_attention | ...
    url: str | None = None
    width: int | None = None
    height: int | None = None
    family: str | None = None
    plate_source: Literal["uploaded", "generated", "derived"] | None = None
    can_regenerate: bool = False  # a generated picture, finished or stopped: a fresh one can be made
    regenerate_usd: float | None = None  # what a fresh picture may cost, shown before it is made
    attempt: int = 0
    frame_index: int = 0
    frame_role: str | None = None
    headline: str = ""
    version: int = 1
    previous_id: str | None = None
    previous_url: str | None = None  # ADR-0054: the picture this version replaced, to compare
    change: str | None = None  # what this version changed: the edit asked for, or "Made again"
    qa: QAReport | None = None
    generation: GenerationDetail | None = None
    error: str | None = None
    out_of_date: list[str] = Field(default_factory=list[str])  # why, after a brand change (ADR-0031)
    videos: list[VideoClip] = Field(default_factory=list[VideoClip])  # ADR-0008
    steps: list[StepView] = Field(default_factory=list[StepView])  # ADR-0067: how it is being made
    funding_source: str = "agency"  # ADR-0028: who pays; a plan that failed can continue on the agency
    ai_persona: bool = False  # ADR-0048: an avatar or AI persona is in the picture
    preset_label: str | None = None  # ADR-0048: the Higgsfield template that made the plate
    batches: list[BatchInfo] = Field(default_factory=list[BatchInfo])  # ADR-0048: more options


class SetView(BaseModel):
    """One ratio of a post: its frames in order and the set-level checks (ADR-0038)."""

    ratio: str
    item_ids: list[str]
    continuity: list[QACheck] = Field(default_factory=list[QACheck])


class PostSet(BaseModel):
    id: str
    client_id: str
    state: str  # producing | review | approved | cancelled
    source: Literal["photo", "generate"] = "photo"
    headline: str
    idea: str = ""
    family: str
    file_id: str | None = None
    purpose: Purpose = "final"
    cost_usd: float = 0.0
    format: PostFormat = "single_image"
    frame_count: int = 1
    created_by: str | None = None
    created_at: datetime
    items: list[PostItem]
    sets: list[SetView] = Field(default_factory=list[SetView])
    reels: list[ReelInfo] = Field(default_factory=list[ReelInfo])  # ADR-0038


class GenerationOption(BaseModel):
    ref: str
    label: str
    available: bool
    draft_usd: float | None = None  # None: above the ceiling or not renderable
    final_usd: float | None = None


class GenerationInfo(BaseModel):
    """Can this installation generate images, with what, and roughly at what price (ADR-0007, ADR-0047)."""

    available: bool
    note: str
    draft_usd: float | None
    final_usd: float | None
    draft_ceiling_usd: float
    final_ceiling_usd: float
    models: list[GenerationOption]


# --- the operations console's clients overview (ADR-0044) ----------------------------------


class ClientOverview(BaseModel):
    id: str
    name: str
    website_url: str | None
    initial: str
    needs: list[str]  # what the team should do next, most urgent first
    tone: Literal["action", "waiting", "ok"]  # action: someone must act; waiting: work in progress
    detail: str  # campaigns and posts, briefly
    month_spend_usd: float
    month_budget_usd: float | None
    gates_waiting: int = 0  # campaigns waiting for a person at a gate or a choice (ADR-0044)


class Overview(BaseModel):
    month: str
    clients: list[ClientOverview]
    need_you: int
    briefs_to_check: int
    posts_to_review: int
    gates_waiting: int = 0
    month_spend_usd: float
    month_budget_usd: float | None


# --- change propagation (ADR-0031) ----------------------------------------------------------------


class OutOfDateCause(BaseModel):
    key: str
    label: str
    action: Literal["relayout", "regenerate"]


class OutOfDateItem(BaseModel):
    work_item_id: str
    run_id: str
    campaign_id: str | None = None
    campaign_name: str | None = None
    post_set_id: str | None = None
    label: str
    ratio: str
    frame_index: int = 0
    url: str | None = None
    causes: list[OutOfDateCause]
    cost_usd: float
    funding_source: str


class OutOfDateGroup(BaseModel):
    key: str
    label: str
    count: int
    cost_usd: float


class OutOfDateView(BaseModel):
    client_id: str
    library_version: int | None = None
    items: list[OutOfDateItem] = Field(default_factory=list[OutOfDateItem])
    groups: list[OutOfDateGroup] = Field(default_factory=list[OutOfDateGroup])
    total_usd: float = 0.0
    by_funding: dict[str, float] = Field(default_factory=dict[str, float])
    kept: int = 0


class RegenerateRequest(BaseModel):
    """None regenerates every out-of-date picture ("Regenerate all")."""

    work_item_ids: list[str] | None = Field(default=None, max_length=200)
    confirm_total_usd: float = Field(ge=0, description="The total the person saw; it must still match.")


class KeepRequest(BaseModel):
    work_item_ids: list[str] = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=3, max_length=300)


class RegenerateResult(BaseModel):
    queued: int
    total_usd: float
    work_item_ids: list[str] = Field(default_factory=list[str])


# --- scheduling (ADR-0043) -------------------------------------------------------------------------


class ScheduledPostView(BaseModel):
    id: str  # the post's lineage: stable across versions
    version: int
    client_id: str
    client_name: str
    campaign_id: str
    campaign_name: str
    placement: str
    channel: str
    scheduled_at: datetime
    format: str
    hook: str
    caption: str
    hashtags: list[str] = Field(default_factory=list[str])
    alt_text: str = ""
    state: Literal["ready", "scheduled", "published", "failed", "cancelled", "needs_republish"]
    external_ref: str | None = None
    note: str = ""
    publisher: Literal["manual_export", "scheduler_csv", "meta_graph"] = "manual_export"
    thumb_url: str | None = None
    frames: int = 0
    has_video: bool = False  # the post goes out as a video or reel (ADR-0043)
    video_seconds: float | None = None
    overdue: bool = False
    updated_by: str | None = None
    updated_at: datetime


class ScheduleView(BaseModel):
    today: date  # in Singapore
    posts: list[ScheduledPostView] = Field(default_factory=list[ScheduledPostView])
    publishing_today: list[str] = Field(default_factory=list[str])  # ids of today's posts still to go
    overdue: int = 0


class PostStateIn(BaseModel):
    state: Literal["ready", "scheduled", "published", "failed", "cancelled"]
    external_ref: str | None = Field(default=None, max_length=500, description="The published post's link.")
    scheduled_at: datetime | None = None
    note: str = Field(default="", max_length=300)


class MonthStart(BaseModel):
    month: str = Field(pattern=r"^20\d\d-(0[1-9]|1[0-2])$", description="YYYY-MM")


# --- studio: pictures and videos outside a post, with spend attribution (ADR-0058) ----------------


class StudioSpendIn(BaseModel):
    """Whose work this is: none for the agency's own; a client; or a client's campaign."""

    client_id: str | None = None
    campaign_id: str | None = None


class StudioImageIn(StudioSpendIn):
    prompt: str = Field(min_length=3, max_length=4000)
    ratio: Literal["1:1", "4:5", "9:16", "16:9"] = "4:5"
    quality: Literal["draft", "final"] = "draft"
    reference_ids: list[str] = Field(
        default_factory=list[str],
        max_length=5,
        description="Assistant attachments or a client's image files.",
    )
    model: str | None = Field(
        default=None, description="An image model ref; default: Settings, Models order."
    )


class StudioVideoIn(StudioSpendIn):
    image_id: str = Field(description="The picture the clip starts from (a generated or attached picture).")
    prompt: str = Field(min_length=3, max_length=2000, description="The motion: what moves and how.")
    duration: int = Field(default=5, ge=2, le=15)
    quality: Literal["draft", "final"] = "draft"
    sound: bool = Field(default=False, description="Generated sound; Higgsfield prices it separately.")
    model: str | None = None


class StudioVideoPrice(BaseModel):
    """Higgsfield's own price for one exact clip request (ADR-0064); nothing was spent."""

    model: str
    label: str
    duration: int
    sound: bool
    usd: float
    priced_by: Literal["Higgsfield"] = "Higgsfield"


class StudioMedia(BaseModel):
    id: str
    filename: str
    kind: Literal["image", "video"]
    mime: str
    size: int
    url: str | None = None


class StudioJobView(BaseModel):
    id: str
    kind: Literal["image", "video"]
    status: Literal["running", "done", "failed"]
    prompt: str
    model: str
    estimate_usd: float
    cost_usd: float
    client_id: str | None = None
    campaign_id: str | None = None
    attributed_to: str = Field(description="The agency, a client, or a client and campaign.")
    error: str | None = None
    result: StudioMedia | None = None
    poll_seconds: int | None = Field(
        default=None, description="Look again after this many seconds while running."
    )
    created_at: datetime


class StudioModel(BaseModel):
    ref: str
    label: str
    available: bool
    draft_usd: float | None = None
    final_usd: float | None = None
    durations: list[int] = Field(default_factory=list[int])
    sound: bool = False


class StudioInfo(BaseModel):
    image_models: list[StudioModel]
    video_models: list[StudioModel]
    video_pricing: str = Field(
        default="Higgsfield prices each video when it is asked for (model, length and sound)."
    )
    agency_cap_usd: float | None = None
    agency_spent_usd: float
