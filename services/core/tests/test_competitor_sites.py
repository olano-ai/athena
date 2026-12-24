"""Competitors' websites and products (ADR-0071): crawl, products by code, verbatim quotes."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from athena.api import routes_competitors
from athena.orchestration import runner
from athena.schemas.brand import CompetitorHandle, CompetitorSiteDraft
from athena.steps import brand_library as bl
from athena.steps import competitor_ads, competitor_sites, social  # noqa: F401
from athena.tools.firecrawl import FirecrawlClient
from tests.test_clients import _new, client  # noqa: F401  (fixture)

HOME_MD = (
    "# Rival Bakery\n\nHand-rolled pineapple tarts since 1987, baked fresh in Tiong Bahru.\n\n"
    "Free delivery on orders over $60 this Chinese New Year."
)


def _firecrawl() -> FirecrawlClient:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        url = str(body.get("url", ""))
        if "instagram.com" in url:
            return httpx.Response(
                403, json={"success": False, "error": "This website is no longer supported"}
            )
        if request.url.path.endswith("/map"):
            return httpx.Response(
                200, json={"success": True, "links": [{"url": "https://rival.example/shop/tarts"}]}
            )
        assert "branding" not in body["formats"]  # rivals' branding is not needed or paid for
        if url.endswith("/shop/tarts"):
            product = {
                "title": "Pineapple tarts (box of 20)",
                "url": url,
                "variants": [
                    {"price": {"formatted": "$28"}, "images": [{"url": "https://rival.example/t.jpg"}]}
                ],
            }
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "data": {
                        "markdown": "Box of 20 tarts.",
                        "metadata": {"title": "Tarts", "creditsUsed": 1},
                        "product": product,
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {"markdown": HOME_MD, "metadata": {"title": "Rival Bakery", "creditsUsed": 1}},
            },
        )

    return FirecrawlClient(key="fc-test", transport=httpx.MockTransport(handler))


def test_one_read_per_website_and_only_verbatim_quotes() -> None:
    wanted = competitor_sites.wanted_sites(
        [
            CompetitorHandle(name="Rival", platform="instagram", handle="@rival", website="rival.example"),
            CompetitorHandle(
                name="Rival", platform="facebook", handle="rival", website="https://rival.example/"
            ),
            CompetitorHandle(name="Other", platform="instagram", handle="@other"),
        ]
    )
    assert wanted == [("Rival", "https://rival.example/")]
    kept = competitor_sites.verbatim(
        ["Hand-rolled pineapple tarts since 1987", "The best tarts in Singapore", "ok"],
        "**Hand-rolled** pineapple  tarts since 1987, baked",
    )
    assert kept == ["Hand-rolled pineapple tarts since 1987"]


def test_shops_and_further_websites_are_read_up_to_three_per_competitor() -> None:
    """ADR-0072: the website, then shop and website links; a marketplace shop is read as one page."""
    from athena.schemas.brand import SourceLink

    def link(url: str, platform: str) -> SourceLink:
        return SourceLink(url=url, platform=platform)  # type: ignore[arg-type]

    wanted = competitor_sites.wanted_sites(
        [
            CompetitorHandle(
                name="Rival",
                website="rival.example",
                links=[
                    link("https://www.instagram.com/rival/", "instagram"),  # read through Meta, not here
                    link("https://rival.example/about", "website"),  # the same site: read once
                    link("https://shopee.sg/rivalbakery", "shop"),
                    link("https://rival-gifts.example/", "website"),
                    link("https://www.lazada.sg/shop/rival", "shop"),  # a fourth site: over the cap
                ],
            ),
            CompetitorHandle(name="Other", links=[link("https://shopee.sg/rivalbakery", "shop")]),
        ]
    )
    assert wanted == [
        ("Rival", "https://rival.example/"),
        ("Rival", "https://shopee.sg/rivalbakery"),
        ("Rival", "https://rival-gifts.example/"),
    ]
    assert competitor_sites.site_address("rival-gifts.example") == "https://rival-gifts.example/"
    assert competitor_sites.one_page("https://shopee.sg/rivalbakery")
    assert not competitor_sites.one_page("https://rival.example/")


def test_a_shop_page_is_scraped_alone_never_the_whole_marketplace() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "markdown": "# Rival on Shopee\nPineapple tarts $28",
                    "metadata": {"title": "Rival Bakery | Shopee", "creditsUsed": 1},
                },
            },
        )

    firecrawl = FirecrawlClient(key="fc-test", transport=httpx.MockTransport(handler))
    spent: list[tuple[str, int]] = []
    site = competitor_sites.read_site(
        "Rival",
        "https://shopee.sg/rivalbakery",
        firecrawl,
        lambda label, n: spent.append((label, n)),
        lambda name, home, material: CompetitorSiteDraft(),
    )
    assert site.read_ok and site.pages_read == 1 and site.website == "https://shopee.sg/rivalbakery"
    assert all(not p.endswith("/map") for p in calls) and len(calls) == 1  # no map of shopee.sg
    assert spent == [("scrape:https://shopee.sg/rivalbakery", 1)]


def test_competitor_websites_are_read_with_their_products(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def run_now(ids: Iterable[uuid.UUID]) -> None:
        for i in list(ids):
            run_now(runner.execute(i, worker_id="test").enqueue)

    seen: list[str] = []

    def fake_call(schema: Any, **kw: Any) -> SimpleNamespace:
        assert schema is CompetitorSiteDraft and kw["step"] == "competitor.site"
        seen.append(kw["user"])
        draft = CompetitorSiteDraft(
            positioning="Traditional hand-made tarts for gift buyers.",
            price_position="mid",
            offers=["Free delivery over $60 for Chinese New Year"],
            quotes=[
                "Hand-rolled pineapple tarts since 1987",
                "Award-winning since 1990",
            ],  # the second is invented
        )
        return SimpleNamespace(value=draft)

    monkeypatch.setattr(routes_competitors, "enqueue", run_now)
    monkeypatch.setattr(bl, "_has_firecrawl_key", lambda: True)
    monkeypatch.setattr(social, "firecrawl_client", _firecrawl)
    monkeypatch.setattr(competitor_sites, "firecrawl_client", _firecrawl)
    monkeypatch.setattr(competitor_sites, "call_structured", fake_call)

    def fake_landscape(schema: Any, **kw: Any) -> SimpleNamespace:
        from athena.schemas.brand import LandscapeDraft, LandscapeFinding

        assert kw["step"] == "social.landscape" and "w1 [Rival Bakery's website" in kw["user"]
        return SimpleNamespace(
            value=LandscapeDraft(
                white_space=[
                    LandscapeFinding(text="Nobody offers gift boxes under $30.", post_ids=["w1"]),
                    LandscapeFinding(text="Invented point.", post_ids=["w9"]),
                ]
            )
        )

    monkeypatch.setattr(social, "call_structured", fake_landscape)
    k = _new(client, "Site Rival Bakery")
    url = f"/api/clients/{k['id']}/competitors"
    saved = client.put(
        url,
        json={
            "competitors": [
                {
                    "name": "Rival Bakery",
                    "platform": "instagram",
                    "handle": "@rival",
                    "website": "rival.example",
                }
            ]
        },
    )
    assert saved.json()["competitors"]["competitors"][0]["website"] == "https://rival.example"
    assert client.post(f"{url}/collect").status_code == 202
    view = client.get(url).json()
    assert view["state"] == "ready", view
    [site] = view["sites"]["sites"]
    assert site["read_ok"] and site["pages_read"] == 2 and site["website"] == "https://rival.example/"
    assert site["products"] == [
        {
            "name": "Pineapple tarts (box of 20)",
            "url": "https://rival.example/shop/tarts",
            "price": "$28",
            "image": "https://rival.example/t.jpg",
            "description": None,
        }
    ]
    assert site["analysis"]["quotes"] == [
        "Hand-rolled pineapple tarts since 1987"
    ]  # the invented one is dropped
    assert (
        "<untrusted_data" in seen[0] and "Pineapple tarts (box of 20) ($28)" in seen[0]
    )  # page text is quoted data
    land = view["landscape"]  # it cites the website, and drops what cites nothing real
    assert [f["post_ids"] for f in land["white_space"]] == [["w1"]] and land["dropped"] == 1


def test_suggested_competitors_cite_a_search_result_and_skip_the_client(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from athena import competitor_suggest
    from athena.schemas.brand import CompetitorSuggestion, CompetitorSuggestionsDraft
    from athena.steps import research

    class Search:
        paid: tuple[str, ...] = ()

        def _key(self) -> str:
            return ""

        def search(self, objective: str, queries: list[str], max_results: int = 5) -> list[dict[str, Any]]:
            return [
                {
                    "url": "https://rival.example/",
                    "title": "Rival Bakery: pineapple tarts",
                    "excerpts": ["Tarts in Tiong Bahru"],
                }
            ]

    def fake_call(schema: Any, **kw: Any) -> SimpleNamespace:
        assert schema is CompetitorSuggestionsDraft and "<untrusted_data" in kw["user"]
        return SimpleNamespace(
            value=CompetitorSuggestionsDraft(
                competitors=[
                    CompetitorSuggestion(
                        name="Rival Bakery",
                        website="https://rival.example",
                        instagram="@rivalbakery",
                        why="Same tarts.",
                        sources=["S1"],
                    ),
                    CompetitorSuggestion(name="Made Up Bakery", why="No source.", sources=["S9"]),
                    CompetitorSuggestion(name="Suggest Bakery", why="The client itself.", sources=["S1"]),
                ]
            )
        )

    monkeypatch.setattr(research, "search_client", Search)
    monkeypatch.setattr(competitor_suggest, "call_structured", fake_call)
    k = _new(client, "Suggest Bakery")
    r = client.post(f"/api/clients/{k['id']}/competitors/suggest")
    assert r.status_code == 200, r.text
    out = r.json()
    assert [s["name"] for s in out["suggestions"]] == ["Rival Bakery"] and out["dropped"] == 2
    [rival] = out["suggestions"]
    assert rival["instagram"] == "@rivalbakery" and rival["sources"] == ["https://rival.example/"]
    assert out["searched"][0] == "Suggest Bakery competitors Singapore"
