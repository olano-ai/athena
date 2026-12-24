"""Photo import into the media library (ADR-0069): suggestions, rights, download, checks."""

from __future__ import annotations

import io
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from athena.api import routes_media
from athena.artifacts import NewArtifact, write_artifact
from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.media_import import website_photos
from athena.schemas.brand import CrawledPage, CrawlSnapshot, SocialPost, SocialProfile
from athena.tools.fetch import SafeFetcher
from tests.test_clients import _new, client  # noqa: F401  (fixture)

SITE = "https://kampongcrumb.sg"
BIG = f"{SITE}/media/shop-front.jpg"
SMALL = f"{SITE}/media/thumb.jpg"
IG_PHOTO = "https://scontent.cdninstagram.com/full1.jpg"

SNAPSHOT = CrawlSnapshot(
    site=SITE,
    crawler="firecrawl",
    pages=[
        CrawledPage(
            url=f"{SITE}/",
            title="Kampong Crumb",
            og_image=BIG,
            markdown=(
                "![Kampong Crumb logo](/img/logo.png)\n"
                "![Our kitchen](/media/thumb.jpg)\n"
                "![](https://kampongcrumb.sg/icons/cart.svg)\n"
                "![Pineapple tarts](data:image/png;base64,AAAA)"
            ),
        ),
        CrawledPage(
            url=f"{SITE}/shop/tarts",
            title="Pineapple tarts",
            product={
                "title": "Pineapple tarts",
                "url": f"{SITE}/shop/tarts",
                "variants": [{"images": [{"url": f"{SITE}/media/tarts.jpg", "alt": "Tarts"}]}],
            },
            jsonld=[{"@type": "Product", "name": "Pineapple tarts", "image": [f"{SITE}/media/tarts-2.jpg"]}],
        ),
    ],
)


def _jpeg(w: int, h: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "#c08040").save(buf, "JPEG")
    return buf.getvalue()


def test_website_suggestions_skip_logos_icons_and_inline_images() -> None:
    urls = {s.url: s for s in website_photos(SNAPSHOT)}
    assert set(urls) == {BIG, SMALL, f"{SITE}/media/tarts.jpg", f"{SITE}/media/tarts-2.jpg"}
    assert (
        urls[SMALL].caption == "Our kitchen" and urls[SMALL].found_on == f"{SITE}/"
    )  # relative link resolved
    assert urls[f"{SITE}/media/tarts.jpg"].found_on == f"{SITE}/shop/tarts"


def test_staff_pick_photos_confirm_rights_and_import_them(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    served = {BIG: _jpeg(1200, 800), SMALL: _jpeg(300, 300), IG_PHOTO: _jpeg(1080, 1350)}
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = f"https://{request.headers['host']}{request.url.path}"  # the fetcher dials the checked IP
        asked.append(url)
        if url in served:
            return httpx.Response(200, content=served[url], headers={"content-type": "image/jpeg"})
        return httpx.Response(404)

    monkeypatch.setattr(
        routes_media,
        "fetcher",
        lambda: SafeFetcher(resolver=lambda h, p: ["93.184.216.34"], transport=httpx.MockTransport(handler)),
    )
    k = _new(client, "Photo Import Bakery")
    profile = SocialProfile(
        platform="instagram",
        handle="@kampongcrumb",
        url="https://www.instagram.com/kampongcrumb/",
        read_ok=True,
        note="Read through the connected account",
        recent_posts=[
            SocialPost(url="https://www.instagram.com/p/P1/", caption="Fresh tarts", image_url=IG_PHOTO)
        ],
        checked_at="2026-11-08",
    )
    with get_sessionmaker().begin() as s:
        for kind, body in (("CrawlSnapshot", SNAPSHOT), ("SocialProfile", profile)):
            write_artifact(
                s,
                NewArtifact(kind=kind, body=body.model_dump(mode="json"), lineage_id=None),
                tenant_id=uuid.UUID(get_settings().tenant_id),
                producer="test",
                workspace_id=uuid.UUID(k["id"]),
            )
    base = f"/api/clients/{k['id']}/media"
    found = client.get(f"{base}/suggestions").json()
    by_url = {s["url"]: s for s in found}
    assert by_url[IG_PHOTO]["source"] == "instagram" and by_url[IG_PHOTO]["caption"] == "Fresh tarts"
    assert by_url[BIG]["source"] == "website" and not by_url[BIG]["imported"]
    assert asked == []  # listing downloads nothing

    picked = [BIG, SMALL, IG_PHOTO, "https://elsewhere.example/stock.jpg"]
    refused = client.post(f"{base}/import", json={"urls": picked, "rights_attested": False})
    assert refused.status_code == 422 and "owns or licensed" in refused.json()["detail"]
    assert asked == []

    r = client.post(f"{base}/import", json={"urls": picked, "rights_attested": True, "shows_people": False})
    assert r.status_code == 200, r.text
    out = {x["url"]: x for x in r.json()["results"]}
    assert r.json()["imported"] == 2, r.json()
    assert out[BIG]["status"] == "imported" and out[IG_PHOTO]["status"] == "imported"
    assert out[SMALL]["status"] == "skipped" and "Too small" in out[SMALL]["reason"]
    assert out["https://elsewhere.example/stock.jpg"]["status"] == "skipped"  # not a suggestion
    assert "https://elsewhere.example/stock.jpg" not in asked  # and never fetched

    media = {
        f["source_url"]: f
        for f in client.get(f"/api/clients/{k['id']}/files", params={"purpose": "media"}).json()
    }
    assert media[BIG]["rights_attested"] and media[BIG]["tags"] == ["from website"]
    assert media[IG_PHOTO]["tags"] == ["from instagram"] and media[IG_PHOTO]["people_consent"] is False

    again = client.post(f"{base}/import", json={"urls": [BIG], "rights_attested": True}).json()
    assert again["imported"] == 0 and again["results"][0]["status"] == "already"
    assert {s["url"]: s["imported"] for s in client.get(f"{base}/suggestions").json()}[BIG] is True
