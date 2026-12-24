"""ADR-0061: staff choose which competitor findings a plan uses, and the plan keeps them (ADR-0031).

Also the parts of ADR-0061 that the Graph reads leave out: posts entered by hand, and reels rated by
views rather than followers.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from athena.api import routes_competitors
from athena.competitors import engagement, strength, summarise
from athena.orchestration import runner
from athena.schemas.brand import CompetitorHandle, HandEntered, SocialPost, SocialProfile
from athena.steps import brand_library as bl
from athena.steps import competitor_ads, competitor_sites, social  # noqa: F401
from tests.test_clients import _new, client  # noqa: F401  (fixture)
from tests.test_planning import ByPrompt, _briefed, confirm_alignment, planner  # noqa: F401  (fixture)

# --- rates: views for reels, followers otherwise ----------------------------------------------------


def test_a_reel_is_rated_by_views_and_falls_back_to_followers_without_them() -> None:
    reel = engagement(
        SocialPost(url="r", format="reel", likes=80, comments=10, shares=5, saves=5, views=4000), 10_000
    )
    assert reel.er == 0.025 and reel.er_by == "views"
    assert reel.er_basis == ["likes", "comments", "shares", "saves"]
    no_views = engagement(SocialPost(url="r", format="video", likes=80, comments=20), 10_000)
    assert no_views.er == 0.01 and no_views.er_by == "followers"  # labelled, never passed off as views
    image = engagement(SocialPost(url="i", format="image", likes=100, views=500), 10_000)
    assert image.er == 0.01 and image.er_by == "followers"  # views only count for reels and videos
    assert engagement(SocialPost(url="x", format="reel", views=900), None).er is None  # no interactions


def test_top_posts_are_ranked_against_the_median_on_their_own_basis() -> None:
    profile = SocialProfile(
        platform="instagram",
        handle="@rival",
        url="https://www.instagram.com/rival/",
        read_ok=True,
        followers=10_000,
        recent_posts=[
            SocialPost(url="img1", format="image", likes=100),  # 1% by followers
            SocialPost(url="img2", format="image", likes=300),  # 3% by followers: 1.5× its median
            SocialPost(url="reel1", format="reel", likes=400, views=10_000),  # 4% by views
            SocialPost(url="reel2", format="reel", likes=1200, views=10_000),  # 12% by views: 1.5× median
            SocialPost(url="reel3", format="reel", likes=2000, views=10_000),  # 20% by views: 2.5× median
        ],
        checked_at="2026-11-08",
    )
    who = summarise(CompetitorHandle(name="Rival", platform="instagram", handle="@rival"), profile)
    assert who.median_er == 0.02 and who.median_er_views == 0.12
    assert who.top_post_url == "reel3"
    by_url = {p.url: p for p in who.posts}
    assert strength(by_url["img2"], who) == pytest.approx(1.5)
    assert strength(by_url["reel2"], who) == pytest.approx(1.0)
    picked = [p.url for _, p in social._picked(who)]  # pyright: ignore[reportPrivateUsage]
    assert picked[:2] == ["reel3", "img2"]  # a strong image is not crowded out by every reel
    # ADR-0061 step 4: only reels and videos are broken down, strongest first, at most three.
    reels = [p.url for _, p in social._top_reels(who)]  # pyright: ignore[reportPrivateUsage]
    assert reels == ["reel3", "reel2", "reel1"]


# --- posts entered by hand --------------------------------------------------------------------------

HAND = {
    "checked_at": "2026-11-07",
    "followers": {"instagram": 8000},
    "posts": [
        {
            "url": "https://www.instagram.com/p/AAA/",
            "caption": "Our 4am bake, start to finish",
            "format": "reel",
            "likes": 300,
            "comments": 20,
            "views": 6400,
        },
        {"url": "https://instagram.com/p/BBB", "format": "reel", "views": 5000, "saves": 40},
    ],
}


def test_hand_entered_posts_fill_gaps_and_never_overwrite_a_read() -> None:
    who = CompetitorHandle(
        name="Kampong Crumb",
        platform="instagram",
        handle="@kampongcrumb",
        by_hand=HandEntered.model_validate(HAND),
    )
    read = SocialProfile(
        platform="instagram",
        handle="@kampongcrumb",
        url="https://www.instagram.com/kampongcrumb/",
        read_ok=True,
        followers=10_000,
        recent_posts=[
            SocialPost(url="https://www.instagram.com/p/BBB/", format="video", likes=200, comments=10)
        ],
        checked_at="2026-11-08",
    )
    out = summarise(who, read)
    by_url = {p.url: p for p in out.posts}
    bbb = by_url["https://www.instagram.com/p/BBB/"]
    assert bbb.format == "video" and bbb.likes == 200  # what the read gave stays
    assert bbb.views == 5000 and bbb.saves == 40 and bbb.by_hand  # staff added what it lacked
    assert bbb.er == 0.05 and bbb.er_by == "views"  # (200 + 10 + 40) ÷ 5000
    aaa = by_url["https://www.instagram.com/p/AAA/"]
    assert aaa.by_hand and aaa.er == 0.05 and aaa.caption.startswith("Our 4am bake")
    assert out.followers == 10_000  # the read's count wins over the one typed in
    assert "Staff entered 2 posts by hand on 2026-11-07." in out.note

    unread = read.model_copy(update={"read_ok": False, "recent_posts": [], "followers": None})
    only_hand = summarise(who, unread)
    assert only_hand.read_ok and len(only_hand.posts) == 2 and only_hand.followers == 8000


@pytest.mark.parametrize(
    ("url", "why"),
    [
        ("http://www.instagram.com/p/AAA/", "https link"),
        ("https://shop.example.com/p/1", "on a social network"),
        ("https://user:pw@instagram.com/p/AAA/", "https link"),
    ],
)
def test_a_hand_entered_post_needs_its_own_link_on_the_right_network(url: str, why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        CompetitorHandle(
            name="Rival",
            platform="instagram",
            handle="@rival",
            by_hand=HandEntered.model_validate({"checked_at": "2026-11-07", "posts": [{"url": url}]}),
        )
    with pytest.raises(ValidationError, match="already in the list"):
        CompetitorHandle(
            name="Rival",
            platform="instagram",
            handle="@rival",
            by_hand=HandEntered.model_validate(
                {
                    "checked_at": "2026-11-07",
                    "posts": [
                        {"url": "https://instagram.com/p/A"},
                        {"url": "https://www.instagram.com/p/A/"},
                    ],
                }
            ),
        )


def test_a_competitor_meta_cannot_read_is_studied_from_posts_entered_by_hand(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def run_now(ids: Iterable[uuid.UUID]) -> None:
        for i in list(ids):
            run_now(runner.execute(i, worker_id="test").enqueue)

    monkeypatch.setattr(routes_competitors, "enqueue", run_now)
    monkeypatch.setattr(bl, "_has_firecrawl_key", lambda: False)  # no Meta source and no Firecrawl
    k = _new(client, "Hand Entry Bakery")
    url = f"/api/clients/{k['id']}/competitors"
    shop = {**HAND, "posts": [{"url": "https://shopee.sg/kc/123"}]}
    bad = {"name": "Kampong Crumb", "platform": "instagram", "handle": "@kc", "by_hand": shop}
    assert client.put(url, json={"competitors": [bad]}).status_code == 422  # a shop page is not a post
    saved = client.put(
        url,
        json={
            "competitors": [
                {"name": "Kampong Crumb", "platform": "instagram", "handle": "@kc", "by_hand": HAND}
            ]
        },
    )
    assert saved.status_code == 200, saved.text
    assert client.post(f"{url}/collect").status_code == 202
    view = client.get(url).json()
    who = view["posts"]["competitors"][0]
    assert who["read_ok"] and [p["by_hand"] for p in who["posts"]] == [True, True]
    assert who["median_er_views"] == pytest.approx(0.029) and who["median_er"] is None  # 5% and 0.8%
    collect = next(s for s in view["steps"] if s["step"] == "social.collect")
    assert "Kampong Crumb: 2 posts, 2 entered by hand" in collect["items"]


def test_posts_on_networks_athena_does_not_read_become_accounts_of_their_own(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def run_now(ids: Iterable[uuid.UUID]) -> None:
        for i in list(ids):
            run_now(runner.execute(i, worker_id="test").enqueue)

    monkeypatch.setattr(routes_competitors, "enqueue", run_now)
    monkeypatch.setattr(bl, "_has_firecrawl_key", lambda: False)
    k = _new(client, "Many Networks Bakery")
    url = f"/api/clients/{k['id']}/competitors"
    rival = {
        "name": "Kampong Crumb",
        "links": [{"platform": "tiktok", "url": "https://www.tiktok.com/@kc"}],
        "by_hand": {
            "checked_at": "2026-11-07",
            "followers": {"tiktok": 20_000},
            "posts": [
                {
                    "url": "https://www.tiktok.com/@kc/video/1",
                    "format": "video",
                    "likes": 900,
                    "views": 30_000,
                },
                {"url": "https://www.youtube.com/shorts/abc", "format": "video", "likes": 40, "views": 2000},
            ],
        },
    }
    assert client.put(url, json={"competitors": [rival]}).status_code == 200
    assert client.post(f"{url}/collect").status_code == 202
    found = {c["platform"]: c for c in client.get(url).json()["posts"]["competitors"]}
    tiktok = found["tiktok"]  # its link, studied from the post entered for it
    assert (
        tiktok["read_ok"] and tiktok["followers"] == 20_000 and tiktok["url"] == "https://www.tiktok.com/@kc"
    )
    assert [p["er"] for p in tiktok["posts"]] == [0.03] and tiktok["posts"][0]["er_by"] == "views"
    youtube = found["youtube"]  # no link for it: an account of its own, from its post
    assert youtube["read_ok"] and youtube["followers"] is None and youtube["posts"][0]["er"] == 0.02
    assert youtube["handle"] == "youtube (by hand)"


# --- the findings a plan uses ------------------------------------------------------------------------


def _landscape(client_id: str, white_space: str, *, cite_url: str | None = None) -> str:
    """A competitor landscape for the client, made by a competitors run, citing post c1p2."""
    from athena.artifacts import NewArtifact, write_artifact
    from athena.config import get_settings
    from athena.db.engine import get_sessionmaker
    from athena.orchestration import engine

    ws = uuid.UUID(client_id)
    tenant = uuid.UUID(get_settings().tenant_id)
    with get_sessionmaker().begin() as s:
        run_id, _ = engine.start_run(s, "competitors", workspace_id=ws)
        if cite_url:
            write_artifact(
                s,
                NewArtifact(
                    kind="CompetitorPosts",
                    body={
                        "checked_at": "2026-11-08",
                        "competitors": [
                            {
                                "name": "Kampong Crumb",
                                "platform": "instagram",
                                "handle": "@kc",
                                "url": "https://www.instagram.com/kc/",
                                "read_ok": True,
                                "posts": [
                                    {"url": "https://www.instagram.com/p/ZZZ/", "caption": "Recipe carousel"},
                                    {"url": cite_url, "caption": "Our 4am shift, start to finish"},
                                ],
                            }
                        ],
                    },
                ),
                tenant_id=tenant,
                producer="test",
                workspace_id=ws,
                run_id=run_id,
            )
            write_artifact(
                s,
                NewArtifact(
                    kind="PostAnalyses",
                    body={
                        "posts": [
                            {
                                "post_id": "c1p2",
                                "competitor": "Kampong Crumb",
                                "url": cite_url,
                                "er": 0.05,
                                "er_by": "views",
                                "hook": "4am",
                                "hook_mechanism": "a reveal",
                                "topic": "baking",
                                "format": "reel",
                                "pillar": "personal_story",
                            }
                        ]
                    },
                ),
                tenant_id=tenant,
                producer="test",
                workspace_id=ws,
                run_id=run_id,
            )
        aid = write_artifact(
            s,
            NewArtifact(
                kind="CompetitorLandscape",
                body={
                    "checked_at": "2026-11-08",
                    "works": [{"text": "Recipe carousels earn saves", "post_ids": ["c1p1"]}],
                    "white_space": [{"text": white_space, "post_ids": ["c1p2"]}],
                    "stand_apart": [{"text": "Name the bakers", "post_ids": ["c1p2"]}],
                },
            ),
            tenant_id=tenant,
            producer="test",
            workspace_id=ws,
            run_id=run_id,
        )
    return str(aid)


def _alignment_requests(planner: ByPrompt, since: int = 0) -> list[Any]:  # noqa: F811
    return [q for q in planner.requests[since:] if "Before anyone writes creative directions" in q.system]


def test_a_plan_uses_only_the_findings_staff_chose_and_keeps_them(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,  # noqa: F811
) -> None:
    from sqlalchemy import select

    from athena.db.engine import get_sessionmaker
    from athena.db.tables import Artifact, ArtifactInput

    k, camp = _briefed(client, "Chosen Findings Bakery")
    post = "https://www.instagram.com/p/AAA/"
    land = _landscape(k["id"], "Nobody shows the 4am shift", cite_url=post)
    view = client.get(f"/api/clients/{k['id']}/competitors").json()
    assert view["landscape_id"] == land

    plan_url = f"/api/campaigns/{camp['id']}/plan"
    unknown = client.post(plan_url, json={"competitors": {"landscape_id": land, "findings": ["works-9"]}})
    assert unknown.status_code == 422 and "not in that competitor research" in unknown.text
    other, _ = _briefed(client, "Someone Else's Bakery")
    theirs = _landscape(other["id"], "Not for you")
    stolen = client.post(plan_url, json={"competitors": {"landscape_id": theirs, "findings": []}})
    assert stolen.status_code == 422 and "not this client's" in stolen.text

    r = client.post(plan_url, json={"competitors": {"landscape_id": land, "findings": ["white_space-1"]}})
    assert r.status_code == 202, r.text
    asked = _alignment_requests(planner)[-1].messages[0].content
    assert "Nobody owns: Nobody shows the 4am shift" in asked
    assert "Recipe carousels earn saves" not in asked and "Name the bakers" not in asked
    pinned = r.json()["plan"]["competitors"]
    assert pinned["chosen"] == "staff" and pinned["landscape_id"] == land
    assert [f["id"] for f in pinned["findings"]] == ["white_space-1"]
    shown = pinned["findings"][0]["posts"][0]
    assert {
        k: shown[k] for k in ("post_id", "competitor", "url", "er", "er_by", "caption", "pillar", "hook")
    } == {
        "post_id": "c1p2",
        "competitor": "Kampong Crumb",
        "url": post,
        "er": 0.05,
        "er_by": "views",
        "caption": "Our 4am shift, start to finish",
        "pillar": "personal_story",
        "hook": "4am",
    }
    assert shown["platform"] == "instagram" and shown["checked_at"] == "2026-11-08"  # for the evidence view
    with get_sessionmaker()() as s:
        run = uuid.UUID(r.json()["plan"]["run_id"])
        evidence = s.scalars(
            select(Artifact).where(Artifact.run_id == run, Artifact.kind == "CompetitorEvidence")
        ).one()
        alignment = s.scalars(
            select(Artifact).where(Artifact.run_id == run, Artifact.kind == "StrategyAlignment")
        ).one()
        roles = {
            (i.input_artifact_id, i.role)
            for i in s.scalars(
                select(ArtifactInput).where(ArtifactInput.artifact_id == alignment.artifact_id)
            )
        }
    assert (evidence.artifact_id, "competitor_evidence") in roles  # provenance (ADR-0005)

    # Reading the competitors again does not change this plan: a regenerated step keeps the pick.
    _landscape(k["id"], "A newer finding nobody chose")
    before = len(planner.requests)
    again = client.post(f"/api/campaigns/{camp['id']}/plan/rerun", json={"step": "alignment"})
    assert again.status_code == 202, again.text
    redo = _alignment_requests(planner, before)[-1].messages[0].content
    assert "Nobody shows the 4am shift" in redo and "A newer finding" not in redo
    assert again.json()["plan"]["competitors"]["findings"][0]["id"] == "white_space-1"
    plan = confirm_alignment(client, camp["id"])["plan"]
    lens = next(q for q in planner.requests[before:] if "proposing one campaign direction" in q.system)
    assert "Nobody shows the 4am shift" in lens.messages[0].content
    assert plan["competitors"]["chosen"] == "staff"

    # The strategy, the calendar and the posts read the same pinned findings, never the newer read.
    before = len(planner.requests)
    r = client.post(f"/api/campaigns/{camp['id']}/strategy-pick", json={"direction_index": 0})
    assert r.status_code == 200, r.text
    later = planner.requests[before:]
    for marker in ("You write the campaign strategy", "assign a theme", "You plan social media posts"):
        q = next(q for q in later if marker in q.system)
        text = q.messages[0].content
        assert "Nobody owns: Nobody shows the 4am shift" in text, marker
        assert "the plan should stand apart from them" in text and "A newer finding" not in text, marker
    gate = r.json()["plan"]
    with get_sessionmaker()() as s:
        run = uuid.UUID(gate["run_id"])
        pinned_id = s.scalars(
            select(Artifact.artifact_id).where(Artifact.run_id == run, Artifact.kind == "CompetitorEvidence")
        ).one()
        for kind in ("CampaignStrategy", "ContentCalendar", "Concept"):
            made = s.scalars(select(Artifact).where(Artifact.run_id == run, Artifact.kind == kind)).first()
            assert made is not None, kind
            used = s.scalars(
                select(ArtifactInput.input_artifact_id).where(ArtifactInput.artifact_id == made.artifact_id)
            ).all()
            assert pinned_id in used, kind

    # An always-on month reuses the strategy, and the findings it was written from.
    before = len(planner.requests)
    month = client.post(f"/api/campaigns/{camp['id']}/months", json={"month": "2027-01"})
    assert month.status_code == 202, month.text
    assert month.json()["plan"]["competitors"]["findings"][0]["id"] == "white_space-1"
    posts = next(q for q in planner.requests[before:] if "You plan social media posts" in q.system)
    assert "Nobody shows the 4am shift" in posts.messages[0].content


def test_without_a_choice_a_plan_pins_every_finding_and_an_empty_choice_uses_none(
    client: TestClient,  # noqa: F811
    planner: ByPrompt,  # noqa: F811
) -> None:
    k, camp = _briefed(client, "Default Findings Bakery")
    land = _landscape(k["id"], "Nobody shows the 4am shift")
    r = client.post(f"/api/campaigns/{camp['id']}/plan", json={})
    assert r.status_code == 202, r.text
    pinned = r.json()["plan"]["competitors"]
    assert pinned["chosen"] == "all_by_default" and len(pinned["findings"]) == 3
    assert "Way to stand apart: Name the bakers" in _alignment_requests(planner)[-1].messages[0].content

    _k2, camp2 = _briefed(client, "No Findings Bakery")
    land2 = _landscape(_k2["id"], "Nobody shows the 4am shift")
    before = len(planner.requests)
    r = client.post(
        f"/api/campaigns/{camp2['id']}/plan", json={"competitors": {"landscape_id": land2, "findings": []}}
    )
    assert r.status_code == 202, r.text
    assert r.json()["plan"]["competitors"]["findings"] == []
    assert "Competitors' posts" not in _alignment_requests(planner, before)[-1].messages[0].content
    assert land != land2


# --- the social research panel (#77) ------------------------------------------------


def test_the_panel_shows_each_read_with_staff_labels_beside_the_ais(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from athena.llm import providers as llm_providers
    from tests.test_competitors import _ByPrompt

    def run_now(ids: Iterable[uuid.UUID]) -> None:
        for i in list(ids):
            run_now(runner.execute(i, worker_id="test").enqueue)

    fake = _ByPrompt()
    for name in ("anthropic", "openai", "google_ai", "google_ai_free", "openai_codex"):
        monkeypatch.setitem(llm_providers.PROVIDERS, name, fake)
    monkeypatch.setattr(routes_competitors, "enqueue", run_now)
    monkeypatch.setattr(bl, "_has_firecrawl_key", lambda: False)
    monkeypatch.setattr(social, "_download", lambda url: None)
    k = _new(client, "Panel Bakery")
    url = f"/api/clients/{k['id']}/competitors"
    labelled = {
        "checked_at": "2026-11-07",
        "followers": {"instagram": 8000},
        "posts": [
            {
                "url": "https://www.instagram.com/p/AAA/",
                "caption": "Our 4am bake, start to finish",
                "format": "reel",
                "likes": 300,
                "views": 6400,
                "pillar": "personal_story",
                "hook": "The 4am alarm",
                "breakdown": "Opens on the alarm clock, then the dough, then the queue.",
            },
            {"url": "https://www.instagram.com/p/BBB/", "format": "image", "likes": 80},
        ],
    }
    rival = {"name": "Kampong Crumb", "platform": "instagram", "handle": "@kc", "by_hand": labelled}
    assert client.put(url, json={"competitors": [rival]}).status_code == 200
    assert client.post(f"{url}/collect").status_code == 202
    assert client.get(url).json()["state"] == "ready"

    reads = client.get(f"{url}/reads").json()
    assert len(reads) == 1 and reads[0]["posts"] == 2 and reads[0]["findings"] == 3
    snap = client.get(f"{url}/reads/{reads[0]['landscape_id']}").json()
    post = snap["posts"]["competitors"][0]["posts"][0]
    assert post["staff_pillar"] == "personal_story" and post["staff_hook"] == "The 4am alarm"
    assert post["staff_breakdown"].startswith("Opens on the alarm clock")
    analysed = {a["post_id"]: a for a in snap["analyses"]["posts"]}
    assert analysed["c1p1"]["pillar"] == "promotional"  # the AI's reading
    assert analysed["c1p1"]["staff_pillar"] == "personal_story"  # the team's, beside it
    assert "the team's labels: pillar personal_story, hook 'The 4am alarm', breakdown: Opens" in (
        fake.landscape_input
    )
    other = _new(client, "Not Panel Bakery")
    stranger = client.get(f"/api/clients/{other['id']}/competitors/reads/{reads[0]['landscape_id']}")
    assert stranger.status_code == 404 and "not this client's" in stranger.text

    # "Analyse patterns with AI": the same analysis again on that read's posts, on demand.
    assert client.get(f"{url}/analysis").json() is None  # none yet
    before = list(fake.asked)
    started = client.post(f"{url}/reads/{reads[0]['landscape_id']}/analyse")
    assert started.status_code == 202, started.text
    done = client.get(f"{url}/analysis").json()
    assert done["state"] == "ready" and [x["step"] for x in done["steps"]] == [
        "social.post_analysis",
        "social.reel_breakdown",
        "social.landscape",
    ]
    # No page was read again; the top reel is broken down between the posts and the landscape.
    assert fake.asked[len(before) :] == ["post", "post", "reel", "landscape"]
    again = client.get(f"{url}/reads").json()
    assert len(again) == 2 and again[0]["landscape_id"] == done["landscape_id"]
    assert again[0]["analysed_again"] and not again[1]["analysed_again"]
    assert again[0]["posts_checked_at"] == again[1]["posts_checked_at"]  # the same posts, studied again
    snap2 = client.get(f"{url}/reads/{done['landscape_id']}").json()
    assert (
        snap2["posts"] == snap["posts"] and snap2["analyses"]["posts"][0]["staff_pillar"] == "personal_story"
    )
    # ADR-0061 step 4: the top reel was broken down, honestly: from its cover and caption, not the video.
    [reel] = snap2["reels"]["reels"]
    assert reel["watched_video"] is False and "not watched" in snap2["reels"]["note"]
    assert reel["post_id"].startswith("c1p") and reel["adaptations"] == ["Tear your own loaf at the counter"]
    refused = client.post(f"/api/clients/{other['id']}/competitors/reads/{reads[0]['landscape_id']}/analyse")
    assert refused.status_code == 404
    # A landscape with no posts behind it (made before reads kept them) has nothing to analyse.
    from athena.artifacts import NewArtifact, write_artifact
    from athena.config import get_settings
    from athena.db.engine import get_sessionmaker

    with get_sessionmaker().begin() as db:
        bare = write_artifact(
            db,
            NewArtifact(kind="CompetitorLandscape", body={"checked_at": "2026-10-01"}),
            tenant_id=uuid.UUID(get_settings().tenant_id),
            producer="test",
            workspace_id=uuid.UUID(k["id"]),
        )
    nothing = client.post(f"{url}/reads/{bare}/analyse")
    assert nothing.status_code == 409 and "no posts to analyse" in nothing.text


# --- competitors per client and per campaign (ADR-0075) ---------------------------------------------


def _another_campaign(c: TestClient, client_id: str) -> dict[str, Any]:
    from athena.db.engine import get_sessionmaker
    from athena.db.tables import Campaign
    from tests.test_planning import BRIEF

    with get_sessionmaker().begin() as s:
        camp = Campaign(
            workspace_id=uuid.UUID(client_id), name="Draft", status="brief_draft", created_by="test"
        )
        s.add(camp)
        s.flush()
        cid = str(camp.id)
    r = c.put(f"/api/campaigns/{cid}/brief", json={"name": "Kouign Amann week", "brief": BRIEF})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_campaign_keeps_its_own_competitors_and_reads_beside_the_clients(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from athena.llm import providers as llm_providers
    from tests.test_competitors import _ByPrompt

    def run_now(ids: Iterable[uuid.UUID]) -> None:
        for i in list(ids):
            run_now(runner.execute(i, worker_id="test").enqueue)

    fake = _ByPrompt()
    for name in ("anthropic", "openai", "google_ai", "google_ai_free", "openai_codex"):
        monkeypatch.setitem(llm_providers.PROVIDERS, name, fake)
    monkeypatch.setattr(routes_competitors, "enqueue", run_now)
    monkeypatch.setattr(bl, "_has_firecrawl_key", lambda: False)
    monkeypatch.setattr(social, "_download", lambda url: None)
    k, camp = _briefed(client, "Many Products Bakery")
    other = _another_campaign(client, k["id"])  # the same client, a different product
    clients_url = f"/api/clients/{k['id']}/competitors"
    camp_url = f"/api/campaigns/{camp['id']}/competitors"
    rival = {"name": "Kampong Crumb", "platform": "instagram", "handle": "@kc", "by_hand": HAND}
    assert client.put(clients_url, json={"competitors": [rival]}).status_code == 200
    assert client.post(clients_url + "/collect").status_code == 202
    client_read = client.get(clients_url).json()["landscape_id"]

    # The campaign's own competitor: one product's rival, with a post entered by hand.
    product = {
        "name": "Croissant Corner",
        "links": [{"platform": "tiktok", "url": "https://www.tiktok.com/@cc"}],
        "by_hand": {
            "checked_at": "2026-11-07",
            "posts": [
                {"url": "https://www.tiktok.com/@cc/video/9", "format": "video", "likes": 50, "views": 1000}
            ],
        },
    }
    view = client.get(camp_url).json()
    assert view["competitors"]["competitors"] == [] and view["client_competitors"] == ["Kampong Crumb"]
    saved = client.put(camp_url, json={"competitors": [product]})
    assert (
        saved.status_code == 200
        and saved.json()["competitors"]["competitors"][0]["name"] == "Croissant Corner"
    )
    assert client.get(f"/api/campaigns/{other['id']}/competitors").json()["competitors"]["competitors"] == []
    assert client.post(camp_url + "/collect").status_code == 202
    after = client.get(camp_url).json()
    assert after["state"] == "ready" and [s["step"] for s in after["steps"]][0] == "social.collect"

    # The client page still shows the client's own read; the campaign read stays with the campaign.
    assert client.get(clients_url).json()["landscape_id"] == client_read
    plain = client.get(f"{clients_url}/reads").json()
    assert [r["landscape_id"] for r in plain] == [client_read]
    mine = client.get(f"{clients_url}/reads", params={"campaign_id": camp["id"]}).json()
    assert len(mine) == 2 and mine[0]["campaign_id"] == camp["id"] and mine[1]["campaign_id"] is None
    snap = client.get(f"{clients_url}/reads/{mine[0]['landscape_id']}").json()
    names = [c["name"] for c in snap["posts"]["competitors"]]
    assert names == ["Kampong Crumb", "Croissant Corner"]  # the client's competitors, then the campaign's
    theirs = client.get(f"{clients_url}/reads", params={"campaign_id": other["id"]}).json()
    assert [r["landscape_id"] for r in theirs] == [client_read]  # not another campaign's read

    # Analysing a campaign read again keeps it with the campaign.
    assert client.post(f"{clients_url}/reads/{mine[0]['landscape_id']}/analyse").status_code == 202
    again = client.get(f"{clients_url}/reads", params={"campaign_id": camp["id"]}).json()
    assert again[0]["analysed_again"] and again[0]["campaign_id"] == camp["id"]
    assert [r["landscape_id"] for r in client.get(f"{clients_url}/reads").json()] == [client_read]

    # Another campaign cannot plan from this campaign's read.
    bad = client.post(
        f"/api/campaigns/{other['id']}/plan",
        json={"competitors": {"landscape_id": mine[0]["landscape_id"], "findings": []}},
    )
    assert bad.status_code == 422 and "not this client's or this campaign's" in bad.text


def test_hand_posts_take_the_teams_own_pillar_words_and_an_unknown_format() -> None:
    who = CompetitorHandle(
        name="fictional_bakery",
        by_hand=HandEntered.model_validate(
            {
                "checked_at": "2026-11-08",
                "followers": {"instagram": 1000},
                "posts": [
                    {
                        "url": "https://www.instagram.com/p/fresh/",
                        "format": None,
                        "likes": 0,
                        "pillar": "behind the scenes",
                        "hook": "Morning ritual",
                        "breakdown": "Staff noted an opening question",
                    }
                ],
            }
        ),
    )
    unread = SocialProfile(
        platform="instagram",
        handle="@x",
        url="https://www.instagram.com/x/",
        read_ok=False,
        checked_at="2026-11-08",
    )
    post = summarise(who, unread).posts[0]
    assert post.staff_pillar == "behind the scenes" and post.format is None
    assert post.likes == 0 and post.er == 0.0 and post.er_by == "followers"  # an explicit zero stays zero
    assert post.comments is None  # left blank: unknown, not zero
