"""Reading Instagram and Facebook through Meta's Graph API (ADR-0068)."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from athena import social_sources
from athena.api import routes_competitors, routes_publish
from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.orchestration import runner
from athena.publishers.meta_graph import MetaGraphPublisher, graph_config
from athena.secrets.crypto import new_master_key
from athena.social_sources import MetaSource, read_competitor, read_own
from athena.steps import brand_library as bl
from athena.steps import competitor_ads, competitor_sites, social  # noqa: F401  (registers the steps)
from athena.tools.meta_read import MetaReader, MetaReadError
from tests.test_clients import _new, client  # noqa: F401  (fixture)

PAGE, IG = "445566", "178400"


def _media(n: int, likes: int) -> dict[str, Any]:
    return {
        "data": [
            {
                "id": f"m{i}",
                "media_type": "VIDEO" if i == 2 else "IMAGE",
                "media_url": f"https://scontent.cdninstagram.com/full{i}.jpg",
                "thumbnail_url": f"https://scontent.cdninstagram.com/thumb{i}.jpg",
                "permalink": f"https://www.instagram.com/p/P{i}/",
                "caption": f"Fresh bake number {i}",
                "timestamp": "2026-11-01T09:00:00+0000",
                "like_count": likes,
                "comments_count": 20,
            }
            for i in range(1, n + 1)
        ]
    }


class ReadGraph:
    """A stand-in for graph.facebook.com's read endpoints."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, str]] = []
        self.error: dict[str, Any] | None = None
        self.user_token = False  # a user token: Pages are under me/accounts

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"].startswith("Bearer ")
        path = request.url.path.removeprefix(f"/{graph_config().version}/")
        fields = request.url.params.get("fields", "")
        self.seen.append((path, fields))
        if self.error:
            return httpx.Response(400, json={"error": self.error})
        if path == "me" and self.user_token:
            return httpx.Response(
                400, json={"error": {"message": "(#100) Tried accessing nonexisting field", "code": 100}}
            )
        if path == "me":
            return httpx.Response(200, json={"instagram_business_account": {"id": IG}, "id": PAGE})
        if path == "me/accounts":
            return httpx.Response(
                200, json={"data": [{"id": "1"}, {"id": PAGE, "instagram_business_account": {"id": IG}}]}
            )
        if path == PAGE and fields == "name":  # the connection check when connecting
            return httpx.Response(200, json={"id": PAGE, "name": "Tiong Bahru Bakery"})
        if path == IG and fields.startswith("business_discovery"):
            m = re.search(r"username\(([\w.]+)\)", fields)
            assert m and "like_count" in fields
            if m.group(1) == "personalacct":
                return httpx.Response(
                    400, json={"error": {"message": "Invalid user id", "code": 110, "error_subcode": 2207013}}
                )
            found = {
                "username": m.group(1),
                "name": "Rival Bakery",
                "followers_count": 5000,
                "media_count": 80,
            }
            return httpx.Response(
                200, json={"business_discovery": {**found, "media": _media(2, 100)}, "id": IG}
            )
        if path == IG:
            own = {"username": "tiongbahrubakery", "name": "Tiong Bahru Bakery", "biography": "Since 2008"}
            return httpx.Response(
                200,
                json={
                    **own,
                    "followers_count": 12400,
                    "follows_count": 80,
                    "media_count": 310,
                    "media": _media(3, 50),
                },
            )
        if path == PAGE:
            page = {"name": "Tiong Bahru Bakery", "username": "tiongbahrubakery", "about": "Croissants"}
            return httpx.Response(
                200, json={**page, "followers_count": 8800, "link": "https://www.facebook.com/tbb"}
            )
        if path == f"{PAGE}/photos":
            assert request.url.params["type"] == "uploaded"
            photo = {
                "images": [
                    {"source": "https://scontent.xx.fbcdn.net/small.jpg", "width": 320, "height": 320},
                    {"source": "https://scontent.xx.fbcdn.net/big.jpg", "width": 2048, "height": 2048},
                ],
                "name": "Kouign-amann week",
                "link": "https://www.facebook.com/photo/?fbid=1",
                "created_time": "2026-10-30T02:00:00+0000",
                "reactions": {"data": [], "summary": {"total_count": 41}},
                "comments": {"data": [], "summary": {"total_count": 3}},
            }
            return httpx.Response(200, json={"data": [photo]})
        return httpx.Response(404, json={"error": {"message": f"unknown path {path}", "code": 803}})


def _reader(graph: ReadGraph) -> MetaReader:
    return MetaReader("EAAB-test-token", transport=httpx.MockTransport(graph))


def test_the_reader_maps_instagram_facebook_and_business_discovery() -> None:
    graph = ReadGraph()
    r = _reader(graph)
    ig = r.instagram(IG)
    assert ig.read_ok and ig.handle == "@tiongbahrubakery" and ig.followers == 12400 and ig.post_count == 310
    assert ig.bio == "Since 2008" and len(ig.recent_posts) == 3
    assert ig.recent_posts[0].image_url == "https://scontent.cdninstagram.com/full1.jpg"
    assert (
        ig.recent_posts[1].image_url == "https://scontent.cdninstagram.com/thumb2.jpg"
    )  # a video: its cover
    assert ig.recent_posts[0].likes == 50 and ig.recent_posts[0].url == "https://www.instagram.com/p/P1/"

    fb = r.facebook(PAGE)
    assert fb.read_ok and fb.followers == 8800 and fb.display_name == "Tiong Bahru Bakery"
    [photo] = fb.recent_posts
    assert photo.image_url == "https://scontent.xx.fbcdn.net/big.jpg"  # the largest size
    assert photo.likes == 41 and photo.comments == 3 and photo.caption == "Kouign-amann week"

    rival = r.discover(IG, "@rivalbakery")
    assert rival.read_ok and rival.handle == "@rivalbakery" and rival.followers == 5000
    assert "Business Discovery" in rival.note and [p.likes for p in rival.recent_posts] == [100, 100]


def test_meta_errors_say_what_to_do() -> None:
    graph = ReadGraph()
    graph.error = {"message": "Error validating access token", "code": 190}
    with pytest.raises(MetaReadError, match="Reconnect the client's Page"):
        _reader(graph).instagram(IG)
    graph.error = {"message": "(#10) Application does not have permission", "code": 10}
    with pytest.raises(MetaReadError, match="lacks a permission"):
        _reader(graph).discover(IG, "rivalbakery")


def test_the_connection_reads_the_clients_own_accounts_and_others_through_discovery() -> None:
    src = MetaSource(_reader(ReadGraph()), PAGE, IG)
    mine = read_own(src, "instagram", "@TiongBahruBakery", "https://www.instagram.com/tiongbahrubakery/")
    assert mine is not None and "connected account" in mine.note and mine.followers == 12400
    other = read_own(src, "instagram", "@rivalbakery", "https://www.instagram.com/rivalbakery/")
    assert other is not None and "Business Discovery" in other.note
    page = read_own(src, "facebook", "tiongbahrubakery", "https://www.facebook.com/tiongbahrubakery/")
    assert page is not None and page.read_ok and page.platform == "facebook"
    assert read_own(MetaSource(src.reader, PAGE, None), "instagram", "@x", "u") is None  # no Instagram linked
    assert read_own(src, "tiktok", "@x", "u") is None  # not Meta's: the caller falls back
    assert read_competitor(src, "facebook", "@rival", "u") is None  # other Pages need Meta's review

    personal = read_competitor(src, "instagram", "@personalacct", "https://www.instagram.com/personalacct/")
    assert personal is not None and not personal.read_ok
    assert "business and creator accounts only" in personal.note


def test_competitors_are_read_through_the_clients_connection(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ATHENA_SECRETS_KEY", new_master_key())
    get_settings.cache_clear()
    graph = ReadGraph()

    def run_now(ids: Iterable[uuid.UUID]) -> None:
        for i in list(ids):
            run_now(runner.execute(i, worker_id="test").enqueue)

    def no_firecrawl() -> None:
        raise AssertionError("Firecrawl must not be asked for Instagram when Meta can read it")

    monkeypatch.setattr(routes_competitors, "enqueue", run_now)
    monkeypatch.setattr(bl, "_has_firecrawl_key", lambda: True)
    monkeypatch.setattr(social, "firecrawl_client", no_firecrawl)
    monkeypatch.setattr(social, "_download", lambda url: None)  # no real picture fetches in tests
    monkeypatch.setattr(
        routes_publish,
        "publisher",
        lambda token: MetaGraphPublisher(token, transport=httpx.MockTransport(graph)),
    )
    monkeypatch.setattr(social_sources, "reader_factory", lambda token: _reader(graph))
    k = _new(client, "Graph Rival Bakery")
    token = "EAAB" + "x" * 40 + "WXYZ"
    assert (
        client.put(
            f"/api/clients/{k['id']}/meta", json={"page_id": PAGE, "ig_user_id": IG, "token": token}
        ).status_code
        == 200
    )
    url = f"/api/clients/{k['id']}/competitors"
    client.put(
        url,
        json={
            "competitors": [
                {"name": "Rival Bakery", "platform": "instagram", "handle": "@rivalbakery"},
                {"name": "Home Baker", "platform": "instagram", "handle": "@personalacct"},
            ]
        },
    )
    assert client.post(f"{url}/collect").status_code == 202
    view = client.get(url).json()
    assert view["state"] == "ready", view
    rival, personal = view["posts"]["competitors"]
    assert rival["read_ok"] and rival["followers"] == 5000 and len(rival["posts"]) == 2
    assert rival["posts"][0]["er"] == 0.024 and rival["posts"][0]["er_basis"] == ["likes", "comments"]
    assert not personal["read_ok"] and "Business Discovery" in personal["note"]
    assert all(token not in f for _, f in graph.seen)  # the token travels only in the header


def test_the_agency_account_reads_any_business_account_without_a_client_connection(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = ReadGraph()
    monkeypatch.setenv("ATHENA_META_RESEARCH_TOKEN", "EAAB-agency-research-token")
    monkeypatch.setattr(social_sources, "reader_factory", lambda token: _reader(graph))
    with get_sessionmaker()() as s:
        src = social_sources.research_source(s)
    assert src is not None and src.agency and src.ig_user_id == IG
    graph.user_token = True  # a user token finds the account among its Pages
    with get_sessionmaker()() as s:
        found = social_sources.research_source(s)
    assert found is not None and found.ig_user_id == IG

    own = read_own([src], "instagram", "@tiongbahrubakery", "https://www.instagram.com/tiongbahrubakery/")
    assert own is not None and own.read_ok and "Business Discovery" in own.note  # never "connected account"
    assert (
        read_own([src], "facebook", "tiongbahrubakery", "u") is None
    )  # the agency account never reads Pages

    def run_now(ids: Iterable[uuid.UUID]) -> None:
        for i in list(ids):
            run_now(runner.execute(i, worker_id="test").enqueue)

    monkeypatch.setattr(routes_competitors, "enqueue", run_now)
    monkeypatch.setattr(bl, "_has_firecrawl_key", lambda: False)
    monkeypatch.setattr(social, "_download", lambda url: None)  # no real picture fetches in tests
    k = _new(client, "Agency Read Bakery")  # no Meta connection for this client
    url = f"/api/clients/{k['id']}/competitors"
    client.put(
        url,
        json={"competitors": [{"name": "Rival Bakery", "platform": "instagram", "handle": "@rivalbakery"}]},
    )
    assert client.post(f"{url}/collect").status_code == 202
    [rival] = client.get(url).json()["posts"]["competitors"]
    assert rival["read_ok"] and rival["followers"] == 5000 and "Business Discovery" in rival["note"]


def test_an_instagram_video_keeps_its_video_address_beside_the_cover() -> None:
    """ADR-0061: Meta's media_url for a video is the file; the cover stays the thumbnail."""
    from athena.tools.meta_read import instagram_post

    video = instagram_post(
        {
            "media_type": "VIDEO",
            "media_url": "https://cdn.example/v.mp4",
            "thumbnail_url": "https://cdn.example/t.jpg",
        }
    )
    assert video.video_url == "https://cdn.example/v.mp4" and video.image_url == "https://cdn.example/t.jpg"
    picture = instagram_post({"media_type": "IMAGE", "media_url": "https://cdn.example/p.jpg"})
    assert picture.video_url is None and picture.image_url == "https://cdn.example/p.jpg"
