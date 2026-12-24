"""social.analyse: read a client's public social profiles for the brand library (ADR-0009 enrichment).

Public pages only, no login: the profile page is fetched through Firecrawl (it renders the page),
the counts come from the page's Open Graph description ("1,234 Followers, 56 Following, 789 Posts"),
captions and image links from the rendered page where the platform shows them to visitors, and a
V-tier model reads up to eight post images with the captions. A private or login-walled profile is
recorded as unreadable, never guessed at. Everything is metered: Firecrawl credits and the model.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel

from athena import public_sources, social_sources
from athena.artifacts import NewArtifact
from athena.llm import call_structured, quote_untrusted, step_meter
from athena.llm.gateway import Meter
from athena.orchestration.steps import StepContext, StepOutput, Tally, step
from athena.prompts.registry import get_prompt
from athena.schemas.brand import CompetitorHandle, Platform, SocialInsights, SocialPost, SocialProfile
from athena.steps import brand_library as bl
from athena.tools.fetch import FetchBlocked, FetchFailed, SafeFetcher
from athena.tools.firecrawl import FirecrawlClient, FirecrawlError, usd_per_credit

log = logging.getLogger(__name__)

MAX_IMAGES = 8
MAX_IMAGE_BYTES = 4_000_000
PROFILE_FORMATS: list[Any] = ["markdown", "images"]

firecrawl_client: Callable[[], FirecrawlClient] = FirecrawlClient  # test seams
fetcher: Callable[[], SafeFetcher] = SafeFetcher


def profile_url(platform: Platform, handle: str) -> str:
    h = handle.strip()
    if h.startswith(("http://", "https://")):
        return h.split("?")[0]
    h = h.lstrip("@").removeprefix("facebook.com/").removeprefix("instagram.com/").strip("/")
    base = {
        "instagram": "https://www.instagram.com/",
        "facebook": "https://www.facebook.com/",
        "tiktok": "https://www.tiktok.com/@",
        "linkedin": "https://www.linkedin.com/company/",
    }[platform]
    return f"{base}{h}/"


def handle_of(platform: Platform, value: str) -> str:
    path = urlsplit(value).path if value.startswith("http") else value
    return (
        "@" + path.strip("/").split("/")[-1].lstrip("@")
        if platform != "linkedin"
        else path.strip("/").split("/")[-1]
    )


_NUM = r"([\d.,]+\s?[KkMm]?)"
COUNTS = re.compile(rf"{_NUM}\s+Followers?,\s*{_NUM}\s+Following,\s*{_NUM}\s+Posts?", re.I)
FB_LIKES = re.compile(rf"{_NUM}\s+likes?\s*[·,]\s*{_NUM}\s+(?:talking about this|followers?)", re.I)
FB_FOLLOWERS = re.compile(rf"{_NUM}\s+followers?", re.I)


def parse_count(s: str) -> int | None:
    s = s.strip().replace(",", "")
    m = re.fullmatch(r"([\d.]+)\s?([KkMm]?)", s)
    if not m:
        return None
    n = float(m.group(1))
    return int(n * {"": 1, "k": 1_000, "m": 1_000_000}[m.group(2).lower()])


def parse_counts(platform: Platform, text: str) -> dict[str, int | None]:
    """Followers, following and posts from an Open Graph description, when the platform shows them."""
    if platform == "instagram":
        m = COUNTS.search(text)
        if m:
            return {
                "followers": parse_count(m.group(1)),
                "following": parse_count(m.group(2)),
                "posts": parse_count(m.group(3)),
            }
    if platform == "facebook":
        m = FB_LIKES.search(text)
        if m:
            return {"followers": parse_count(m.group(2)), "following": None, "posts": None}
        m = FB_FOLLOWERS.search(text)
        if m:
            return {"followers": parse_count(m.group(1)), "following": None, "posts": None}
    return {"followers": None, "following": None, "posts": None}


PLATFORM_NAMES: dict[Platform, str] = {
    "instagram": "Instagram",
    "facebook": "Facebook",
    "tiktok": "TikTok",
    "linkedin": "LinkedIn",
}

LOGIN_WALL = re.compile(r"log ?in to (?:see|continue)|sign up to see|create an account", re.I)


def read_profile(
    platform: Platform, handle: str, client: FirecrawlClient, meter: Callable[[str, int], None]
) -> SocialProfile:
    url = profile_url(platform, handle)
    today = datetime.now(UTC).date().isoformat()

    def blank(note: str) -> SocialProfile:
        return SocialProfile(
            platform=platform,
            handle=handle_of(platform, handle),
            url=url,
            checked_at=today,
            read_ok=False,
            note=note,
        )

    try:
        s = client.scrape(url, formats=PROFILE_FORMATS)
    except FirecrawlError as exc:
        if exc.unsupported_site:
            return blank(
                f"Not read: Firecrawl does not read {PLATFORM_NAMES[platform]} pages, so the public "
                "profile cannot be fetched this way. Open the profile to check it by hand; reading "
                "it automatically needs the account connected through the platform's own API."
            )
        return blank(f"The page could not be read: {exc}")
    meter(f"scrape:{url}", s.credits)
    meta = s.metadata
    description = str(meta.get("ogDescription") or meta.get("description") or "")
    counts = parse_counts(platform, description)
    text = s.markdown or ""
    if counts["followers"] is None and (not text.strip() or LOGIN_WALL.search(text[:3000])):
        return blank(
            "The profile shows a login wall to visitors, so nothing public could be read. "
            "The client can connect the account later for full analytics."
        )
    title = str(meta.get("ogTitle") or meta.get("title") or "")
    name = (
        re.sub(r"\s*\(@[^)]+\).*$", "", title).replace("• Instagram photos and videos", "").strip(" |-·")
        or None
    )
    bio = None
    m = re.search(r"\)\s*on Instagram:\s*\"(.+?)\"", description)
    if m:
        bio = m.group(1)[:1000]
    posts = _posts_from_markdown(platform, text, s.images)
    return SocialProfile(
        platform=platform,
        handle=handle_of(platform, handle),
        url=url,
        checked_at=today,
        read_ok=True,
        note="Read from the public page"
        + (
            f"; {len(posts)} recent posts visible" if posts else "; recent posts were not visible to visitors"
        ),
        display_name=name,
        bio=bio,
        followers=counts["followers"],
        following=counts["following"],
        post_count=counts["posts"],
        recent_posts=posts,
    )


POST_LINK = re.compile(r"\[([^\]]*)\]\((https?://(?:www\.)?instagram\.com/(?:p|reel)/[^)\s]+)\)")
IMG_MD = re.compile(r"!\[([^\]]*)\]\((https?://[^)\s]+)\)")


def _posts_from_markdown(platform: Platform, text: str, images: list[str]) -> list[SocialPost]:
    posts: list[SocialPost] = []
    seen: set[str] = set()
    if platform == "instagram":
        for m in POST_LINK.finditer(text):
            url = m.group(2).split("?")[0]
            if url in seen:
                continue
            seen.add(url)
            posts.append(SocialPost(url=url, caption=m.group(1).strip()[:2200]))
    for m in IMG_MD.finditer(text):
        alt, src = m.group(1).strip(), m.group(2)
        if len(alt) < 15 or any(p.image_url == src for p in posts):
            continue
        target = next(
            (p for p in posts if not p.image_url and (not p.caption or alt.startswith(p.caption[:30]))), None
        )
        if target:
            target.image_url = src
            if not target.caption:
                target.caption = alt[:2200]
        elif len(posts) < 12:
            posts.append(SocialPost(caption=alt[:2200], image_url=src))
    for p in posts:
        if not p.image_url:
            cdn = next((u for u in images if "cdninstagram" in u or "fbcdn" in u), None)
            if cdn and all(q.image_url != cdn for q in posts):
                p.image_url = cdn
    return posts[:12]


def _download(url: str) -> tuple[bytes, str] | None:
    try:
        r = fetcher().get(url)
    except (FetchBlocked, FetchFailed):
        return None
    mime = r.content_type.split(";")[0].strip().lower()
    if (
        r.status >= 400
        or not mime.startswith("image/")
        or mime == "image/svg+xml"
        or len(r.content) > MAX_IMAGE_BYTES
    ):
        return None
    return r.content, mime


def interpret(profile: SocialProfile, *, client: str, meter: Meter) -> SocialInsights | None:
    if not profile.read_ok:
        return None
    images: list[tuple[bytes, str]] = []
    for p in profile.recent_posts:
        if p.image_url and len(images) < MAX_IMAGES:
            got = _download(p.image_url)
            if got:
                images.append(got)
    captions = "\n".join(
        f"- {p.caption or '(no caption visible)'}"
        + (f" [likes {p.likes}]" if p.likes is not None else "")
        + (f" [comments {p.comments}]" if p.comments is not None else "")
        + (f" [{p.posted_at}]" if p.posted_at else "")
        for p in profile.recent_posts
    )
    facts = (
        f"Followers: {profile.followers if profile.followers is not None else 'not shown'}; "
        f"following: {profile.following if profile.following is not None else 'not shown'}; "
        f"posts: {profile.post_count if profile.post_count is not None else 'not shown'}."
    )
    user = (
        f"Profile: {profile.url}\n{facts}\n\n"
        + quote_untrusted(
            f"Bio: {profile.bio or '(none visible)'}\n\nRecent posts:\n{captions or '(none visible)'}",
            source=profile.url,
        )
        + f"\n\n{len(images)} post images are attached, in the order of the captions that have one."
    )
    return call_structured(
        SocialInsights,
        step="social.interpret",
        prompt=get_prompt("social.interpret"),
        system_values={"client": client, "platform": profile.platform.capitalize()},
        user=user,
        meter=meter,
        max_output_tokens=2500,
        images=images,
    ).value


@step("social.analyse", on_success="social_ready", timeout_s=600)
def analyse_step(ctx: StepContext) -> StepOutput:
    ws = bl._workspace(ctx)  # pyright: ignore[reportPrivateUsage]
    handles: list[tuple[Platform, str]] = []
    if ws.instagram:
        handles.append(("instagram", ws.instagram))
    if ws.facebook:
        handles.append(("facebook", ws.facebook))
    if not handles:
        Tally(ctx, 0, "No Instagram or Facebook on the client page: skipped").save()
        return StepOutput([])
    tally = Tally(ctx, len(handles), "Reading " + ", ".join(f"{p.capitalize()} {h}" for p, h in handles))
    with ctx.sessions() as s:
        srcs = social_sources.sources(s, ctx.workspace_id) if ctx.workspace_id else []
    has_key = bl._has_firecrawl_key()  # pyright: ignore[reportPrivateUsage]
    client: FirecrawlClient | None = None  # made only when Meta cannot read a profile
    credits = _firecrawl_meter(ctx)
    arts: list[NewArtifact] = []
    for platform, handle in handles:
        url = profile_url(platform, handle)
        profile = social_sources.read_own(srcs, platform, handle, url) if srcs else None
        if profile is None and has_key:
            client = client or firecrawl_client()
            profile = read_profile(platform, handle, client, credits)
        if profile is None:
            profile = SocialProfile(
                platform=platform,
                handle=handle_of(platform, handle),
                url=url,
                read_ok=False,
                note=NO_SOURCE,
                checked_at=datetime.now(UTC).date().isoformat(),
            )
        if profile.read_ok:
            try:
                profile.insights = interpret(profile, client=ws.name, meter=step_meter(ctx))
            except Exception as exc:  # noqa: BLE001 - the counts and posts are still worth keeping
                profile.note = (profile.note + f" The post analysis did not run: {str(exc)[:160]}")[:400]
        arts.append(NewArtifact(kind="SocialProfile", body=profile.model_dump(mode="json")))
        tally.tick(f"{platform.capitalize()} {handle}: {'read' if profile.read_ok else 'could not be read'}")
    for src in srcs:
        _meter_meta(ctx, src, "own")
    return StepOutput(arts)


NO_COMPETITOR_SOURCE = (
    "Not read: add the agency's Instagram research account in Settings (Providers and keys), or "
    "connect the client's Instagram on the client page, to read competitors through Meta."
)
NO_SOURCE = (
    "Not read: add the agency's Instagram research account in Settings (Providers and keys), or "
    "connect the client's Facebook Page and Instagram on the client page, to read it through Meta."
)


def _firecrawl_meter(ctx: StepContext) -> Callable[[str, int], None]:
    def credits(label: str, n: int) -> None:
        ctx.meter(
            call_key=ctx.call_key(f"firecrawl:{label}"),
            provider="firecrawl",
            endpoint="scrape",
            units=n,
            unit_type="credits",
            cost_usd_micros=round(n * usd_per_credit() * 1_000_000),
            funding_source="agency",
        )

    return credits


def _meter_meta(ctx: StepContext, src: social_sources.MetaSource, label: str) -> None:
    """Graph reads are free, and still recorded (ADR-0020), under the account that made them."""
    who = "agency" if src.agency else "client"
    for i, path in enumerate(src.reader.calls):
        ctx.meter(
            call_key=ctx.call_key(f"meta:{label}:{who}:{i}:{path.split('/')[-1]}"),
            provider="meta",
            endpoint="graph_read",
            units=1,
            unit_type="calls",
            cost_usd_micros=0,
            funding_source=who,
        )


def run_competitors(ctx: StepContext) -> list[Any]:
    """The competitors this run covers (ADR-0075): the client's list, plus the campaign's own list when
    the run is a campaign read (it holds a CompetitorScope)."""
    from athena.competitors import competitors_for

    scope = ctx.run_artifacts("CompetitorScope")
    campaign = str(scope[-1].body["campaign_id"]) if scope else None
    if ctx.workspace_id is None:
        return []
    with ctx.sessions() as s:
        return competitors_for(s, ctx.workspace_id, campaign)


@step("social.collect", on_success="collected", timeout_s=900)
def collect_step(ctx: StepContext) -> StepOutput:
    """ADR-0061 step 1: read each competitor's public profile and recent posts; rates by code."""

    from athena.competitors import summarise
    from athena.schemas.brand import CompetitorPosts, CompetitorProfile

    wanted = run_competitors(ctx)  # ADR-0075: the client's, and the campaign's for a campaign read
    today = datetime.now(UTC).date().isoformat()
    if not wanted:
        return StepOutput(
            [
                NewArtifact(
                    kind="CompetitorPosts", body=CompetitorPosts(checked_at=today).model_dump(mode="json")
                )
            ]
        )
    from athena.schemas.brand import PUBLIC_PLATFORMS, READABLE_PLATFORMS

    with ctx.sessions() as s:
        srcs = social_sources.sources(s, ctx.workspace_id) if ctx.workspace_id else []
    has_key = bl._has_firecrawl_key()  # pyright: ignore[reportPrivateUsage]
    client: FirecrawlClient | None = None  # made only when Meta cannot read a profile
    credits = _firecrawl_meter(ctx)
    found: list[CompetitorProfile] = []
    # ADR-0072: every link of every competitor. Instagram and Facebook are read (Meta first, ADR-0068);
    # websites are read with their products in competitor.sites (ADR-0071); the rest are kept.
    pairs = [(who, link) for who in wanted for link in who.all_links()]
    tally = ctx.tally(len(pairs), f"Reading {len(pairs)} competitor links")
    from athena.competitors import from_hand, hand_platforms

    public_read = 0  # ADR-0072: public pages are read in small volumes, so the run caps them
    for who, link in pairs:
        reader = public_sources.reader_for(link.platform) if link.platform in PUBLIC_PLATFORMS else None
        if reader is not None and public_read < public_sources.public_config().max_links:
            if public_read:
                public_sources.pause(public_sources.public_config().delay_seconds)
            public_read += 1
            profile = reader.read(link.url)
            ctx.meter(  # free, and still recorded (ADR-0020)
                call_key=ctx.call_key(f"public:{link.platform}:{public_read}"),
                provider="public_web",
                endpoint=f"read:{link.platform}",
                units=max(reader.pages, 1),
                unit_type="pages",
                cost_usd_micros=0,
                funding_source="agency",
            )
            summary = summarise(who, profile)
            found.append(summary)
            hand = sum(p.by_hand for p in summary.posts)
            tally.tick(
                f"{who.name}: {public_sources.NAMES[link.platform]} "
                + (
                    f"{len(summary.posts)} posts" + (f", {hand} entered by hand" if hand else "")
                    if summary.read_ok
                    else "kept with your notes (page not readable)"
                )
            )
            continue
        typed = from_hand(who, link.platform, link.url, link.label or link.url, "Not read automatically yet.")
        if link.platform not in READABLE_PLATFORMS and typed is not None:
            # ADR-0061: an account Athena does not read, studied from the posts staff entered for it.
            found.append(typed)
            tally.tick(f"{who.name}: {link.platform}, {len(typed.posts)} posts entered by hand")
            continue
        if link.platform not in READABLE_PLATFORMS:
            # ADR-0071 and ADR-0072: website and shop links are read, with products, in competitor.sites.
            on_site_step = link.platform in ("website", "shop") and _read_on_site_step(who, link.url)
            found.append(
                CompetitorProfile(
                    name=who.name,
                    platform=link.platform,
                    handle=link.label or link.url,
                    url=link.url,
                    read_ok=False,
                    note="Read with its products in the website step."
                    if on_site_step
                    else "Not read automatically yet; kept with your notes.",
                )
            )
            tally.tick(
                f"{who.name}: {link.platform} " + ("website" if on_site_step else "kept with your notes")
            )
            continue
        platform: Platform = "instagram" if link.platform == "instagram" else "facebook"
        handle = handle_of(platform, link.url)
        url = profile_url(platform, handle)
        profile = social_sources.read_competitor(srcs, platform, handle, url) if srcs else None
        if profile is None and has_key:
            client = client or firecrawl_client()
            profile = read_profile(
                platform, handle, client, lambda label, n, h=handle: credits(f"{h}:{label}", n)
            )
        if profile is None:
            profile = SocialProfile(
                platform=platform,
                handle=handle,
                url=url,
                read_ok=False,
                note=NO_COMPETITOR_SOURCE,
                checked_at=today,
            )
        summary = summarise(who, profile)
        found.append(summary)
        hand = sum(p.by_hand for p in summary.posts)
        if not summary.read_ok:
            tally.tick(f"{who.name}: page not readable")
        else:
            tally.tick(
                f"{who.name}: {len(summary.posts)} posts" + (f", {hand} entered by hand" if hand else "")
            )
    # Posts entered by hand on a network the competitor has no link for become an account of their own.
    for who in wanted:
        linked = {link.platform for link in who.all_links()}
        for net, first in hand_platforms(who).items():
            typed = None if net in linked else from_hand(who, net, first, f"{net} (by hand)")
            if typed is not None:
                found.append(typed)
    for src in srcs:
        _meter_meta(ctx, src, "competitors")
    _fingerprint(found, tally)
    out = CompetitorPosts(competitors=found, checked_at=today)
    return StepOutput([NewArtifact(kind="CompetitorPosts", body=out.model_dump(mode="json"))])


HASH_PER_COMPETITOR = 12


def _fingerprint(found: list[Any], tally: Any) -> None:
    """ADR-0060: fingerprint each competitor picture while its link still works (Instagram's
    expire), so our pictures can be compared with it at the gates. Best effort, never a failure."""
    from athena.similarity import dhash

    done = 0
    for who in found:
        for p in [p for p in who.posts if p.image_url and not p.image_hash][:HASH_PER_COMPETITOR]:
            try:
                got = _download(p.image_url)
            except Exception:  # noqa: BLE001 - a picture we cannot fetch is simply not compared
                got = None
            if got:
                p.image_hash = dhash(got[0])
                done += p.image_hash is not None
    if done:
        tally.say(f"Fingerprinted {done} competitor pictures to spot close copies at the gates")


# --- ADR-0061 steps 3 and 5 ----------------------------------------------------------------------

ANALYSE_PER_COMPETITOR = 6  # the top posts by engagement (then the newest), to keep the calls few


def _picked(who: Any) -> list[tuple[int, Any]]:
    """(post number, post) for the posts worth analysing: strongest against the competitor's median
    on the same basis first (ADR-0061: views for reels, followers otherwise), then page order."""
    from athena.competitors import strength

    numbered = list(enumerate(who.posts, start=1))
    scored = [(n, p, strength(p, who)) for n, p in numbered]
    ranked = sorted(scored, key=lambda nps: (nps[2] is None, -(nps[2] or 0.0), nps[0]))
    return [(n, p) for n, p, _ in ranked[:ANALYSE_PER_COMPETITOR]]


@step("social.post_analysis", on_success="analysed", timeout_s=1800)
def post_analysis_step(ctx: StepContext) -> StepOutput:
    """One small call per post: hook, format, pillar, feeling (free tier first, ADR-0059)."""
    from athena.schemas.brand import AnalysedPost, CompetitorPosts, PostAnalyses, PostAnalysisDraft

    rows = ctx.run_artifacts("CompetitorPosts")
    found = CompetitorPosts.model_validate(rows[-1].body) if rows else None
    work = [
        (ci, who, n, p)
        for ci, who in enumerate(found.competitors if found else [], start=1)
        if who.read_ok
        for n, p in _picked(who)
    ]
    out = PostAnalyses()
    if not work:
        return StepOutput([NewArtifact(kind="PostAnalyses", body=out.model_dump(mode="json"))])
    client = bl._workspace(ctx).name  # pyright: ignore[reportPrivateUsage]
    meter = step_meter(ctx)
    tally = ctx.tally(len(work), f"Reading {len(work)} competitor posts")
    for ci, who, n, p in work:
        pid = f"c{ci}p{n}"
        got = _download(p.image_url) if p.image_url else None
        counts = ", ".join(
            f"{k} {getattr(p, k)}"
            for k in ("likes", "comments", "shares", "saves", "views")
            if getattr(p, k) is not None
        ) + (f"; format {p.format}" if p.format else "")
        try:
            draft = call_structured(
                PostAnalysisDraft,
                step="social.post",
                prompt=get_prompt("social.post"),
                system_values={"client": client, "competitor": who.name},
                user=quote_untrusted(
                    f"Caption: {p.caption or '(none visible)'}\nCounts shown: {counts or 'none'}",
                    source=p.url or who.url,
                )
                + ("\n\nThe post's picture is attached." if got else "\n\nNo picture could be fetched."),
                meter=lambda label, model, i, o, c, pid=pid: meter(f"{pid}:{label}", model, i, o, c),
                max_output_tokens=800,
                images=[got] if got else None,
            ).value
        except Exception as exc:  # noqa: BLE001 - one unreadable post is counted, not fatal
            log.warning("social.post_analysis: %s failed: %s", pid, type(exc).__name__)
            out.skipped += 1
            tally.tick(f"{who.name}: one post could not be read")
            continue
        out.posts.append(
            AnalysedPost(
                **draft.model_dump(),
                post_id=pid,
                competitor=who.name,
                url=p.url,
                er=p.er,
                er_by=p.er_by,
                staff_pillar=p.staff_pillar,
                staff_hook=p.staff_hook,
            )
        )
        tally.tick(f"{who.name}: {draft.pillar.replace('_', ' ')}, {draft.format}")
    return StepOutput([NewArtifact(kind="PostAnalyses", body=out.model_dump(mode="json"))])


REELS_PER_COMPETITOR = 3  # ADR-0061: the top three reels each, by rate against their own median
REEL_FORMATS = ("reel", "video")
REEL_NOTE = (
    "Written from each reel's cover picture, caption and the team's notes. The video itself was not "
    "watched, so voiceover, music and timed scenes appear only where the caption or the team's breakdown "
    "gave them."
)
REEL_NOTE_WATCHED = (
    "Reels marked as watched were broken down from the video with its sound, the caption and the team's "
    "notes; the others from the cover picture, caption and notes only (the video could not be read)."
)


class VideoInput(BaseModel):
    """config/video_input.yaml: how much video is sent to a model inline (ADR-0061)."""

    max_bytes: int = 14_000_000
    timeout_seconds: float = 90
    mimes: list[str] = ["video/mp4", "video/quicktime", "video/webm"]


@lru_cache
def video_input() -> VideoInput:
    from athena.config import find_upwards

    path = find_upwards("config/video_input.yaml")
    return VideoInput.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


def reel_takes_video() -> bool:
    """Whether the promoted ``social.reel`` version is written to watch a video (front-matter
    ``takes_video: true``). Until one is, no video is downloaded or sent (rule 5)."""
    return str(get_prompt("social.reel").meta.get("takes_video", "")).lower() == "true"


def _download_video(url: str) -> tuple[bytes, str] | None:
    """A competitor's reel, through the SSRF-safe fetcher, within the inline cap; None if it cannot be
    read (expired link, too big, not a video)."""
    from athena.assistant.attachments import _video_mime  # pyright: ignore[reportPrivateUsage]

    cfg = video_input()
    try:
        r = SafeFetcher(max_bytes=cfg.max_bytes, timeout_s=cfg.timeout_seconds).get(url)
    except (FetchBlocked, FetchFailed):
        return None
    except Exception:  # noqa: BLE001 - a reel that cannot be read falls back to its cover (ADR-0061)
        log.warning("reel video could not be fetched; using the cover", exc_info=True)
        return None
    given = r.content_type.split(";")[0].strip().lower()
    if (
        r.status >= 400
        or not r.content
        or not (given.startswith("video/") or given in ("", "application/octet-stream"))
    ):
        return None
    mime = _video_mime(r.content, given)
    return (r.content, mime) if mime in cfg.mimes else None


def _offer(ctx: StepContext) -> str:
    """The client's offer in its own words: the confirmed company profile's description and USPs."""
    from sqlalchemy import select

    from athena.db.tables import Artifact
    from athena.schemas.brand import CompanyProfile

    if ctx.workspace_id is None:
        return "(not set)"
    with ctx.sessions() as s:
        row = s.scalars(
            select(Artifact)
            .where(Artifact.workspace_id == ctx.workspace_id, Artifact.kind == "CompanyProfile")
            .order_by(Artifact.created_at.desc())
        ).first()
        if row is None:
            return "(the brand library has no company profile yet)"
        p = CompanyProfile.model_validate(row.body)
    usps = "; ".join(u.text for u in p.usps[:4])
    return (p.description[:500] + (f" Strengths: {usps}." if usps else "")).strip()


def _top_reels(who: Any) -> list[tuple[int, Any]]:
    """(post number, post) for a competitor's strongest reels and videos, unrated ones last."""
    from athena.competitors import strength

    reels = [(n, p) for n, p in enumerate(who.posts, start=1) if p.format in REEL_FORMATS]
    scored = [(n, p, strength(p, who)) for n, p in reels]
    ranked = sorted(scored, key=lambda nps: (nps[2] is None, -(nps[2] or 0.0), nps[0]))
    return [(n, p) for n, p, _ in ranked[:REELS_PER_COMPETITOR]]


def reel_material(caption: str | None, counts: dict[str, int | None], seen: Any, team: str | None) -> str:
    """What the model reads about one reel, before quoting (ADR-0023): caption, counts, the earlier
    reading of the post and the team's breakdown. Shared with the social_reel eval suite."""
    shown = ", ".join(f"{k} {v}" for k, v in counts.items() if v is not None)
    reading = (
        f"\nEarlier reading of the post: hook '{seen.hook}' ({seen.hook_mechanism}); format "
        f"{seen.format}; pillar {seen.pillar}; feeling {seen.emotion or 'unclear'}"
        if seen
        else ""
    )
    by_team = f"\nThe team's breakdown: {team}" if team else ""
    return f"Caption: {caption or '(none visible)'}\nCounts shown: {shown or 'none'}{reading}{by_team}"


def break_down_reel(
    *,
    client: str,
    competitor: str,
    offer: str,
    material: str,
    source: str | None,
    cover: tuple[bytes, str] | None,
    meter: Meter,
    video: tuple[bytes, str] | None = None,
) -> tuple[Any, bool]:
    """One typed ``social.reel`` call for one reel (ADR-0003). The step and the eval suite both use it,
    so the suite measures exactly what runs. With ``video``, the call goes to a model that reads video
    (task VIDEO); if none answers, it is made again from the cover alone. Returns the result and whether
    the video was watched."""
    from athena.llm import AllModelsFailed
    from athena.schemas.brand import ReelBreakdownDraft

    if video is not None:
        try:
            watched = call_structured(
                ReelBreakdownDraft,
                step="social.reel",
                prompt=get_prompt("social.reel"),
                system_values={"client": client, "competitor": competitor, "offer": offer},
                user=quote_untrusted(material, source=source or competitor)
                + "\n\nThe reel's video, with its sound, is attached."
                + ("\n\nIts cover picture is attached too." if cover else ""),
                meter=meter,
                max_output_tokens=1600,
                images=[cover] if cover else None,
                videos=[video],
                task="VIDEO",
            )
            return watched, True
        except AllModelsFailed as exc:
            log.warning("social.reel: no model read the video (%s); using the cover", str(exc)[:160])
    result = call_structured(
        ReelBreakdownDraft,
        step="social.reel",
        prompt=get_prompt("social.reel"),
        system_values={"client": client, "competitor": competitor, "offer": offer},
        user=quote_untrusted(material, source=source or competitor)
        + (
            "\n\nThe reel's cover picture is attached." if cover else "\n\nNo cover picture could be fetched."
        ),
        meter=meter,
        max_output_tokens=1600,
        images=[cover] if cover else None,
    )
    return result, False


@step("social.reel_breakdown", on_success="reels_done", timeout_s=1800)
def reel_breakdown_step(ctx: StepContext) -> StepOutput:
    """ADR-0061 step 4: a storyboard for each competitor's top reels, with adaptations for the client.

    Single typed calls, free tier first (ADR-0059). Honest about its basis: the video is not watched
    (``watched_video`` is false), so the breakdown rests on the cover, the caption, the AI's reading of
    the post and the team's own breakdown."""
    from athena.schemas.brand import (
        CompetitorPosts,
        PostAnalyses,
        ReelBreakdown,
        ReelBreakdowns,
    )

    rows = ctx.run_artifacts("CompetitorPosts")
    found = CompetitorPosts.model_validate(rows[-1].body) if rows else None
    arows = ctx.run_artifacts("PostAnalyses")
    analysed = {a.post_id: a for a in (PostAnalyses.model_validate(arows[-1].body).posts if arows else [])}
    work = [
        (ci, who, n, p)
        for ci, who in enumerate(found.competitors if found else [], start=1)
        if who.read_ok
        for n, p in _top_reels(who)
    ]
    out = ReelBreakdowns(note=REEL_NOTE)
    if not work:
        ctx.tally(0, "No reels or videos to break down: skipped").save()
        return StepOutput([NewArtifact(kind="ReelBreakdowns", body=out.model_dump(mode="json"))])
    client = bl._workspace(ctx).name  # pyright: ignore[reportPrivateUsage]
    offer = _offer(ctx)
    meter = step_meter(ctx)
    tally = ctx.tally(len(work), f"Breaking down {len(work)} top reels")
    takes_video = reel_takes_video()
    for ci, who, n, p in work:
        pid = f"c{ci}p{n}"
        got = _download(p.image_url) if p.image_url else None
        clip = _download_video(p.video_url) if takes_video and p.video_url else None
        seen = analysed.get(pid)
        counts = {k: getattr(p, k) for k in ("likes", "comments", "shares", "saves", "views")}
        try:
            result, watched = break_down_reel(
                client=client,
                competitor=who.name,
                offer=offer,
                material=reel_material(p.caption, counts, seen, p.staff_breakdown),
                source=p.url or who.url,
                cover=got,
                meter=lambda label, model, i, o, c, pid=pid: meter(f"{pid}:{label}", model, i, o, c),
                video=clip,
            )
            draft = result.value
        except Exception as exc:  # noqa: BLE001 - one reel that cannot be read is counted, not fatal
            log.warning("social.reel_breakdown: %s failed: %s", pid, type(exc).__name__)
            out.skipped += 1
            tally.tick(f"{who.name}: one reel could not be broken down")
            continue
        out.reels.append(
            ReelBreakdown(
                **draft.model_dump(),
                post_id=pid,
                competitor=who.name,
                url=p.url,
                er=p.er,
                er_by=p.er_by,
                watched_video=watched,
            )
        )
        tally.tick(f"{who.name}: {(draft.hook_text or draft.hook_visual or 'a reel')[:60]}")
    if any(r.watched_video for r in out.reels):
        out.note = REEL_NOTE_WATCHED
    return StepOutput([NewArtifact(kind="ReelBreakdowns", body=out.model_dump(mode="json"))])


def _team_notes(ctx: StepContext) -> list[tuple[str, str, Any]]:
    """(id, competitor, observation) for every observation the team wrote, numbered n1, n2…"""

    wanted = run_competitors(ctx)
    out: list[tuple[str, str, Any]] = []
    for who in wanted:
        for o in who.observations:
            out.append((f"n{len(out) + 1}", who.name, o))
    return out


def _team_labels(a: Any, post: Any) -> str:
    """The team's own reading of a post they entered by hand, beside the AI's (the social research panel)."""
    parts = []
    if a.staff_pillar:
        parts.append(f"pillar {a.staff_pillar}")
    if a.staff_hook:
        parts.append(f"hook '{a.staff_hook}'")
    if post is not None and post.staff_breakdown:
        parts.append(f"breakdown: {post.staff_breakdown[:300]}")
    return f"; the team's labels: {', '.join(parts)}" if parts else ""


@step("social.landscape", on_success="landscaped", timeout_s=900)
def landscape_step(ctx: StepContext) -> StepOutput:
    """One call over the analysed posts and the competitors' websites (ADR-0071); findings that cite no
    analysed post or website (ids like w1) are dropped and counted."""
    from athena.competitors import post_by_id
    from athena.schemas.brand import (
        CompetitorAds,
        CompetitorLandscape,
        CompetitorPosts,
        CompetitorSites,
        LandscapeDraft,
        PostAnalyses,
        ReelBreakdowns,
    )

    today = datetime.now(UTC).date().isoformat()
    rows = ctx.run_artifacts("PostAnalyses")
    analysed = PostAnalyses.model_validate(rows[-1].body) if rows else PostAnalyses()
    notes = _team_notes(ctx)
    site_rows = ctx.run_artifacts("CompetitorSites")
    sites = CompetitorSites.model_validate(site_rows[-1].body).sites if site_rows else []
    read_sites = [(f"w{n}", s) for n, s in enumerate(sites, start=1) if s.read_ok]
    found_rows = ctx.run_artifacts("CompetitorPosts")
    found = CompetitorPosts.model_validate(found_rows[-1].body) if found_rows else None
    ad_rows = ctx.run_artifacts("CompetitorAds")
    ads = CompetitorAds.model_validate(ad_rows[-1].body).ads if ad_rows else []
    reel_rows = ctx.run_artifacts("ReelBreakdowns")
    reels = ReelBreakdowns.model_validate(reel_rows[-1].body).reels if reel_rows else []
    if not analysed.posts and not notes and not read_sites and not ads:
        empty = CompetitorLandscape(checked_at=today)
        return StepOutput([NewArtifact(kind="CompetitorLandscape", body=empty.model_dump(mode="json"))])
    lines: list[str] = []
    for who in found.competitors if found else []:
        followers = who.followers if who.followers is not None else "not shown"
        median = f"{who.median_er:.2%}" if who.median_er is not None else "unknown"
        views = f", median rate by views {who.median_er_views:.2%}" if who.median_er_views is not None else ""
        lines.append(
            f"{who.name} ({who.handle}): followers {followers}, median rate by followers {median}{views}"
        )
    for a in analysed.posts:
        rate = f"{a.er:.2%} by {a.er_by}" if a.er is not None else "unknown"
        lines.append(
            f"{a.post_id} [{a.competitor}, rate {rate}]: hook '{a.hook}' ({a.hook_mechanism}); {a.format}"
            + (f", series '{a.series}'" if a.series else "")
            + f"; pillar {a.pillar}; {a.voice}; feeling {a.emotion or 'unclear'}; topic {a.topic}"
            + _team_labels(a, post_by_id(found, a.post_id))
        )
    for r in reels:  # ADR-0061 step 4: cited under the reel's own post id
        lines.append(
            f"{r.post_id} reel breakdown "
            + (
                "(from the video with its sound)"
                if r.watched_video
                else "(from the cover and caption, video not watched)"
            )
            + f": hook '{r.hook_text or r.hook_visual}'; opening {r.opening_shot}; style {r.style}; "
            f"why the hook works: {r.why_hook_works}"
        )
    for ad in ads:  # ADR-0010: ids like d1, citable like a post
        when = f", started {ad.started}" if ad.started else ""
        lines.append(
            f"{ad.ad_id} [{ad.competitor}'s ad, from {ad.source.replace('_', ' ')}{when}]: "
            f"{ad.headline + ' - ' if ad.headline else ''}{ad.text[:300]}"
        )
    for sid, s in read_sites:
        a = s.analysis
        products = ", ".join(p.name + (f" ({p.price})" if p.price else "") for p in s.products[:10])
        parts = [f"{sid} [{s.name}'s website {s.website}]"]
        if a:
            parts += [
                f"positioning: {a.positioning}",
                f"price position: {a.price_position}",
                *([f"offers: {'; '.join(a.offers)}"] if a.offers else []),
                *([f"campaigns: {'; '.join(a.campaigns)}"] if a.campaigns else []),
                *([f"gaps: {'; '.join(a.gaps)}"] if a.gaps else []),
            ]
        if products:
            parts.append(f"products: {products}")
        lines.append("; ".join(parts))
    from athena.competitors import client_benchmark

    with ctx.sessions() as s:
        own = client_benchmark(s, ctx.workspace_id) if ctx.workspace_id else []
    for mine in own:  # the client's own pages, rated the same way, for comparison
        median = f"{mine.median_er:.2%}" if mine.median_er is not None else "unknown"
        views = f", by views {mine.median_er_views:.2%}" if mine.median_er_views is not None else ""
        lines.append(
            f"The client itself on {mine.platform} ({mine.handle}): followers "
            f"{mine.followers if mine.followers is not None else 'not shown'}, "
            f"median rate by followers {median}{views}"
        )
    for nid, who, o in notes:  # ADR-0072: what the team noticed, attributed, citable like a post
        lines.append(f"{nid} [team note on {who}, by {o.by or 'the team'} {o.at}]: {o.text}")
    client = bl._workspace(ctx).name  # pyright: ignore[reportPrivateUsage]
    draft = call_structured(
        LandscapeDraft,
        step="social.landscape",
        prompt=get_prompt("social.landscape"),
        system_values={"client": client},
        user=quote_untrusted(
            "\n".join(lines), source="competitors' public posts and websites, and the team's notes"
        ),
        meter=step_meter(ctx),
        max_output_tokens=3000,
    ).value
    ids = (
        {a.post_id for a in analysed.posts}
        | {sid for sid, _ in read_sites}
        | {nid for nid, _w, _o in notes}
        | {ad.ad_id for ad in ads}
    )
    dropped = 0

    def keep(items: list[Any]) -> list[Any]:
        nonlocal dropped
        kept = []
        for f in items:
            f.post_ids = [i for i in f.post_ids if i in ids]
            if f.post_ids:
                kept.append(f)
            else:
                dropped += 1
        return kept

    land = CompetitorLandscape(
        competitors=draft.competitors,
        works=keep(draft.works),
        white_space=keep(draft.white_space),
        stand_apart=keep(draft.stand_apart),
        dropped=dropped,
        checked_at=today,
    )
    return StepOutput([NewArtifact(kind="CompetitorLandscape", body=land.model_dump(mode="json"))])


def _read_on_site_step(who: CompetitorHandle, url: str) -> bool:
    """Whether competitor.sites reads this link (within its cap of sites per competitor)."""
    from athena.steps.competitor_sites import site_address, wanted_sites

    read = {home for _name, home in wanted_sites([who])}
    return bl._home(url) in read or site_address(url) in read  # pyright: ignore[reportPrivateUsage]
