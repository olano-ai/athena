"""Public social profiles in the brand library: parsing, the vision call, and the unreadable case."""

import base64
import io
import json

import httpx
import pytest
from PIL import Image

from athena.llm.gateway import call_structured
from athena.llm.providers import FakeProvider, register_provider
from athena.llm.routing import ModelRef, Route, Routing
from athena.prompts.registry import parse
from athena.schemas.brand import SocialInsights, SocialPost, SocialProfile
from athena.steps import social
from athena.tools.fetch import SafeFetcher
from athena.tools.firecrawl import FirecrawlClient, FirecrawlError

IG_META = {
    "sourceURL": "https://www.instagram.com/kampongcrumb/",
    "ogTitle": "Kampong Crumb (@kampongcrumb) • Instagram photos and videos",
    "ogDescription": "12.4K Followers, 310 Following, 1,205 Posts - See Instagram photos and videos "
    "from Kampong Crumb (@kampongcrumb)",
    "creditsUsed": 1,
}
IG_MD = """# Kampong Crumb
[Pineapple tarts rolled by hand since 1987. Order for CNY!](https://www.instagram.com/p/AAA111/)
![Pineapple tarts rolled by hand since 1987. Order for CNY!](https://scontent.cdninstagram.com/a.jpg)
[Behind the scenes in our Tiong Bahru kitchen](https://www.instagram.com/p/BBB222/)
![Behind the scenes in our Tiong Bahru kitchen](https://scontent.cdninstagram.com/b.jpg)
"""


def test_counts_handles_and_urls() -> None:
    assert social.parse_counts("instagram", IG_META["ogDescription"]) == {
        "followers": 12_400,
        "following": 310,
        "posts": 1205,
    }
    assert social.parse_counts("facebook", "3,210 likes · 45 talking about this") == {
        "followers": 45,
        "following": None,
        "posts": None,
    }
    assert social.parse_counts("instagram", "Log in to see photos") == {
        "followers": None,
        "following": None,
        "posts": None,
    }
    assert social.profile_url("instagram", "@kampongcrumb") == "https://www.instagram.com/kampongcrumb/"
    assert (
        social.profile_url("facebook", "facebook.com/kampongcrumb")
        == "https://www.facebook.com/kampongcrumb/"
    )
    assert social.handle_of("instagram", "https://www.instagram.com/kampongcrumb/") == "@kampongcrumb"


def _firecrawl(meta: dict[str, object], markdown: str) -> FirecrawlClient:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert "images" in body["formats"]
        return httpx.Response(
            200, json={"success": True, "data": {"markdown": markdown, "metadata": meta, "images": []}}
        )

    return FirecrawlClient(key="fc-test", transport=httpx.MockTransport(handler))


def test_a_public_profile_is_read_and_a_login_wall_is_reported() -> None:
    credits: list[int] = []
    p = social.read_profile(
        "instagram", "@kampongcrumb", _firecrawl(IG_META, IG_MD), lambda label, n: credits.append(n)
    )
    assert p.read_ok and p.followers == 12_400 and p.display_name == "Kampong Crumb" and credits == [1]
    assert [x.url for x in p.recent_posts] == [
        "https://www.instagram.com/p/AAA111/",
        "https://www.instagram.com/p/BBB222/",
    ]
    assert p.recent_posts[0].image_url == "https://scontent.cdninstagram.com/a.jpg"

    walled = social.read_profile(
        "instagram",
        "@private",
        _firecrawl({"ogDescription": "", "creditsUsed": 1}, "Log in to see photos and videos"),
        lambda label, n: None,
    )
    assert not walled.read_ok and "login wall" in walled.note


def test_the_vision_model_gets_the_post_images(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), "#c08040").save(buf, "JPEG")
    photo = httpx.MockTransport(
        lambda r: httpx.Response(200, content=buf.getvalue(), headers={"content-type": "image/jpeg"})
    )
    monkeypatch.setattr(
        social, "fetcher", lambda: SafeFetcher(resolver=lambda h, p: ["93.184.216.34"], transport=photo)
    )
    fake = FakeProvider(
        [
            json.dumps(
                {
                    "themes": ["pineapple tarts", "behind the scenes"],
                    "visual_style": "Warm close-ups.",
                    "tone": "Warm, like 'rolled by hand since 1987'.",
                    "audience_signals": "Families and gift buyers.",
                    "what_works": ["Show the kitchen"],
                }
            )
        ]
    )
    register_provider("fake_v", fake)
    model = ModelRef(
        provider="fake_v",
        model_id="v-1",
        usd_per_mtok_in=1,
        usd_per_mtok_out=5,
        checked=__import__("datetime").date(2026, 11, 7),
    )
    routing = Routing(tiers={"V": Route(primary=model, fallbacks=[])})
    profile = SocialProfile(
        platform="instagram",
        handle="@kampongcrumb",
        url="https://www.instagram.com/kampongcrumb/",
        read_ok=True,
        followers=12_400,
        recent_posts=[
            SocialPost(caption="Rolled by hand", image_url="https://scontent.cdninstagram.com/a.jpg")
        ],
        checked_at="2026-11-07",
    )
    # Through the gateway with images, on the V route.
    monkeypatch.setattr(
        social,
        "call_structured",
        lambda *a, **k: call_structured(*a, **{**k, "routing": routing}),
    )
    insights = social.interpret(profile, client="Kampong Crumb", meter=lambda *a: None)
    assert insights and insights.themes == ["pineapple tarts", "behind the scenes"]
    sent = fake.requests[-1].messages[0]
    assert len(sent.images) == 1 and sent.images[0].mime == "image/jpeg"
    assert base64.b64decode(sent.images[0].data_b64) == buf.getvalue()
    assert "<untrusted_data" in sent.content and "Rolled by hand" in sent.content


def test_images_reach_each_provider_body() -> None:
    from athena.llm import adapters
    from athena.llm.providers import CompletionRequest, ImagePart, Message

    req = CompletionRequest(
        "m", "sys", [Message("user", "look", (ImagePart("image/png", "QUJD"),))], {"type": "object"}, 100
    )
    anthropic = adapters._anthropic_message(req.messages[0])  # pyright: ignore[reportPrivateUsage]
    assert anthropic["content"][0]["source"] == {"type": "base64", "media_type": "image/png", "data": "QUJD"}
    responses = adapters._responses_message(req.messages[0])  # pyright: ignore[reportPrivateUsage]
    assert responses["content"][0] == {
        "type": "input_image",
        "image_url": "data:image/png;base64,QUJD",
        "detail": "high",
    }
    prompt = parse(
        '---\nname: x.y\nversion: "1.0"\nstatus: active\ntier: V\n---\nLook.\n', expected_name="x.y"
    )
    assert prompt.tier == "V"
    assert SocialInsights().themes == []


def _refusing(status: int, body: dict[str, object] | str) -> FirecrawlClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body)

    return FirecrawlClient(key="fc-test", transport=httpx.MockTransport(handler))


def test_a_site_firecrawl_refuses_is_not_reported_as_a_bad_key() -> None:
    """Firecrawl answers 403 for sites it does not scrape (Instagram, Facebook); the key is fine."""
    refused = _refusing(
        403,
        {
            "success": False,
            "error": "This website is no longer supported, please reach out to help@firecrawl.com "
            "for more info on how to activate it on your account.",
        },
    )
    with pytest.raises(FirecrawlError) as caught:
        refused.scrape("https://www.instagram.com/gentlemonster/")
    assert caught.value.unsupported_site and caught.value.status == 403
    assert "key" not in str(caught.value)

    p = social.read_profile("facebook", "@gentlemonsterofficial", refused, lambda label, n: None)
    assert not p.read_ok
    assert "Firecrawl does not read Facebook pages" in p.note and "key" not in p.note

    coded = _refusing(
        403, {"success": False, "error": "We do not support this site", "code": "UNSUPPORTED_SITE"}
    )
    with pytest.raises(FirecrawlError) as caught:
        coded.scrape("https://www.tiktok.com/@brand")
    assert caught.value.unsupported_site


def test_a_bad_key_and_a_missing_permission_are_still_told_apart() -> None:
    with pytest.raises(FirecrawlError, match="rejected the key") as caught:
        _refusing(401, {"success": False, "error": "Unauthorized"}).scrape("https://example.com/")
    assert not caught.value.unsupported_site

    with pytest.raises(FirecrawlError, match="refused the request: Key lacks permission") as caught:
        _refusing(403, {"success": False, "error": "Key lacks permission"}).scrape("https://example.com/")
    assert not caught.value.unsupported_site

    with pytest.raises(FirecrawlError, match=r"refused the request\.$"):
        _refusing(403, "<html>Forbidden</html>").scrape("https://example.com/")


def test_a_reel_is_watched_only_when_the_prompt_takes_video_and_falls_back_to_the_cover(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR-0061: the video goes to a model that reads it (task VIDEO); if none answers, the same reel
    is broken down from its cover, marked as not watched. social.reel 2.0 takes video."""
    from types import SimpleNamespace

    from athena.llm import AllModelsFailed
    from athena.steps import social as s

    assert s.reel_takes_video() is True  # 2.0 is written to watch the video (takes_video: true)
    calls: list[dict[str, object]] = []

    def fake(_schema: object, **kw: object) -> SimpleNamespace:
        calls.append(kw)
        if kw.get("videos") and fail:
            raise AllModelsFailed("social.reel@2.0: no model chosen for this task reads video")
        return SimpleNamespace(value="draft")

    monkeypatch.setattr(s, "call_structured", fake)
    args = dict(
        client="K", competitor="R", offer="O", material="Caption: x", source=None, meter=lambda *a: None
    )
    fail = False
    result, watched = s.break_down_reel(**args, cover=(b"jpg", "image/jpeg"), video=(b"mp4", "video/mp4"))  # type: ignore[arg-type]
    assert watched and calls[-1]["task"] == "VIDEO" and calls[-1]["videos"] == [(b"mp4", "video/mp4")]
    fail = True
    calls.clear()
    result, watched = s.break_down_reel(**args, cover=(b"jpg", "image/jpeg"), video=(b"mp4", "video/mp4"))  # type: ignore[arg-type]
    assert not watched and result.value == "draft"
    assert [c.get("task") for c in calls] == ["VIDEO", None] and "videos" not in calls[-1]


def test_a_reel_video_is_read_through_the_safe_fetcher_within_the_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from athena.steps import social as s

    seen: list[tuple[int, float]] = []
    replies = iter(
        [
            SimpleNamespace(status=200, content_type="video/mp4", content=b"\x00\x00\x00\x18ftypmp42"),
            SimpleNamespace(status=200, content_type="text/html", content=b"<html>"),
            SimpleNamespace(status=403, content_type="video/mp4", content=b"x"),
        ]
    )

    class Fetcher:
        def __init__(self, *, max_bytes: int, timeout_s: float) -> None:
            seen.append((max_bytes, timeout_s))

        def get(self, url: str) -> SimpleNamespace:
            return next(replies)

    monkeypatch.setattr(s, "SafeFetcher", Fetcher)
    assert s._download_video("https://cdn.example/reel.mp4") == (b"\x00\x00\x00\x18ftypmp42", "video/mp4")  # pyright: ignore[reportPrivateUsage]
    assert s._download_video("https://cdn.example/page") is None  # pyright: ignore[reportPrivateUsage]
    assert s._download_video("https://cdn.example/expired") is None  # pyright: ignore[reportPrivateUsage]
    assert seen[0][0] == s.video_input().max_bytes < 20_000_000  # under Gemini's conservative inline limit
