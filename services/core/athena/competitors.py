"""Competitors' public posts (ADR-0061): engagement rates by code, never by a model.

ER = (likes + comments + shares + saves, counting only the ones the source gave) ÷ views for reels
and videos, ÷ followers otherwise. A reel without a view count falls back to followers, and every
post says which (``er_by``) and which interactions went in (``er_basis``), so a rate from likes alone
says so. A missing metric is ``None``, never zero; with neither denominator there is no rate.

Rates on different bases are never compared directly: a post's strength is its rate against its
competitor's median on the same basis, and that is how top posts are picked.

Staff can enter posts by hand (``CompetitorHandle.by_hand``) for accounts the Graph API cannot read,
or complete a read post's counts (views, shares, saves); those posts are marked ``by_hand``.
"""

from __future__ import annotations

import re
import uuid
from statistics import median
from typing import TYPE_CHECKING, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.schemas.brand import (
    CampaignCompetitorSet,
    CompetitorAds,
    CompetitorEvidence,
    CompetitorHandle,
    CompetitorLandscape,
    CompetitorPick,
    CompetitorPost,
    CompetitorPosts,
    CompetitorProfile,
    CompetitorSet,
    CompetitorSites,
    EvidencePost,
    HandPost,
    LinkPlatform,
    PinnedFinding,
    Platform,
    PostAnalyses,
    SocialPost,
    SocialProfile,
    landscape_findings,
    platform_of,
    post_key,
)

if TYPE_CHECKING:
    from athena.db.tables import Artifact
    from athena.schemas.api import CompetitorMatch

INTERACTIONS = ("likes", "comments", "shares", "saves")


def engagement(
    post: SocialPost, followers: int | None, *, by_hand: bool = False, hand: HandPost | None = None
) -> CompetitorPost:
    basis = [k for k in INTERACTIONS if getattr(post, k) is not None]
    total = sum(int(getattr(post, k)) for k in basis)
    er, by = None, None
    if basis and post.format in ("reel", "video") and post.views:
        er, by = round(total / post.views, 5), "views"
    elif basis and followers:
        er, by = round(total / followers, 5), "followers"
    return CompetitorPost(
        **post.model_dump(),
        er=er,
        er_basis=basis if er is not None else [],
        er_by=by,
        by_hand=by_hand or hand is not None,
        staff_pillar=hand.pillar if hand else None,
        staff_hook=hand.hook if hand else "",
        staff_breakdown=hand.breakdown if hand else "",
    )


def _from_hand(p: HandPost) -> SocialPost:
    return SocialPost(
        url=p.url.strip(),
        caption=p.caption,
        posted_at=p.posted_at.isoformat() if p.posted_at else None,
        format=p.format,
        likes=p.likes,
        comments=p.comments,
        shares=p.shares,
        saves=p.saves,
        views=p.views,
    )


def _completed(read: SocialPost, hand: HandPost) -> SocialPost:
    """A read post with the counts staff added where the source gave none (never overwritten)."""
    extra = {
        k: getattr(hand, k)
        for k in ("likes", "comments", "shares", "saves", "views")
        if getattr(read, k) is None and getattr(hand, k) is not None
    }
    if read.format is None:
        extra["format"] = hand.format
    return read.model_copy(update=extra)


def strength(post: CompetitorPost, who: CompetitorProfile) -> float | None:
    """The post's rate against its competitor's median on the same basis; None when unrated."""
    if post.er is None:
        return None
    base = who.median_er_views if post.er_by == "views" else who.median_er
    return post.er / base if base else 0.0


def _hand_on(who: CompetitorHandle, platform: str) -> list[HandPost]:
    """The posts staff entered for this competitor on one network (by each post's link)."""
    return [p for p in (who.by_hand.posts if who.by_hand else []) if platform_of(p.url) == platform]


def hand_platforms(who: CompetitorHandle) -> dict[LinkPlatform, str]:
    """Each network this competitor has posts entered by hand on, with its first post's link."""
    out: dict[LinkPlatform, str] = {}
    for p in who.by_hand.posts if who.by_hand else []:
        out.setdefault(platform_of(p.url), p.url)
    return out


def _profile(
    who: CompetitorHandle,
    platform: LinkPlatform,
    handle: str,
    url: str,
    note: str,
    followers: int | None,
    merged: list[tuple[SocialPost, HandPost | None]],
    read_ok: bool,
) -> CompetitorProfile:
    hand = who.by_hand
    posts = [engagement(p, followers, hand=h) for p, h in merged]
    entered = sum(1 for _, h in merged if h is not None)
    if hand and entered:
        note = (f"{note} " if note else "") + (
            f"Staff entered {entered} post{'s' if entered != 1 else ''} by hand on {hand.checked_at}."
        )
    by_f = [p.er for p in posts if p.er is not None and p.er_by == "followers"]
    by_v = [p.er for p in posts if p.er is not None and p.er_by == "views"]
    out = CompetitorProfile(
        name=who.name,
        platform=platform,
        handle=handle,
        url=url,
        read_ok=read_ok or bool(posts),
        note=note[:400],
        followers=followers,
        posts=posts,
        median_er=round(median(by_f), 5) if by_f else None,
        median_er_views=round(median(by_v), 5) if by_v else None,
    )
    ranked = [(s, p) for p in posts if (s := strength(p, out)) is not None]
    top = max(ranked, key=lambda sp: sp[0])[1] if ranked else None
    out.top_post_url = top.url if top else None
    return out


def summarise(who: CompetitorHandle, profile: SocialProfile) -> CompetitorProfile:
    """One read account, with the posts staff entered by hand on the same network merged in."""
    hand_posts = {post_key(p.url): p for p in _hand_on(who, profile.platform)}
    read = profile.recent_posts if profile.read_ok else []
    merged: list[tuple[SocialPost, HandPost | None]] = []
    for p in read:
        h = hand_posts.pop(post_key(p.url), None) if p.url else None
        merged.append((_completed(p, h), h) if h else (p, None))
    merged += [(_from_hand(h), h) for h in hand_posts.values()]
    followers = profile.followers if profile.read_ok and profile.followers is not None else None
    if followers is None and who.by_hand:
        followers = who.by_hand.followers.get(profile.platform)
    return _profile(
        who, profile.platform, profile.handle, profile.url, profile.note, followers, merged, profile.read_ok
    )


def from_hand(
    who: CompetitorHandle, platform: LinkPlatform, url: str, handle: str, note: str = ""
) -> CompetitorProfile | None:
    """An account Athena does not read (TikTok, YouTube...), from the posts staff entered for it."""
    posts = _hand_on(who, platform)
    if not posts:
        return None
    followers = who.by_hand.followers.get(platform) if who.by_hand else None
    return _profile(who, platform, handle, url, note, followers, [(_from_hand(h), h) for h in posts], False)


# --- similarity (ADR-0060): information at the gates, never a block -----------------------------

_STOP = frozenset(
    [
        "the",
        "and",
        "for",
        "you",
        "your",
        "our",
        "with",
        "this",
        "that",
        "are",
        "was",
        "from",
        "all",
        "but",
        "not",
        "have",
        "has",
        "get",
        "its",
        "just",
        "now",
    ]
)
CLOSE = 0.6  # share of the shorter text's words found in the other
MIN_WORDS = 4  # shorter texts than this are too generic to call close


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in _STOP}


def closeness(a: str, b: str) -> float:
    """How much of the shorter text the longer one repeats: catches a reused tagline inside a caption."""
    wa, wb = _words(a), _words(b)
    if min(len(wa), len(wb)) < MIN_WORDS:
        return 0.0
    return len(wa & wb) / min(len(wa), len(wb))


def latest_posts(db: Session, workspace_id: uuid.UUID) -> CompetitorPosts | None:
    from athena.db.tables import Artifact

    row = db.scalars(
        select(Artifact)
        .where(Artifact.workspace_id == workspace_id, Artifact.kind == "CompetitorPosts")
        .order_by(Artifact.created_at.desc())
        .limit(1)
    ).first()
    return CompetitorPosts.model_validate(row.body) if row else None


def close_matches(texts: list[str], posts: CompetitorPosts | None, limit: int = 2) -> list[CompetitorMatch]:
    """Competitor posts close to any of our texts (hook, headlines, captions), closest first."""
    from athena.schemas.api import CompetitorMatch

    if posts is None:
        return []
    found: dict[str, CompetitorMatch] = {}
    for who in posts.competitors:
        for p in who.posts:
            if not p.caption:
                continue
            score = max((closeness(t, p.caption) for t in texts if t), default=0.0)
            key = p.url or p.caption[:80]
            if score >= CLOSE and (key not in found or found[key].score < score):
                found[key] = CompetitorMatch(
                    name=who.name, url=p.url, excerpt=p.caption[:140], score=round(score, 2)
                )
    return sorted(found.values(), key=lambda m: -m.score)[:limit]


def close_pictures(hashes: list[str], posts: CompetitorPosts | None, limit: int = 2) -> list[CompetitorMatch]:
    """Competitor posts whose picture is close to any of ours (ADR-0060), closest first. Shown with a
    link at the gates and in the provenance sheet; never a block."""
    from athena.schemas.api import CompetitorMatch
    from athena.similarity import CLOSE_BITS, distance, similarity

    if posts is None or not hashes:
        return []
    found: dict[str, CompetitorMatch] = {}
    for who in posts.competitors:
        for p in who.posts:
            if not p.image_hash:
                continue
            best = min(hashes, key=lambda h: distance(h, p.image_hash or h))
            if distance(best, p.image_hash) > CLOSE_BITS:
                continue
            key = p.url or p.image_hash
            score = similarity(best, p.image_hash)
            if key not in found or found[key].score < score:
                found[key] = CompetitorMatch(
                    name=who.name, url=p.url, excerpt=(p.caption or "Their picture")[:140], score=score
                )
    return sorted(found.values(), key=lambda m: -m.score)[:limit]


# --- the findings a plan uses (ADR-0061 with ADR-0031 and ADR-0063) -------------------------------


_POST_ID = re.compile(r"^c(\d+)p(\d+)$")


def post_and_account(
    found: CompetitorPosts | None, post_id: str
) -> tuple[CompetitorPost, CompetitorProfile] | None:
    """The post an id like c2p5 stands for (competitor 2's fifth post in the read), with its account."""
    m = _POST_ID.match(post_id)
    if found is None or m is None:
        return None
    ci, n = int(m.group(1)) - 1, int(m.group(2)) - 1
    if ci >= len(found.competitors) or n >= len(found.competitors[ci].posts):
        return None
    who = found.competitors[ci]
    return who.posts[n], who


def post_by_id(found: CompetitorPosts | None, post_id: str) -> CompetitorPost | None:
    """The post an id like c2p5 stands for: competitor 2's fifth post in the read (ADR-0061)."""
    got = post_and_account(found, post_id)
    return got[0] if got else None


def _cited(db: Session, run_id: uuid.UUID | None) -> dict[str, EvidencePost]:
    """What each id a landscape cites stands for: an analysed post (c1p3) or a website (w1)."""
    from athena.db.tables import Artifact

    if run_id is None:
        return {}
    kinds = ("PostAnalyses", "CompetitorSites", "CompetitorPosts", "CompetitorAds")
    rows = {
        a.kind: a
        for a in db.scalars(
            select(Artifact)
            .where(Artifact.run_id == run_id, Artifact.kind.in_(kinds))
            .order_by(Artifact.created_at)
        )
    }
    posts_row = rows.get("CompetitorPosts")
    found = CompetitorPosts.model_validate(posts_row.body) if posts_row else None
    out: dict[str, EvidencePost] = {}
    if "PostAnalyses" in rows:
        for a in PostAnalyses.model_validate(rows["PostAnalyses"].body).posts:
            got = post_and_account(found, a.post_id)
            post, who = got if got else (None, None)
            out[a.post_id] = EvidencePost(
                post_id=a.post_id,
                competitor=a.competitor,
                url=a.url,
                er=a.er,
                er_by=a.er_by,
                caption=(post.caption if post else "")[:300],
                pillar=a.pillar,
                hook=a.hook,
                staff_pillar=a.staff_pillar or "",
                staff_hook=a.staff_hook,
                staff_breakdown=post.staff_breakdown if post else "",
                platform=who.platform if who else "",
                format=post.format if post else None,
                posted_at=post.posted_at if post else None,
                likes=post.likes if post else None,
                comments=post.comments if post else None,
                shares=post.shares if post else None,
                saves=post.saves if post else None,
                views=post.views if post else None,
                followers=who.followers if who else None,
                by_hand=post.by_hand if post else False,
                er_basis=post.er_basis if post else [],
                checked_at=found.checked_at if found else None,
            )
    if "CompetitorAds" in rows:  # ADR-0010: an ad a finding cites (d1) opens as its words and link
        for ad in CompetitorAds.model_validate(rows["CompetitorAds"].body).ads:
            out[ad.ad_id] = EvidencePost(
                post_id=ad.ad_id,
                competitor=ad.competitor,
                url=ad.url,
                caption=(f"{ad.headline} - " if ad.headline else "") + ad.text[:280],
            )
    if "CompetitorSites" in rows:
        sites = CompetitorSites.model_validate(rows["CompetitorSites"].body).sites
        for n, s in enumerate(sites, start=1):
            out[f"w{n}"] = EvidencePost(post_id=f"w{n}", competitor=s.name, url=s.website)
    return out


# --- competitors per client and per campaign (ADR-0075) -------------------------------------------


def run_campaign(db: Session, run_id: uuid.UUID | None) -> str | None:
    """The campaign a competitor read (or analysis) was made for; None for the client's own."""
    from athena.db.tables import Artifact

    if run_id is None:
        return None
    row = db.scalars(
        select(Artifact).where(Artifact.run_id == run_id, Artifact.kind == "CompetitorScope")
    ).first()
    return str(row.body.get("campaign_id")) if row else None


def campaign_list(db: Session, workspace_id: uuid.UUID, campaign_id: str) -> Artifact | None:
    """The latest version of one campaign's own competitor list."""
    from athena.db.tables import Artifact

    return db.scalars(
        select(Artifact)
        .where(
            Artifact.workspace_id == workspace_id,
            Artifact.kind == "CampaignCompetitorSet",
            Artifact.body["campaign_id"].astext == campaign_id,
        )
        .order_by(Artifact.created_at.desc())
    ).first()


def competitors_for(db: Session, workspace_id: uuid.UUID, campaign_id: str | None) -> list[CompetitorHandle]:
    """Who a read covers: the client's competitors, then the campaign's own when it is a campaign read."""
    from athena.db.tables import Artifact

    client = db.scalars(
        select(Artifact)
        .where(Artifact.workspace_id == workspace_id, Artifact.kind == "CompetitorSet")
        .order_by(Artifact.created_at.desc())
    ).first()
    out = list(CompetitorSet.model_validate(client.body).competitors) if client else []
    own = campaign_list(db, workspace_id, campaign_id) if campaign_id else None
    if own is not None:
        out += CampaignCompetitorSet.model_validate(own.body).competitors
    return out


def in_scope(db: Session, run_id: uuid.UUID | None, campaign_id: str | None) -> bool:
    """A read the client page (campaign None) or a campaign may use: the client's, or that campaign's."""
    made_for = run_campaign(db, run_id)
    return made_for is None or (campaign_id is not None and made_for == campaign_id)


def latest_landscape(db: Session, workspace_id: uuid.UUID, campaign_id: str | None = None) -> Artifact | None:
    """The newest landscape the client page, or one campaign, may use (ADR-0075)."""
    from athena.db.tables import Artifact

    for row in db.scalars(
        select(Artifact)
        .where(Artifact.workspace_id == workspace_id, Artifact.kind == "CompetitorLandscape")
        .order_by(Artifact.created_at.desc())
        .limit(50)
    ):
        if in_scope(db, row.run_id, campaign_id):
            return row
    return None


def evidence_for(
    db: Session, workspace_id: uuid.UUID, pick: CompetitorPick | None, campaign_id: str | None = None
) -> tuple[CompetitorEvidence, uuid.UUID] | None:
    """The findings to pin to a new plan, and the landscape they come from.

    Staff's pick when they made one (checked against this client's landscapes); otherwise every
    finding of the client's latest landscape. None when there is no landscape to use."""
    from fastapi import HTTPException, status

    from athena.db.tables import Artifact

    if pick is None:
        row = latest_landscape(db, workspace_id, campaign_id)
        if row is None:
            return None
    else:
        row = db.scalars(
            select(Artifact).where(
                Artifact.artifact_id == pick.landscape_id,
                Artifact.workspace_id == workspace_id,
                Artifact.kind == "CompetitorLandscape",
            )
        ).first()
        if row is None or not in_scope(db, row.run_id, campaign_id):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "That competitor research is not this client's or this campaign's. "
                "Reload the page and choose again.",
            )
    land = CompetitorLandscape.model_validate(row.body)
    every = landscape_findings(land)
    if pick is not None:
        known = {fid for fid, _, _ in every}
        unknown = [f for f in pick.findings if f not in known]
        if unknown:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Some chosen findings are not in that competitor research. Reload the page and choose again.",
            )
        every = [x for x in every if x[0] in set(pick.findings)]
    cited = _cited(db, row.run_id)
    findings = [
        PinnedFinding(
            id=fid,
            section=sec,
            text=f.text,
            post_ids=f.post_ids,
            posts=[cited[i] for i in f.post_ids if i in cited],
        )
        for fid, sec, f in every
    ]
    evidence = CompetitorEvidence(
        landscape_id=str(row.artifact_id),
        checked_at=land.checked_at,
        chosen="staff" if pick is not None else "all_by_default",
        competitors=land.competitors if findings else [],
        findings=findings,
    )
    return evidence, row.artifact_id


DIRECTIONS = "each direction should say how it stands apart"
LATER = "the plan should stand apart from them"


def evidence_text(evidence: CompetitorEvidence, aim: str = DIRECTIONS) -> str:
    """The pinned findings as prompt text; "" when none were chosen."""
    if not evidence.findings:
        return ""
    label = {"works": "Works for them", "white_space": "Nobody owns", "stand_apart": "Way to stand apart"}
    lines = [f"\n\nCompetitors' posts (read {evidence.checked_at}; {aim}):"]
    lines += [f"- {label[f.section]}: {f.text}" for f in evidence.findings]
    return "\n".join(lines)


def client_benchmark(db: Session, workspace_id: uuid.UUID) -> list[CompetitorProfile]:
    """The client's own social pages as the brand library last read them, rated by the same rule as
    the competitors' (ADR-0061), one per platform: the benchmark to compare them with."""
    from athena.db.tables import Artifact, Workspace
    from athena.schemas.brand import SocialProfile

    ws = db.get(Workspace, workspace_id)
    rows = db.scalars(
        select(Artifact)
        .where(Artifact.workspace_id == workspace_id, Artifact.kind == "SocialProfile")
        .order_by(Artifact.created_at.desc())
    )
    out: dict[str, CompetitorProfile] = {}
    for row in rows:
        p = SocialProfile.model_validate(row.body)
        if p.platform in out or not p.read_ok:
            continue
        who = CompetitorHandle(
            name=ws.name if ws else "This client", platform=cast("Platform", p.platform), handle=p.handle
        )
        out[p.platform] = summarise(who, p)
    return list(out.values())
