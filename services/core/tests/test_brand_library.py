"""The brand library build (ADR-0009, ADR-0030): crawl, measure, interpret, review, confirm."""

import json
import uuid
from collections.abc import Iterable, Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from athena.api import routes_brand
from athena.ingest.site import css_colours, css_fonts, parse_page, select_pages
from athena.llm.providers import PROVIDERS, FakeProvider, register_provider
from athena.orchestration import runner
from athena.schemas.brand import BrandInterpretation, CrawledPage, CrawlSnapshot
from athena.steps import brand_library as bl
from athena.steps import social
from athena.tools.fetch import SafeFetcher
from athena.tools.firecrawl import FirecrawlClient
from tests.test_clients import _new, client  # noqa: F401  (fixture)

SITE = "https://kampongcrumb.example/"


def test_pages_are_chosen_deterministically() -> None:
    urls = [
        SITE + "cart",
        SITE + "about-us",
        SITE + "products/pineapple-tarts",
        SITE + "products/hamper",
        SITE + "privacy-policy",
        SITE + "contact",
        SITE + "blog/cny-2026",
        SITE + "blog/kueh",
        "https://elsewhere.example/about",
        SITE + "menu.pdf",
    ]
    chosen = select_pages(SITE, urls)
    assert chosen[0] == SITE
    assert SITE + "about-us" in chosen and SITE + "contact" in chosen
    assert SITE + "products/hamper" in chosen and SITE + "products/pineapple-tarts" in chosen
    assert not any(x in " ".join(chosen) for x in ("cart", "privacy", "elsewhere", ".pdf"))
    assert sum("/blog/" in u for u in chosen) == 1
    assert select_pages(SITE, urls) == chosen


HOME = """<!doctype html><html><head><title>Kampong Crumb | Handmade kueh</title>
<meta name="description" content="Handmade pineapple tarts from Tiong Bahru.">
<meta name="theme-color" content="#B5452B">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Fraunces:wght@700&family=Work+Sans&display=swap">
<link rel="stylesheet" href="/site.css">
<script type="application/ld+json">{"@type": "Organization", "logo": "https://kampongcrumb.example/logo.png",
 "telephone": "+65 6123 4567", "sameAs": ["https://instagram.com/kampongcrumb"]}</script>
<style>.btn{background:#b5452b;color:#fff} h1{font-family:'Fraunces',serif}</style></head>
<body><header><img src="/logo.png" alt="Kampong Crumb"></header>
<h1>Handmade in our Tiong Bahru kitchen since 1987</h1>
<p>Every tart is rolled by hand, with pineapple jam we cook for eight hours.</p>
<a href="/about">About</a><a href="/products/hamper">Hamper</a><a href="https://instagram.com/kampongcrumb">IG</a>
<script>alert("ignore me")</script></body></html>"""
CSS = (
    "body{font-family:'Work Sans',sans-serif;color:#2b2b2b} .accent{color:rgb(240, 196, 25)} a{color:#B5452B}"
)


def test_a_page_is_read_without_running_it() -> None:
    info = parse_page(SITE, HOME)
    assert info.title.startswith("Kampong Crumb") and info.theme_color == "#b5452b"
    assert info.google_fonts == ["Fraunces", "Work Sans"]
    assert SITE + "logo.png" in info.logo_imgs and info.jsonld[0]["telephone"] == "+65 6123 4567"
    assert "Handmade in our Tiong Bahru kitchen since 1987" in info.text_blocks
    assert not any("alert" in b for b in info.text_blocks)
    assert css_colours(CSS + info.css).most_common(1)[0][0] == "#b5452b"
    assert "#f0c419" in css_colours(CSS) and css_fonts(CSS)["Work Sans"] == 1


def _snapshot() -> CrawlSnapshot:
    branding = {
        "colors": {
            "primary": "#B5452B",
            "secondary": "#F0C419",
            "background": "#FFFFFF",
            "textPrimary": "#2B2B2B",
        },
        "components": {"buttonPrimary": {"background": "#b6462c"}},  # near-identical to primary: merged
        "typography": {"fontFamilies": {"heading": "Fraunces", "primary": "Work Sans"}},
        "fonts": [{"family": "Fraunces"}, {"family": "Work Sans"}],
        "logo": SITE + "logo.svg",
        "images": {"favicon": SITE + "favicon.ico"},
    }
    return CrawlSnapshot(
        site=SITE,
        crawler="firecrawl",
        pages=[
            CrawledPage(
                url=SITE,
                title="Kampong Crumb",
                markdown="# Handmade in our Tiong Bahru kitchen since 1987\n\n"
                "Every tart is rolled by hand, with pineapple jam we cook for eight hours.\n\n"
                "Call us on +65 6123 4567.",
                branding=branding,
                links=["https://instagram.com/kampongcrumb"],
            ),
            CrawledPage(
                url=SITE + "products/hamper",
                markdown="## CNY Hamper\n\nThirty pineapple tarts and a tin of love letters, $58.",
                product={
                    "title": "CNY Hamper",
                    "description": "Thirty pineapple tarts and love letters",
                    "variants": [
                        {"price": {"formatted": "S$58.00"}, "images": [{"url": SITE + "hamper.jpg"}]}
                    ],
                },
            ),
        ],
    )


def test_measurements_rank_candidates_and_number_snippets() -> None:
    m = bl.measure(_snapshot(), [("Brand guide.pdf", "PDF p.2", "Our voice is warm and a little cheeky.")])
    assert m.colours[0].hex == "#b5452b" and len([c for c in m.colours if c.hex.startswith("#b5")]) == 1
    assert [f.family for f in m.fonts][:2] == ["Fraunces", "Work Sans"]
    assert m.logos[0].url == SITE + "logo.svg"
    assert m.products[0].name == "CNY Hamper" and m.products[0].price == "S$58.00"
    assert any(s.source == "Brand guide.pdf, PDF p.2" for s in m.snippets)
    assert m.facts["social"] == ["https://instagram.com/kampongcrumb"] and m.facts["phone"]


INTERPRETATION = {
    "colours": [
        {"candidate_id": "c1", "role": "primary"},
        {"candidate_id": "c99", "role": "accent"},  # invented: dropped
        {"candidate_id": "c2", "role": "secondary"},
    ],
    "fonts": [{"candidate_id": "f1", "role": "heading"}, {"candidate_id": "f2", "role": "body"}],
    "logo_candidate_id": "l1",
    "tone_descriptors": ["warm", "proud of craft"],
    "tone_examples": [
        {"snippet_id": "s1", "quote": "Handmade in our Tiong Bahru kitchen"},
        {"snippet_id": "s2", "quote": "the best tarts in Asia"},  # not in the snippet: dropped
    ],
    "visual_style": "Close-up food photography in warm light.",
    "dos": ["Show the pastry close up"],
    "donts": ["Don't use slang"],
    "company_name": "Kampong Crumb",
    "company_description": "A family bakery in Tiong Bahru making pineapple tarts by hand.",
    "usps": [
        {"text": "Handmade since 1987", "snippet_ids": ["s1"]},
        {"text": "Award winning", "snippet_ids": ["s77"]},
    ],
    "facts": [{"label": "Phone", "value": "+65 6123 4567", "snippet_ids": ["s3"]}],
    "audiences": [{"name": "Gift buyers", "description": "Families and offices buying CNY gifts."}],
    "offerings": [
        {
            "kind": "product",
            "name": "CNY Hamper",
            "description": "Thirty tarts and love letters.",
            "price": "S$58.00",
            "product_id": "p1",
        },
        {
            "kind": "service",
            "name": "Baking classes",
            "description": "Learn to roll tarts.",
            "snippet_ids": ["s99"],
        },
    ],
    "questions": ["Do you have a logo file with a transparent background?"],
}


INSIGHTS = {
    "themes": ["pineapple tarts", "kitchen"],
    "visual_style": "Warm close-ups.",
    "tone": "Warm: 'rolled by hand'.",
    "audience_signals": "Families and gift buyers.",
    "what_works": ["Show the kitchen"],
}


def test_the_model_can_only_choose_what_was_measured() -> None:
    m = bl.measure(_snapshot())
    kit, profile, offerings = bl.assemble(BrandInterpretation.model_validate(INTERPRETATION), m)
    assert [(c.hex, c.role) for c in kit.colours] == [("#b5452b", "primary"), ("#f0c419", "secondary")]
    assert [(f.family, f.role) for f in kit.fonts] == [("Fraunces", "heading"), ("Work Sans", "body")]
    assert kit.logo and kit.logo.source_url == SITE + "logo.svg"
    assert [e.quote for e in kit.tone_examples] == ["Handmade in our Tiong Bahru kitchen"]
    assert kit.tone_low_confidence  # a thin site: fewer than 300 words
    assert [u.verified for u in profile.usps] == [True, False]
    assert offerings[0].verified and offerings[0].image_url == SITE + "hamper.jpg"
    assert not offerings[1].verified  # cites nothing that exists
    assert profile.questions and profile.social == ["https://instagram.com/kampongcrumb"]


# --- the whole build through the API and the run engine -------------------------------------


def _firecrawl_transport() -> httpx.MockTransport:
    snap = _snapshot()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer fc-test"
        body = json.loads(request.content)
        if request.url.path == "/v2/map":
            return httpx.Response(
                200,
                json={"success": True, "links": [{"url": SITE + "products/hamper"}, {"url": SITE + "cart"}]},
            )
        if "instagram.com" in body["url"]:
            meta = {
                "sourceURL": body["url"],
                "ogTitle": "Kampong Crumb (@kampongcrumb) • Instagram photos and videos",
                "ogDescription": "12.4K Followers, 310 Following, 1,205 Posts - "
                "See Instagram photos and videos "
                "from Kampong Crumb (@kampongcrumb)",
                "creditsUsed": 1,
            }
            md = "[Rolled by hand since 1987](https://www.instagram.com/p/AAA111/)"
            return httpx.Response(
                200, json={"success": True, "data": {"markdown": md, "metadata": meta, "images": []}}
            )
        page = next(p for p in snap.pages if p.url == body["url"])
        data = {
            "markdown": page.markdown,
            "links": page.links,
            "branding": page.branding,
            "product": page.product,
            "metadata": {"sourceURL": page.url, "title": page.title, "creditsUsed": 1},
        }
        return httpx.Response(200, json={"success": True, "data": data})

    return httpx.MockTransport(handler)


@pytest.fixture
def engine_inline(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeProvider]:
    """Run queued steps straight away, with Firecrawl and the model faked."""

    def run_now(ids: Iterable[uuid.UUID]) -> None:
        for i in list(ids):
            outcome = runner.execute(i, worker_id="test")
            run_now(outcome.enqueue)

    monkeypatch.setattr(routes_brand, "enqueue", run_now)
    monkeypatch.setattr(bl, "_has_firecrawl_key", lambda: True)
    monkeypatch.setattr(
        bl, "firecrawl_client", lambda: FirecrawlClient(key="fc-test", transport=_firecrawl_transport())
    )
    logo = httpx.MockTransport(
        lambda r: httpx.Response(200, content=b"<svg/>", headers={"content-type": "image/svg+xml"})
    )
    monkeypatch.setattr(
        bl, "fetcher", lambda: SafeFetcher(resolver=lambda h, p: ["93.184.216.34"], transport=logo)
    )
    monkeypatch.setattr(social, "fetcher", lambda: bl.fetcher())
    monkeypatch.setattr(social, "firecrawl_client", lambda: bl.firecrawl_client())
    saved = dict(PROVIDERS)
    fake = FakeProvider([])
    for name in ("anthropic", "openai", "openai_codex", "google_ai"):
        register_provider(name, fake)
    yield fake
    PROVIDERS.clear()
    PROVIDERS.update(saved)


def test_build_review_and_confirm(client: TestClient, engine_inline: FakeProvider) -> None:  # noqa: F811
    k = _new(client)
    url = f"/api/clients/{k['id']}/brand-library"
    assert client.get(url).json()["build"] is None
    engine_inline.replies = [json.dumps(INSIGHTS), json.dumps(INTERPRETATION)]
    r = client.post(url + "/build")
    assert r.status_code == 202, r.text
    v = client.get(url).json()
    assert v["build"]["state"] == "awaiting_review", v["build"]
    assert v["build"]["crawler"] == "firecrawl" and v["build"]["pages"] == [SITE, SITE + "products/hamper"]
    assert v["build"]["cost_usd"] > 0  # Firecrawl credits and the model call, metered
    # Every step of the build is shown, with what it did, for the brand page and the assistant's card.
    steps = {x["step"]: x for x in v["build"]["steps"]}
    assert list(steps) == ["ingest.crawl", "brand.measure", "social.analyse", "brand.interpret"]
    assert all(x["status"] == "succeeded" and x["started_at"] and x["finished_at"] for x in steps.values())
    assert steps["ingest.crawl"]["note"] == "Read 2 pages" and steps["ingest.crawl"]["items"] == [
        "/",
        "/products/hamper",
    ]
    assert "colours" in steps["brand.measure"]["note"] and "#b5452b" in steps["brand.measure"]["items"]
    assert steps["social.analyse"]["done"] >= 1
    assert steps["brand.interpret"]["note"] == "Brand kit, company profile and 2 products written"
    assert steps["brand.interpret"]["ai_calls"] == 1 and steps["brand.interpret"]["cost_usd"] > 0
    draft = v["draft"]
    assert draft["brand_kit"]["colours"][0] == {"hex": "#b5452b", "role": "primary", "origin": "measured"}
    assert draft["brand_kit"]["logo"]["blob_sha256"] and v["logo_url"]
    assert [o["name"] for o in draft["offerings"]] == ["CNY Hamper", "Baking classes"]
    assert v["candidates"]["questions"] and len(v["candidates"]["colours"]) >= 3
    sent = engine_inline.requests[-1].messages[0].content
    assert "<untrusted_data" in sent and "c1: #b5452b" in sent
    assert (
        "public social profiles" in sent and "12400 followers" in sent
    )  # social findings join the brand call
    ig = v["social"][0]
    assert ig["platform"] == "instagram" and ig["followers"] == 12400
    assert ig["insights"]["themes"][0] == "pineapple tarts"

    draft["brand_kit"]["colours"][1]["role"] = "accent"
    draft["brand_kit"]["colours"][1]["origin"] = "user_edited"
    draft["offerings"] = draft["offerings"][:1]
    c = client.put(url, json={"library": draft})
    assert c.status_code == 200, c.text
    out = c.json()
    assert out["version"] == 1 and out["build"]["state"] == "confirmed" and out["draft"] is None
    assert out["social"][0]["followers"] == 12400  # kept with the confirmed library
    assert out["confirmed"]["brand_kit"]["colours"][1]["role"] == "accent"
    assert len(out["confirmed"]["offerings"]) == 1

    again = client.put(url, json={"library": out["confirmed"]}).json()
    assert again["version"] == 2  # editing later makes a new version too


def test_build_needs_a_website_and_runs_one_at_a_time(
    client: TestClient,  # noqa: F811
    engine_inline: FakeProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    k = client.post("/api/clients", json={"name": "No Site Cafe"}).json()
    assert client.post(f"/api/clients/{k['id']}/brand-library/build").status_code == 422
    site = _new(client, "Busy Bakery")
    monkeypatch.setattr(routes_brand, "enqueue", lambda ids: None)  # leave it crawling
    assert client.post(f"/api/clients/{site['id']}/brand-library/build").status_code == 202
    assert client.post(f"/api/clients/{site['id']}/brand-library/build").status_code == 409


def test_without_firecrawl_the_basic_crawler_reads_the_site(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = {
        "/": HOME,
        "/site.css": CSS,
        "/about": "<html><h1>About us</h1><p>Three generations of bakers.</p></html>",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        body = pages.get(request.url.path)
        if body is None:
            return httpx.Response(404)
        kind = "text/css" if request.url.path.endswith(".css") else "text/html; charset=utf-8"
        return httpx.Response(200, content=body.encode(), headers={"content-type": kind})

    f = SafeFetcher(resolver=lambda h, p: ["93.184.216.34"], transport=httpx.MockTransport(handler))
    snap = bl.crawl_basic("kampongcrumb.example", f)
    assert snap.crawler == "basic" and [p.url for p in snap.pages][:2] == [SITE, SITE + "about"]
    m = bl.measure(snap)
    assert m.colours[0].hex == "#b5452b"
    assert {"Fraunces", "Work Sans"} <= {x.family for x in m.fonts}
    assert m.logos[0].url == SITE + "logo.png"
    assert any("Three generations" in s.text for s in m.snippets)
    assert snap.skipped  # /products/hamper answered 404


def test_a_refresh_shows_what_changed(client: TestClient, engine_inline: FakeProvider) -> None:  # noqa: F811
    k = _new(client)
    url = f"/api/clients/{k['id']}/brand-library"
    engine_inline.replies = [json.dumps(INSIGHTS), json.dumps(INTERPRETATION)]
    client.post(url + "/build")
    first = client.get(url).json()["draft"]
    client.put(url, json={"library": first})

    changed = json.loads(json.dumps(INTERPRETATION))
    changed["colours"] = [{"candidate_id": "c1", "role": "primary"}, {"candidate_id": "c2", "role": "accent"}]
    changed["offerings"][0]["price"] = "S$62.00"
    changed["offerings"] = changed["offerings"][:1]
    engine_inline.replies = [json.dumps(INSIGHTS), json.dumps(changed)]
    assert client.post(url + "/build").status_code == 202
    v = client.get(url).json()
    assert v["build"]["state"] == "awaiting_review" and v["version"] == 1
    diff = v["diff"]
    assert diff["colours"] == [
        {"hex": "#f0c419", "change": "changed", "role": "accent", "before": "secondary"}
    ]
    assert {"name": "CNY Hamper", "change": "changed", "price": "S$62.00", "before": "S$58.00"} in diff[
        "offerings"
    ]
    assert any(o["change"] == "removed" and o["name"] == "Baking classes" for o in diff["offerings"])
    assert diff["logo_changed"] is False


def test_logo_colours_are_read_from_pictures_and_svgs_and_lead_the_evidence() -> None:
    """The logo is the strongest evidence of a brand's own colours (brand.interpret 1.2)."""
    import io

    import httpx
    from PIL import Image

    from athena.schemas.brand import CrawledPage, CrawlSnapshot
    from athena.steps import brand_library as bl
    from athena.tools.fetch import SafeFetcher

    # A red mark with dark-grey lettering on a white square: the square is background, not brand.
    img = Image.new("RGB", (100, 60), "#ffffff")
    img.paste(Image.new("RGB", (40, 30), "#b32430"), (5, 15))
    img.paste(Image.new("RGB", (30, 10), "#363636"), (60, 25))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    png = bl.logo_colours(buf.getvalue(), "image/png")
    assert [c.hex for c in png] == ["#b32430", "#363636"] and png[0].share > 0.75
    svg = b'<svg><path fill="#4FB8A8" d=""/><path style="fill:#4fb8a8"/><text fill="#000"/></svg>'
    assert [(c.hex, c.share) for c in bl.logo_colours(svg, "image/svg+xml")] == [
        ("#4fb8a8", 0.667),
        ("#000000", 0.333),
    ]
    assert bl.logo_colours(b"not a picture", "image/png") == []

    snap = CrawlSnapshot(
        site="https://bakery.example/",
        crawler="firecrawl",
        pages=[
            CrawledPage(
                url="https://bakery.example/",
                title="Bakery",
                branding={
                    "logo": "https://cdn.example/logo.png",
                    "colors": {"primary": "#12813F"},
                    "components": {"buttonPrimary": {"background": "transparent", "borderColor": "#000000"}},
                },
            )
        ],
    )

    def logo_host(request: httpx.Request) -> httpx.Response:
        assert request.headers["host"] == "cdn.example"
        return httpx.Response(200, content=buf.getvalue(), headers={"content-type": "image/png"})

    fetcher = SafeFetcher(transport=httpx.MockTransport(logo_host), resolver=lambda _h, _p: ["93.184.216.34"])
    read = bl.add_logo_colours(snap, fetcher)
    assert read.logo_url == "https://cdn.example/logo.png" and read.logo_colours[0].hex == "#b32430"
    ranked = bl._colour_candidates(read)  # pyright: ignore[reportPrivateUsage]
    assert ranked[0].hex == "#b32430" and ranked[0].evidence[0].startswith("in the logo (")
    outline = next(c for c in ranked if c.hex == "#000000")
    assert outline.evidence == ["primary button outline on the home page"]
    # A logo that cannot be fetched leaves the snapshot as it was.
    down = SafeFetcher(
        transport=httpx.MockTransport(lambda r: httpx.Response(404)),
        resolver=lambda _h, _p: ["93.184.216.34"],
    )
    assert bl.add_logo_colours(snap, down) == snap
