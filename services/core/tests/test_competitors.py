"""Competitors' public posts (ADR-0061): the list per client, reading their pages, rates by code."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from athena.api import routes_competitors
from athena.competitors import engagement, summarise
from athena.orchestration import runner
from athena.schemas.brand import CompetitorHandle, SocialPost, SocialProfile
from athena.steps import brand_library as bl
from athena.steps import competitor_ads, competitor_sites, social  # noqa: F401  (registers the steps)
from tests.test_clients import _new, client  # noqa: F401  (fixture)
from tests.test_social import IG_MD, IG_META, _firecrawl


def test_engagement_counts_only_what_the_page_showed() -> None:
    both = engagement(SocialPost(url="u", likes=120, comments=30), followers=10_000)
    assert both.er == 0.015 and both.er_basis == ["likes", "comments"]
    likes_only = engagement(SocialPost(url="u", likes=50), followers=10_000)
    assert likes_only.er == 0.005 and likes_only.er_basis == ["likes"]  # labelled as likes alone
    assert engagement(SocialPost(url="u", likes=50), followers=None).er is None  # no followers, no rate
    assert engagement(SocialPost(url="u"), followers=10_000).er is None  # nothing shown: unknown, not 0
    p = SocialProfile(
        platform="instagram",
        handle="@other",
        url="https://www.instagram.com/other/",
        read_ok=True,
        followers=1000,
        recent_posts=[
            SocialPost(url="a", likes=10),
            SocialPost(url="b", likes=40, comments=10),
            SocialPost(url="c"),
        ],
        checked_at="2026-11-08",
    )
    s = summarise(CompetitorHandle(name="Other Bakery", platform="instagram", handle="@other"), p)
    assert s.median_er == 0.03 and s.top_post_url == "b" and len(s.posts) == 3


def test_a_client_lists_competitors_and_reads_their_pages(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def run_now(ids: Iterable[uuid.UUID]) -> None:
        for i in list(ids):
            run_now(runner.execute(i, worker_id="test").enqueue)

    monkeypatch.setattr(routes_competitors, "enqueue", run_now)
    monkeypatch.setattr(bl, "_has_firecrawl_key", lambda: True)
    monkeypatch.setattr(social, "firecrawl_client", lambda: _firecrawl(IG_META, IG_MD))
    monkeypatch.setattr(social, "_download", lambda url: None)  # no real picture fetches in tests
    k = _new(client, "Rival Watch Bakery")
    url = f"/api/clients/{k['id']}/competitors"
    assert client.get(url).json()["competitors"]["competitors"] == []
    assert client.post(f"{url}/collect").status_code == 409  # nothing to read yet
    saved = client.put(
        url,
        json={
            "competitors": [
                {
                    "name": "Kampong Crumb",
                    "platform": "instagram",
                    "handle": "https://www.instagram.com/kampongcrumb/",
                }
            ]
        },
    )
    first = saved.json()["competitors"]["competitors"][0]
    assert saved.status_code == 200 and first["handle"] == ""  # the first version's handle became a link
    assert first["links"][0]["platform"] == "instagram"
    assert first["links"][0]["url"] == "https://www.instagram.com/kampongcrumb/"
    r = client.post(f"{url}/collect")
    assert r.status_code == 202, r.text
    view = client.get(url).json()
    assert view["state"] == "ready" and view["error"] is None
    [c] = view["posts"]["competitors"]
    assert c["read_ok"] and c["followers"] == 12_400 and len(c["posts"]) == 2
    assert all(p["er"] is None and p["er_basis"] == [] for p in c["posts"])  # the page showed no counts


def test_closeness_catches_a_reused_tagline_but_not_generic_words() -> None:
    from athena.competitors import CLOSE, closeness

    tagline = "Baked fresh every morning in Tiong Bahru"
    caption = "Our croissants: baked fresh every morning in Tiong Bahru since 2005. Come early!"
    assert closeness(tagline, caption) >= CLOSE  # the whole tagline sits inside their caption
    assert closeness("Buy now", caption) == 0.0  # too short to call close
    assert closeness("Pineapple tarts for Chinese New Year hampers", caption) < CLOSE


class _ByPrompt:
    """A fake model for the competitor steps: answers by which prompt asks."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.landscape_input = ""

    def complete(self, request: Any) -> Any:
        from athena.llm.providers import Completion

        s = request.system
        if "one public social media post" in s:
            self.asked.append("post")
            body: dict[str, Any] = {
                "hook": "Fresh at 7am",
                "hook_mechanism": "a time",
                "topic": "morning bakes",
                "format": "single image",
                "pillar": "promotional",
                "emotion": "craving",
            }
        elif "You break down one strong short video" in s:  # ADR-0061 step 4
            self.asked.append("reel")
            body = {
                "hook_visual": "A loaf torn open",
                "why_hook_works": "Steam says fresh",
                "adaptations": ["Tear your own loaf at the counter"],
            }
        else:
            self.asked.append("landscape")
            self.landscape_input = request.messages[0].content
            body = {
                "competitors": [
                    {"name": "Kampong Crumb", "pillars": ["promotional"], "formats": ["single image"]}
                ],
                "works": [{"text": "Morning timing", "post_ids": ["c1p1"]}],
                "white_space": [
                    {"text": "Nobody shows the bakers", "post_ids": ["c1p2"]},
                    {"text": "Made up", "post_ids": ["c9p9"]},  # cites nothing real: dropped and counted
                ],
                "stand_apart": [
                    {"text": "Show the 4am shift", "post_ids": ["c1p1", "c1p2"]},
                    {"text": "Answer their Friday giveaway", "post_ids": ["n1"]},  # cites the team's note
                ],
            }
        return Completion(json.dumps(body), 100, 50)


def test_competitor_posts_are_analysed_and_the_landscape_cites_them(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from athena.llm import providers as llm_providers

    def run_now(ids: Iterable[uuid.UUID]) -> None:
        for i in list(ids):
            run_now(runner.execute(i, worker_id="test").enqueue)

    fake = _ByPrompt()
    for name in ("anthropic", "openai", "google_ai", "google_ai_free", "openai_codex"):
        monkeypatch.setitem(llm_providers.PROVIDERS, name, fake)
    monkeypatch.setattr(routes_competitors, "enqueue", run_now)
    monkeypatch.setattr(bl, "_has_firecrawl_key", lambda: True)
    monkeypatch.setattr(social, "firecrawl_client", lambda: _firecrawl(IG_META, IG_MD))
    monkeypatch.setattr(social, "_download", lambda url: None)  # no pictures in this test
    k = _new(client, "Landscape Bakery")
    url = f"/api/clients/{k['id']}/competitors"
    client.put(
        url,
        json={
            "competitors": [
                {
                    "name": "Kampong Crumb",
                    "links": [
                        {"url": "instagram.com/kampongcrumb"},
                        {"url": "https://www.tiktok.com/@kampongcrumb", "note": "Short reels"},
                        {"url": "https://kampongcrumb.example/menu"},
                    ],
                    "observations": [{"text": "Giveaway every Friday"}],
                }
            ]
        },
    )
    # The client's own Instagram, as the brand library last read it: the benchmark.
    from athena.artifacts import NewArtifact, write_artifact
    from athena.config import get_settings
    from athena.db.engine import get_sessionmaker

    own = {
        "platform": "instagram",
        "handle": "@landscapebakery",
        "url": "https://www.instagram.com/landscapebakery/",
        "read_ok": True,
        "followers": 2000,
        "recent_posts": [{"url": "https://www.instagram.com/p/own1/", "likes": 40, "comments": 10}],
        "checked_at": "2026-11-08",
    }
    with get_sessionmaker().begin() as s:
        write_artifact(
            s,
            NewArtifact(kind="SocialProfile", body=own),
            tenant_id=uuid.UUID(get_settings().tenant_id),
            producer="test",
            workspace_id=uuid.UUID(k["id"]),
        )
    assert client.post(f"{url}/collect").status_code == 202
    view = client.get(url).json()
    assert view["state"] == "ready", view
    [mine] = view["client_social"]
    assert mine["platform"] == "instagram" and mine["median_er"] == 0.025  # (40 + 10) / 2000, by code
    assert fake.asked == ["post", "post", "landscape"]  # one small call per post, then one over them all
    assert [p["post_id"] for p in view["analyses"]["posts"]] == ["c1p1", "c1p2"]
    land = view["landscape"]
    assert land["dropped"] == 1 and [w["text"] for w in land["white_space"]] == ["Nobody shows the bakers"]
    assert [s["step"] for s in view["steps"]] == [
        "social.collect",
        "competitor.sites",
        "competitor.ads",
        "social.post_analysis",
        "social.reel_breakdown",
        "social.landscape",
    ]
    # ADR-0072: every link is listed; the TikTok one is kept unread, and the team's note is weighed.
    read, kept, site = view["posts"]["competitors"]
    assert read["platform"] == "instagram" and read["read_ok"]
    assert kept["platform"] == "tiktok" and not kept["read_ok"] and "kept with your notes" in kept["note"]
    # The website link became the competitor's website, read with its products by competitor.sites (ADR-0071).
    assert site["platform"] == "website" and "website step" in site["note"]
    assert view["competitors"]["competitors"][0]["website"] == "https://kampongcrumb.example/menu"
    assert (
        "The client itself on instagram (@landscapebakery): followers 2000, median rate by followers 2.50%"
        in fake.landscape_input
    )
    saved = view["competitors"]["competitors"][0]["observations"][0]
    assert saved["text"] == "Giveaway every Friday" and saved["by"] and saved["at"]
    assert "n1 [team note on Kampong Crumb" in fake.landscape_input
    assert [s["text"] for s in land["stand_apart"]] == ["Show the 4am shift", "Answer their Friday giveaway"]


def test_a_client_keeps_links_on_any_platform(client: TestClient) -> None:  # noqa: F811
    """ADR-0072: links beyond Instagram and Facebook, with the platform inferred from the address."""
    from athena.schemas.brand import platform_of

    assert platform_of("https://www.xiaohongshu.com/user/profile/abc") == "xiaohongshu"
    assert platform_of("xhslink.com/a/xyz") == "xiaohongshu"
    assert platform_of("https://sg.linkedin.com/company/kampong") == "linkedin"
    assert platform_of("https://shopee.sg/kampongcrumb") == "shop"
    assert platform_of("kampongcrumb.sg") == "website"
    k = _new(client, "Links Bakery")
    r = client.patch(
        f"/api/clients/{k['id']}",
        json={
            "links": [
                {"url": "www.xiaohongshu.com/user/profile/abc", "note": "Chinese-speaking customers"},
                {"url": "https://sg.linkedin.com/company/kampong", "label": "Company page"},
                {"url": "https://example.com/menu", "platform": "shop"},  # the team's choice stays
            ]
        },
    )
    assert r.status_code == 200, r.text
    links = r.json()["links"]
    assert [x["platform"] for x in links] == ["xiaohongshu", "linkedin", "shop"]
    assert links[0]["url"] == "https://www.xiaohongshu.com/user/profile/abc"
    assert client.get(f"/api/clients/{k['id']}").json()["links"][1]["label"] == "Company page"
