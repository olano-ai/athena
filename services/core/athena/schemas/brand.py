"""The brand library (ADR-0009, ADR-0030): crawl snapshot, measurements, and the library artifacts.

Pipeline: `ingest.crawl` → CrawlSnapshot; `brand.measure` (no LLM) → BrandMeasurements;
`brand.interpret` (T2) → BrandInterpretation, checked and split into BrandKit, CompanyProfile and
OfferingKits. The model may only choose colours, fonts and logos by candidate id, and every quote
must be found in the copy corpus; anything else is dropped or marked unverified.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, model_validator

# --- crawl and measurements ------------------------------------------------------------------


class CrawledPage(BaseModel):
    url: str
    title: str = ""
    description: str = ""
    markdown: str = ""
    og_image: str | None = None
    branding: dict[str, object] | None = None  # Firecrawl's measured brand profile, when available
    product: dict[str, object] | None = None  # structured product data (JSON-LD and the like)
    jsonld: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])
    links: list[str] = Field(default_factory=list[str])


class LogoColour(BaseModel):
    hex: str = Field(pattern=r"^#[0-9a-f]{6}$")
    share: float = Field(ge=0, le=1, description="Its share of the logo's own pixels or fills.")


class CrawlSnapshot(BaseModel):
    site: str
    crawler: Literal["firecrawl", "basic"]
    pages: list[CrawledPage]
    skipped: list[str] = Field(
        default_factory=list[str], description="Pages that could not be fetched, with why."
    )
    logo_url: str | None = None  # the logo whose colours were read, when it could be fetched
    logo_colours: list[LogoColour] = Field(default_factory=list[LogoColour], max_length=6)


class ColourCandidate(BaseModel):
    id: str
    hex: str = Field(pattern=r"^#[0-9a-f]{6}$")
    evidence: list[str] = Field(description='Where it was measured, e.g. "primary on the home page".')
    weight: float


class FontCandidate(BaseModel):
    id: str
    family: str
    evidence: list[str]
    google_font: bool = False


class LogoCandidate(BaseModel):
    id: str
    url: str
    evidence: list[str]
    score: float


class Snippet(BaseModel):
    """A piece of the client's own words: a heading, a paragraph, a product line."""

    id: str
    source: str = Field(description="Page URL, or the uploaded file and page.")
    text: str


class MeasuredProduct(BaseModel):
    id: str
    name: str
    url: str | None = None
    description: str | None = None
    price: str | None = None
    image: str | None = None


class BrandMeasurements(BaseModel):
    site: str
    colours: list[ColourCandidate]
    fonts: list[FontCandidate]
    logos: list[LogoCandidate]
    snippets: list[Snippet]
    products: list[MeasuredProduct]
    facts: dict[str, list[str]] = Field(
        default_factory=dict[str, list[str]],
        description="Phones, emails, addresses, social links, from the pages.",
    )
    word_count: int = 0


# --- what the model returns (brand.interpret) ------------------------------------------------

ColourRole = Literal["primary", "secondary", "accent", "neutral", "background", "text"]
FontRole = Literal["heading", "body", "accent"]


class ColourPick(BaseModel):
    candidate_id: str
    role: ColourRole


class FontPick(BaseModel):
    candidate_id: str
    role: FontRole


class Example(BaseModel):
    snippet_id: str
    quote: str = Field(max_length=300, description="Copied exactly from the snippet.")


class Evidenced(BaseModel):
    text: str = Field(max_length=400)
    snippet_ids: list[str] = Field(default_factory=list[str], max_length=4)
    verified: bool = Field(default=True, description="Set by Athena: false when no cited snippet exists.")


class Fact(BaseModel):
    label: str = Field(max_length=80, description='For example "Address", "Opening hours", "Founded".')
    value: str = Field(max_length=300)
    snippet_ids: list[str] = Field(default_factory=list[str], max_length=4)
    verified: bool = True


class AudienceNote(BaseModel):
    name: str = Field(max_length=80)
    description: str = Field(max_length=400)


class OfferingDraft(BaseModel):
    kind: Literal["product", "service"]
    name: str = Field(max_length=160)
    category: str | None = Field(default=None, max_length=120)
    description: str = Field(max_length=800)
    price: str | None = Field(default=None, max_length=80, description="As the site shows it, with currency.")
    benefits: list[str] = Field(default_factory=list[str], max_length=6)
    product_id: str | None = Field(default=None, description="The measured product it came from, if any.")
    snippet_ids: list[str] = Field(default_factory=list[str], max_length=6)
    verified: bool = True


class BrandInterpretation(BaseModel):
    colours: list[ColourPick] = Field(max_length=8)
    fonts: list[FontPick] = Field(max_length=4)
    logo_candidate_id: str | None = None
    tone_descriptors: list[str] = Field(
        max_length=6, description='For example "warm", "playful", "plain-spoken".'
    )
    tone_examples: list[Example] = Field(max_length=6)
    visual_style: str = Field(
        default="", max_length=600, description="Photography, illustration, mood, motifs."
    )
    dos: list[str] = Field(default_factory=list[str], max_length=8)
    donts: list[str] = Field(default_factory=list[str], max_length=8)
    company_name: str = Field(max_length=160)
    company_description: str = Field(max_length=800)
    usps: list[Evidenced] = Field(default_factory=list[Evidenced], max_length=6)
    facts: list[Fact] = Field(default_factory=list[Fact], max_length=12)
    audiences: list[AudienceNote] = Field(default_factory=list[AudienceNote], max_length=4)
    offerings: list[OfferingDraft] = Field(default_factory=list[OfferingDraft], max_length=20)
    questions: list[str] = Field(
        default_factory=list[str], max_length=5, description="What staff should ask the client to fill gaps."
    )


# --- the library artifacts --------------------------------------------------------------------

Origin = Literal["measured", "inferred", "uploaded", "user_edited"]


class BrandColour(BaseModel):
    hex: str = Field(pattern=r"^#[0-9a-f]{6}$")
    role: ColourRole
    origin: Origin = "measured"


class BrandFont(BaseModel):
    family: str = Field(max_length=120)
    role: FontRole
    google_font: bool = False
    origin: Origin = "measured"


class BrandLogo(BaseModel):
    source_url: str
    blob_sha256: str | None = None  # a copy in Athena's store, once downloaded
    mime: str | None = None
    origin: Origin = "measured"


class BrandKit(BaseModel):
    colours: list[BrandColour] = Field(max_length=10)
    fonts: list[BrandFont] = Field(max_length=4)
    logo: BrandLogo | None = None
    logo_missing: bool = False
    tone_descriptors: list[str] = Field(default_factory=list[str], max_length=8)
    tone_examples: list[Example] = Field(default_factory=list[Example], max_length=8)
    tone_low_confidence: bool = False
    visual_style: str = ""
    dos: list[str] = Field(default_factory=list[str], max_length=12)
    donts: list[str] = Field(default_factory=list[str], max_length=12)


class CompanyProfile(BaseModel):
    name: str = Field(max_length=160)
    description: str = Field(max_length=1200)
    website: str | None = None
    usps: list[Evidenced] = Field(default_factory=list[Evidenced], max_length=8)
    facts: list[Fact] = Field(default_factory=list[Fact], max_length=20)
    audiences: list[AudienceNote] = Field(default_factory=list[AudienceNote], max_length=6)
    social: list[str] = Field(default_factory=list[str], max_length=8)
    questions: list[str] = Field(
        default_factory=list[str], max_length=8, description="Gaps to ask the client about."
    )


class OfferingKit(OfferingDraft):
    """One product or service (ADR-0030). Photos and cut-outs are added in the media library."""

    image_url: str | None = None
    source_url: str | None = None


# --- what changed since the confirmed library ("Refresh from the website", ADR-0030) -----------

Change = Literal["added", "removed", "changed"]


class ColourChange(BaseModel):
    hex: str
    change: Change
    role: ColourRole | None = None  # in the new draft
    before: ColourRole | None = None  # in the confirmed library


class FontChange(BaseModel):
    family: str
    change: Change
    role: FontRole | None = None
    before: FontRole | None = None


class OfferingChange(BaseModel):
    name: str
    change: Change
    price: str | None = None
    before: str | None = None


class LibraryDiff(BaseModel):
    colours: list[ColourChange] = Field(default_factory=list[ColourChange])
    fonts: list[FontChange] = Field(default_factory=list[FontChange])
    logo_before: str | None = None
    logo_after: str | None = None
    logo_changed: bool = False
    offerings: list[OfferingChange] = Field(default_factory=list[OfferingChange])
    description_changed: bool = False

    @property
    def empty(self) -> bool:
        return not (
            self.colours or self.fonts or self.logo_changed or self.offerings or self.description_changed
        )


# --- public social profiles (owner's request, 2026-11-07; ADR-0009 "social handles" enrichment) --

Platform = Literal["instagram", "facebook", "tiktok", "linkedin"]

# ADR-0072: any link a client or competitor has, on any platform; a new platform is a new value here.
LinkPlatform = Literal[
    "website", "instagram", "facebook", "tiktok", "linkedin", "xiaohongshu", "youtube", "x", "shop", "other"
]
READABLE_PLATFORMS: frozenset[str] = frozenset({"instagram", "facebook"})  # read through Meta (ADR-0068)
# ADR-0072: read from the platform's public, logged-out pages in small volumes (athena.public_sources).
PUBLIC_PLATFORMS: frozenset[str] = frozenset({"tiktok", "youtube", "x", "linkedin", "xiaohongshu"})

_HOSTS: tuple[tuple[str, LinkPlatform], ...] = (
    ("instagram.com", "instagram"),
    ("facebook.com", "facebook"),
    ("fb.com", "facebook"),
    ("tiktok.com", "tiktok"),
    ("linkedin.com", "linkedin"),
    ("xiaohongshu.com", "xiaohongshu"),
    ("xhslink.com", "xiaohongshu"),
    ("youtube.com", "youtube"),
    ("youtu.be", "youtube"),
    ("x.com", "x"),
    ("twitter.com", "x"),
    ("shopee.sg", "shop"),
    ("lazada.sg", "shop"),
    ("amazon.sg", "shop"),
)


def platform_of(url: str) -> LinkPlatform:
    """The platform a URL belongs to, by its host; any other web address is a website."""
    from urllib.parse import urlsplit

    raw = url.strip()
    host = (urlsplit(raw if "://" in raw else f"https://{raw}").hostname or "").lower()
    for suffix, platform in _HOSTS:
        if host == suffix or host.endswith("." + suffix):
            return platform
    return "website" if "." in host else "other"


class SourceLink(BaseModel):
    """One place a client or competitor lives online (ADR-0072)."""

    platform: LinkPlatform = "other"
    url: str = Field(min_length=3, max_length=500)
    label: str = Field(default="", max_length=80)
    note: str = Field(default="", max_length=500, description="What this link is for, in the team's words.")


class Observation(BaseModel):
    """Something the team noticed about a competitor, kept in their words (ADR-0072)."""

    text: str = Field(min_length=1, max_length=1000)
    by: str = Field(default="", max_length=120)
    at: str = Field(default="", max_length=40)
    link: str | None = Field(default=None, max_length=500)


PostFormat = Literal["image", "carousel", "reel", "video"]
Pillar = Literal["educational", "personal_story", "promotional", "entertainment", "community"]


class SocialPost(BaseModel):
    url: str | None = None
    caption: str = Field(default="", max_length=2200)
    likes: int | None = None
    comments: int | None = None
    image_url: str | None = None
    # ADR-0061: the video file, when the source gives one (Meta's media_url). It expires, so a later
    # re-analysis may fall back to the cover.
    video_url: str | None = None
    image_hash: str | None = None  # ADR-0060: the picture's fingerprint, to show close matches at the gates
    posted_at: str | None = None
    # ADR-0061: what the source gives, None when it does not (never zero for "not shown").
    format: PostFormat | None = None
    shares: int | None = None
    saves: int | None = None
    views: int | None = None


class SocialInsights(BaseModel):
    """What the vision model reads from the public posts. Every claim names its basis."""

    themes: list[str] = Field(
        default_factory=list[str], max_length=8, description="Recurring subjects and formats."
    )
    visual_style: str = Field(default="", max_length=600)
    tone: str = Field(
        default="", max_length=400, description="How the captions speak, with a short quoted example."
    )
    posting_rhythm: str = Field(
        default="", max_length=200, description="E.g. 'about 3 posts a week, mostly weekdays'."
    )
    audience_signals: str = Field(
        default="", max_length=600, description="Who the content speaks to and who seems to engage."
    )
    engagement_notes: str = Field(
        default="", max_length=600, description="What gets the most likes or comments, if counts are visible."
    )
    what_works: list[str] = Field(
        default_factory=list[str], max_length=6, description="Ideas worth repeating in campaigns."
    )
    questions: list[str] = Field(
        default_factory=list[str], max_length=4, description="What to ask the client."
    )


class SocialProfile(BaseModel):
    platform: LinkPlatform
    handle: str = Field(max_length=120)
    url: str
    read_ok: bool = Field(description="False when the public page could not be read (login wall, private).")
    note: str = Field(default="", max_length=400, description="How it was read, or why it could not be.")
    display_name: str | None = None
    bio: str | None = Field(default=None, max_length=1000)
    followers: int | None = None
    following: int | None = None
    post_count: int | None = None
    recent_posts: list[SocialPost] = Field(default_factory=list[SocialPost], max_length=12)
    insights: SocialInsights | None = None
    checked_at: str = Field(description="ISO date.")


class LayoutKit(BaseModel):
    """A client's layout kit (ADR-0040): which base template families it uses, and how.

    Immutable and versioned like every artifact; the latest version is the client's kit. A designer
    adapts a base family for this client with extra CSS (``overrides``), applied after the family's
    own styles; the HTML and slots stay the base family's, so fit checks and QA keep working.
    """

    base_version: str = "1"
    excluded: list[str] = Field(default_factory=list[str], max_length=40)
    defaults: dict[str, str] = Field(
        default_factory=dict[str, str], description="Format (single_image, carousel) → family."
    )
    signature: str | None = Field(default=None, description="May exceed the variety limit.")
    overrides: dict[str, str] = Field(
        default_factory=dict[str, str],
        description="Family → the client's extra CSS, at most 4,000 characters each (checked on save).",
    )


# --- competitors' social content (ADR-0061) ---------------------------------------------------


# Networks a hand-entered post may come from: each post is kept with the competitor's account there.
HAND_PLATFORMS: frozenset[str] = frozenset(
    {"instagram", "facebook", "tiktok", "linkedin", "xiaohongshu", "youtube", "x"}
)


class HandPost(BaseModel):
    """A competitor post staff copied by hand (ADR-0061): only the counts they could see."""

    url: str = Field(min_length=12, max_length=400, description="The post's own https link.")
    caption: str = Field(default="", max_length=2200)
    posted_at: date | None = None
    format: PostFormat | None = Field(default="image", description="None: the format is unknown.")
    likes: int | None = Field(default=None, ge=0)
    comments: int | None = Field(default=None, ge=0)
    shares: int | None = Field(default=None, ge=0)
    saves: int | None = Field(default=None, ge=0)
    views: int | None = Field(default=None, ge=0)
    # The team's reading of the post, kept apart from the AI's (ADR-0061, from the social research panel).
    pillar: str | None = Field(
        default=None, max_length=80, description="The team's own pillar, in their words."
    )
    hook: str = Field(default="", max_length=200)
    breakdown: str = Field(
        default="", max_length=2000, description="Creative breakdown, in the team's words."
    )


class HandEntered(BaseModel):
    """What staff entered by hand for one competitor, and the day they looked."""

    checked_at: date
    followers: dict[LinkPlatform, Annotated[int, Field(ge=0)]] = Field(
        default_factory=dict[LinkPlatform, int],
        description="Followers per network, used when the read shows none.",
    )
    posts: list[HandPost] = Field(default_factory=list[HandPost], max_length=30)


class ManualAd(BaseModel):
    """An ad of a competitor's that staff found and pasted (ADR-0010's ``manual`` ad-library adapter)."""

    url: str = Field(
        default="", max_length=500, description="The ad's link in an ad library, or its landing page."
    )
    headline: str = Field(default="", max_length=200)
    text: str = Field(default="", max_length=2000, description="The ad's words, as shown.")
    started: date | None = None
    note: str = Field(default="", max_length=500, description="What the team noticed about it.")

    @model_validator(mode="after")
    def _something(self) -> Self:
        if not (self.url.strip() or self.headline.strip() or self.text.strip()):
            raise ValueError("An ad needs its link, its headline or its words.")
        if self.url.strip() and urlsplit(self.url.strip()).scheme not in ("http", "https"):
            raise ValueError("An ad's link must start with https://.")
        return self


class CompetitorHandle(BaseModel):
    """A competitor: its name, every link the team has for it, and what the team noticed (ADR-0072).

    ``platform`` and ``handle`` are the first version's single social account; when present they are
    kept and shown as the first link."""

    name: str = Field(min_length=1, max_length=120)
    platform: Platform | None = None
    handle: str = Field(default="", max_length=200)
    website: str | None = Field(default=None, max_length=300, description="ADR-0071: read with its products.")
    by_hand: HandEntered | None = None  # ADR-0061: posts on accounts Athena cannot read
    links: list[SourceLink] = Field(default_factory=list[SourceLink], max_length=8)
    observations: list[Observation] = Field(default_factory=list[Observation], max_length=20)
    ads: list[ManualAd] = Field(default_factory=list[ManualAd], max_length=20)  # ADR-0010, manual adapter

    def all_links(self) -> list[SourceLink]:
        """The links, with the first version's handle as the first one when it is not already listed."""
        out = list(self.links)
        if self.platform and self.handle:
            h = self.handle.strip().lstrip("@")
            if "/" in h:  # a pasted profile link, not a bare handle
                h = h.rstrip("/").split("/")[-1].lstrip("@")
            url = (
                f"https://www.instagram.com/{h}/"
                if self.platform == "instagram"
                else f"https://www.facebook.com/{h}"
                if self.platform == "facebook"
                else self.handle
            )
            if not any(platform_of(x.url) == self.platform and h.lower() in x.url.lower() for x in out):
                out.insert(0, SourceLink(platform=self.platform, url=url))
        return out

    @model_validator(mode="after")
    def _post_links(self) -> Self:
        seen: set[str] = set()
        for n, p in enumerate(self.by_hand.posts if self.by_hand else [], start=1):
            u = urlsplit(p.url.strip())
            if u.scheme != "https" or u.username or u.password or platform_of(p.url) not in HAND_PLATFORMS:
                raise ValueError(
                    f"{self.name}, post {n}: give the post's own https link on a social network "
                    "(Instagram, Facebook, TikTok, LinkedIn, Xiaohongshu, YouTube or X)."
                )
            key = post_key(p.url)
            if key in seen:
                raise ValueError(f"{self.name}, post {n}: this post is already in the list.")
            seen.add(key)
        return self


def post_key(url: str) -> str:
    """A post link without its query, fragment, www or trailing slash, for matching."""
    u = urlsplit(url.strip())
    host = (u.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    return f"{host}{u.path.rstrip('/')}"


class CompetitorSet(BaseModel):
    """The client's competitors and their public social handles; versioned like every artifact."""

    competitors: list[CompetitorHandle] = Field(default_factory=list[CompetitorHandle], max_length=10)


class CampaignCompetitorSet(CompetitorSet):
    """Competitors for one campaign, such as one product's rivals, beside the client's own (ADR-0075).

    Versioned per campaign like the client's list; a campaign read covers both lists."""

    campaign_id: str


class CompetitorScope(BaseModel):
    """Which campaign a competitor read is for (ADR-0075). A read without one is the client's."""

    campaign_id: str


class CompetitorPost(SocialPost):
    """A public post with its engagement rate, worked out by code from what the source showed."""

    er: float | None = Field(
        default=None, description="Interactions ÷ views (reels, videos) or ÷ followers; None when unknown."
    )
    er_basis: list[str] = Field(default_factory=list[str], description="The interactions the rate counts.")
    er_by: Literal["views", "followers"] | None = Field(default=None, description="What the rate divides by.")
    by_hand: bool = False  # entered, or completed, by staff
    staff_pillar: str | None = None  # the team's labels, when they entered the post
    staff_hook: str = ""
    staff_breakdown: str = ""


class CompetitorProfile(BaseModel):
    name: str
    platform: LinkPlatform
    handle: str
    url: str
    read_ok: bool
    note: str = ""
    followers: int | None = None
    posts: list[CompetitorPost] = Field(default_factory=list[CompetitorPost])
    median_er: float | None = None  # rates by followers
    median_er_views: float | None = None  # rates by views (reels and videos)
    top_post_url: str | None = None


class CompetitorPosts(BaseModel):
    """ADR-0061 step 1: what the competitors posted, read from public pages, with rates by code."""

    competitors: list[CompetitorProfile] = Field(default_factory=list[CompetitorProfile])
    checked_at: str


# --- competitors' websites and products (ADR-0071) --------------------------------------------


class CompetitorProduct(BaseModel):
    """A product found on a competitor's site by code (structured product data or JSON-LD)."""

    name: str = Field(max_length=160)
    url: str
    price: str | None = None
    image: str | None = None
    description: str | None = Field(default=None, max_length=800)


class CompetitorSiteDraft(BaseModel):
    """What the model reads from a competitor's website. Quotes are kept only when verbatim."""

    positioning: str = Field(default="", max_length=500, description="What they say they are, and for whom.")
    audience: str = Field(default="", max_length=400)
    price_position: Literal["budget", "mid", "premium", "luxury", "unclear"] = "unclear"
    offers: list[str] = Field(
        default_factory=list[str], max_length=8, description="Promotions, bundles, delivery, loyalty."
    )
    campaigns: list[str] = Field(
        default_factory=list[str], max_length=6, description="Named or seasonal campaigns on the site."
    )
    tone: str = Field(default="", max_length=300)
    proof_points: list[str] = Field(
        default_factory=list[str],
        max_length=6,
        description="Awards, press, reviews, as the site states them.",
    )
    strengths: list[str] = Field(default_factory=list[str], max_length=5)
    gaps: list[str] = Field(
        default_factory=list[str], max_length=5, description="What they do not offer or say, for the client."
    )
    quotes: list[str] = Field(
        default_factory=list[str],
        max_length=6,
        description="Verbatim lines from the pages backing the above.",
    )


class CompetitorSite(BaseModel):
    name: str
    website: str
    read_ok: bool
    note: str = Field(default="", max_length=400)
    pages_read: int = 0
    products: list[CompetitorProduct] = Field(default_factory=list[CompetitorProduct], max_length=30)
    analysis: CompetitorSiteDraft | None = None


class CompetitorSites(BaseModel):
    """ADR-0071: competitors' websites, their products and how they position themselves."""

    sites: list[CompetitorSite] = Field(default_factory=list[CompetitorSite])
    checked_at: str


class CompetitorSuggestion(BaseModel):
    name: str = Field(max_length=120)
    website: str | None = Field(default=None, max_length=300)
    instagram: str | None = Field(default=None, max_length=120)
    why: str = Field(default="", max_length=400, description="Why it competes with the client.")
    sources: list[str] = Field(
        default_factory=list[str], description="Ids of the search results it rests on (S1, S2...)."
    )


class CompetitorSuggestionsDraft(BaseModel):
    competitors: list[CompetitorSuggestion] = Field(default_factory=list[CompetitorSuggestion], max_length=10)


# --- ADR-0061 steps 3 and 5: what each post does, and the landscape across competitors ------------


class PostAnalysisDraft(BaseModel):
    """What ``social.post`` reads from one competitor post (its picture and caption)."""

    hook: str = Field(max_length=200, description="The opening line or picture that stops the scroll.")
    hook_mechanism: str = Field(
        max_length=120, description="Why it stops people: question, number, reveal..."
    )
    topic: str = Field(max_length=120)
    narrative: str = Field(default="", max_length=200, description="How the post unfolds, if it does.")
    format: str = Field(max_length=60, description="Single image, carousel, reel, quote card...")
    series: str = Field(default="", max_length=80, description="A recurring format this belongs to, if any.")
    setting: str = Field(default="", max_length=120)
    subject: str = Field(default="", max_length=120)
    visual_style: str = Field(default="", max_length=160)
    product_placement: str = Field(default="", max_length=160)
    voice: Literal["personal", "informational"] = "informational"
    pillar: Pillar
    emotion: str = Field(default="", max_length=60, description="The feeling the post aims for.")


class AnalysedPost(PostAnalysisDraft):
    post_id: str  # given by code: competitor number and post number, e.g. "c1p3"
    competitor: str
    url: str | None = None
    er: float | None = None
    er_by: Literal["views", "followers"] | None = None
    staff_pillar: str | None = None  # the team's labels, beside the AI's, when they gave any
    staff_hook: str = ""


class PostAnalyses(BaseModel):
    posts: list[AnalysedPost] = Field(default_factory=list[AnalysedPost])
    skipped: int = 0  # posts that could not be analysed


# --- ADR-0061 step 4: the top reels broken down ---------------------------------------------------


class ReelScene(BaseModel):
    at: str = Field(default="", max_length=24, description="When, such as '0-3 s', only if it is known.")
    what: str = Field(max_length=240)


class ReelBreakdownDraft(BaseModel):
    """What ``social.reel`` writes for one top reel: a storyboard, and how to adapt it for the client."""

    hook_visual: str = Field(default="", max_length=240)
    hook_text: str = Field(default="", max_length=160, description="The hook's on-screen words, if shown.")
    opening_shot: str = Field(
        default="", max_length=300, description="Scene, framing, subject, angle, light."
    )
    on_screen_text: list[str] = Field(default_factory=list[str], max_length=10)
    voiceover: str = Field(default="", max_length=400, description="Tone, and the lines when they are known.")
    scenes: list[ReelScene] = Field(default_factory=list[ReelScene], max_length=8)
    cta: str = Field(default="", max_length=200)
    style: str = Field(default="", max_length=300, description="Colour, music, caption and editing style.")
    why_hook_works: str = Field(default="", max_length=300)
    adaptations: list[str] = Field(
        default_factory=list[str], max_length=3, description="Two or three versions for this client."
    )


class ReelBreakdown(ReelBreakdownDraft):
    post_id: str  # the post's id (c1p3): a finding that cites the post covers its breakdown
    competitor: str
    url: str | None = None
    er: float | None = None
    er_by: Literal["views", "followers"] | None = None
    watched_video: bool = Field(
        default=False,
        description="False: written from the cover, caption and the team's notes; the video was not watched.",
    )


class ReelBreakdowns(BaseModel):
    reels: list[ReelBreakdown] = Field(default_factory=list[ReelBreakdown])
    skipped: int = 0  # reels that could not be broken down
    note: str = ""  # what the breakdowns rest on, said plainly


# --- ADR-0010: competitors' ads, from an ad library ---------------------------------------------------

AdSourceName = Literal["manual", "meta_official"]


class CompetitorAd(BaseModel):
    ad_id: str  # given by code: d1, d2, ...; a finding may cite it like a post
    competitor: str
    source: AdSourceName
    url: str | None = None
    headline: str = Field(default="", max_length=200)
    text: str = Field(default="", max_length=2000)
    started: str | None = None
    active: bool | None = None
    platforms: list[str] = Field(default_factory=list[str], max_length=8)
    note: str = Field(default="", max_length=500)


class AdSourceReport(BaseModel):
    """What one ad library said, so a missing ad is explained, never silently absent."""

    source: AdSourceName
    competitor: str = ""  # empty for a library that is off altogether
    status: Literal["read", "empty", "off", "failed"]
    note: str = Field(max_length=500)


class CompetitorAds(BaseModel):
    ads: list[CompetitorAd] = Field(default_factory=list[CompetitorAd])
    reports: list[AdSourceReport] = Field(default_factory=list[AdSourceReport])
    checked_at: str


class LandscapeFinding(BaseModel):
    text: str = Field(max_length=300)
    post_ids: list[str] = Field(
        default_factory=list[str], max_length=8, description="Posts (c1p3), websites (w1) or team notes (n2)."
    )


class CompetitorPattern(BaseModel):
    name: str
    pillars: list[str] = Field(default_factory=list[str], max_length=5)
    formats: list[str] = Field(default_factory=list[str], max_length=5)
    series: list[str] = Field(default_factory=list[str], max_length=4)
    note: str = Field(default="", max_length=300, description="What stands out, with the ER benchmark given.")


class LandscapeDraft(BaseModel):
    competitors: list[CompetitorPattern] = Field(default_factory=list[CompetitorPattern], max_length=10)
    works: list[LandscapeFinding] = Field(default_factory=list[LandscapeFinding], max_length=8)
    white_space: list[LandscapeFinding] = Field(default_factory=list[LandscapeFinding], max_length=6)
    stand_apart: list[LandscapeFinding] = Field(default_factory=list[LandscapeFinding], max_length=5)


class CompetitorLandscape(LandscapeDraft):
    """ADR-0061 step 5: what competitors post, what works, the white space and how to stand apart."""

    dropped: int = 0  # findings left out because they cited no analysed post
    checked_at: str


LandscapeSection = Literal["works", "white_space", "stand_apart"]


def landscape_findings(land: LandscapeDraft) -> list[tuple[str, LandscapeSection, LandscapeFinding]]:
    """Every finding with a stable id ("works-1", "white_space-2"): the artifact never changes."""
    sections: tuple[LandscapeSection, ...] = ("works", "white_space", "stand_apart")
    return [(f"{sec}-{n}", sec, f) for sec in sections for n, f in enumerate(getattr(land, sec), start=1)]


class CompetitorPick(BaseModel):
    """The findings staff chose for a plan (ADR-0061, ADR-0031). An empty list uses none."""

    landscape_id: uuid.UUID
    findings: list[str] = Field(default_factory=list[str], max_length=19)


class EvidencePost(BaseModel):
    post_id: str
    competitor: str
    url: str | None = None
    er: float | None = None
    er_by: Literal["views", "followers"] | None = None
    # What the plan shows when a cited post is opened (the evidence view).
    caption: str = Field(default="", max_length=300)
    pillar: str = ""  # the AI's
    hook: str = ""
    staff_pillar: str = ""
    staff_hook: str = ""
    staff_breakdown: str = ""
    platform: str = ""
    format: str | None = None
    posted_at: str | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    saves: int | None = None
    views: int | None = None
    followers: int | None = None  # the account's, when known
    by_hand: bool = False
    er_basis: list[str] = Field(default_factory=list[str])
    checked_at: str | None = None  # when the read was made


class PinnedFinding(BaseModel):
    id: str
    section: LandscapeSection
    text: str
    post_ids: list[str] = Field(default_factory=list[str])
    posts: list[EvidencePost] = Field(default_factory=list[EvidencePost])  # the cited posts, for the plan


class CompetitorEvidence(BaseModel):
    """The competitor findings pinned to one plan run: what every planning step reads.

    Written when the plan starts and copied when a step is regenerated, so reading the competitors
    again later never changes an existing plan (ADR-0031, ADR-0063)."""

    landscape_id: str
    checked_at: str
    chosen: Literal["staff", "all_by_default"]
    competitors: list[CompetitorPattern] = Field(default_factory=list[CompetitorPattern])
    findings: list[PinnedFinding] = Field(default_factory=list[PinnedFinding])
