"""Publishing a finished video or reel through Meta (ADR-0043, ADR-0008, ADR-0038), mocked Graph API.

No live Meta calls: every request goes to httpx.MockTransport.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from athena import scheduling
from athena.api import routes_publish
from athena.artifacts import NewArtifact, write_artifact
from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import AssetExternalRef
from athena.publishers.meta_graph import (
    MetaGraphPublisher,
    PublishError,
    graph_config,
    instagram_plan,
    video_problem,
)
from athena.schemas.planning import PlacementCopy
from athena.schemas.publishing import ScheduledImage, ScheduledPost, ScheduledVideo
from athena.secrets.crypto import new_master_key
from athena.steps.export import schedule_posts
from tests.test_clients import _new, client  # noqa: F401  (fixture)
from tests.test_meta_graph import Graph

VIDEO_SHA = "d" * 64


def _video(**over: Any) -> ScheduledVideo:
    body: dict[str, Any] = {"blob_sha256": VIDEO_SHA, "ratio": "9:16", "duration": 15.0, "work_item_id": "v1"}
    body.update(over)
    return ScheduledVideo.model_validate(body)


def _post(**over: Any) -> ScheduledPost:
    body: dict[str, Any] = {
        "campaign_id": "c1",
        "concept_id": "k1",
        "placement": "instagram_reel",
        "channel": "instagram",
        "scheduled_at": "2026-12-01T19:30:00+08:00",
        "format": "single_image",
        "hook": "Three Crombolonis",
        "caption": "Buy 3 Crombolonis, the Kouign Amann is on us.",
        "hashtags": ["#tiongbahru"],
        "images": [],
        "video": _video(),
    }
    body.update(over)
    return ScheduledPost.model_validate(body)


def _publisher(graph: Graph, waits: list[float] | None = None) -> MetaGraphPublisher:
    return MetaGraphPublisher(
        "t" * 30,
        transport=httpx.MockTransport(graph),
        sleep=(lambda s: waits.append(s)) if waits is not None else (lambda _s: None),
    )


# --- the plan builders ----------------------------------------------------------------------------


def test_a_reel_is_one_reels_container_with_the_ai_flag_and_share_to_feed() -> None:
    [[reel]] = instagram_plan(_post(), [], ai_made=True, video_url="https://x/v.mp4")
    assert reel.video is True
    assert reel.params == {
        "video_url": "https://x/v.mp4",
        "media_type": "REELS",
        "caption": _post().caption + "\n\n#tiongbahru",
        "share_to_feed": "true",
        "is_ai_generated": "true",
    }
    [[unflagged]] = instagram_plan(_post(), [], ai_made=False, video_url="https://x/v.mp4")
    assert "is_ai_generated" not in unflagged.params


def test_a_video_story_is_one_stories_container_with_a_video_url() -> None:
    p = _post(placement="instagram_story", video=_video(duration=12))
    [[story]] = instagram_plan(p, ["https://x/ignored.png"], ai_made=True, video_url="https://x/v.mp4")
    assert story.params == {"video_url": "https://x/v.mp4", "media_type": "STORIES"}
    assert story.video is True


def test_a_video_without_a_link_or_outside_meta_limits_says_what_to_fix() -> None:
    with pytest.raises(PublishError, match="no link"):
        instagram_plan(_post(), [], ai_made=True)
    square = _post(video=_video(ratio="1:1"))
    with pytest.raises(PublishError, match=r"Reels need a 9:16 video; this one is 1:1"):
        instagram_plan(square, [], ai_made=True, video_url="https://x/v.mp4")
    with pytest.raises(PublishError, match=r"take videos between 3 and 60 seconds; this one is 75"):
        instagram_plan(
            _post(placement="instagram_story", video=_video(duration=75)),
            [],
            ai_made=True,
            video_url="https://x/v.mp4",
        )
    assert video_problem(_post(video=_video(duration=2)), "instagram_reel") is not None
    assert video_problem(_post(), "instagram_reel") is None
    assert video_problem(_post(video=None), "instagram_reel") is None


def test_the_video_limits_live_in_config_with_a_checked_date() -> None:
    cfg = graph_config()
    assert cfg.video is not None and cfg.video.checked
    assert cfg.poll_max_seconds_video > cfg.poll_max_seconds


# --- the publisher --------------------------------------------------------------------------------


def test_a_reel_is_created_waited_on_and_published() -> None:
    graph = Graph()
    pub = _publisher(graph)
    ids = pub.publish_instagram("1784", _post(), [], ai_made=True, video_url="https://x/v.mp4")
    assert ids == ["post2"]
    posts = [(p, b) for m, p, b in graph.seen if m == "POST"]
    assert [p for p, _ in posts] == ["1784/media", "1784/media_publish"]
    assert posts[0][1]["media_type"] == "REELS" and posts[0][1]["video_url"] == "https://x/v.mp4"
    assert posts[1][1] == {"creation_id": "c1"}
    assert graph.polls == {"c1": 2}  # IN_PROGRESS, then FINISHED


def test_video_containers_get_the_longer_poll_window() -> None:
    class Stuck(Graph):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            if request.method == "GET" and "status_code" in str(request.url):
                return httpx.Response(200, json={"status_code": "IN_PROGRESS"})
            return super().__call__(request)

    waits: list[float] = []
    cfg = graph_config()
    with pytest.raises(PublishError, match="took too long"):
        _publisher(Stuck(), waits).publish_instagram("1784", _post(), [], True, "https://x/v.mp4")
    assert sum(waits) == cfg.poll_max_seconds_video

    waits_img: list[float] = []
    image_post = _post(video=None, placement="instagram_feed", images=[_image()])
    with pytest.raises(PublishError, match="took too long"):
        _publisher(Stuck(), waits_img).publish_instagram("1784", image_post, ["https://x/a.png"], True)
    assert sum(waits_img) == cfg.poll_max_seconds  # pictures keep the short window


def _image() -> ScheduledImage:
    return ScheduledImage(blob_sha256="a" * 64, ratio="4:5", frame_index=0, work_item_id="w1")


@pytest.mark.parametrize("status", ["ERROR", "EXPIRED"])
def test_a_container_that_fails_says_so_in_plain_words(status: str) -> None:
    class Failing(Graph):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            if request.method == "GET" and "status_code" in str(request.url):
                return httpx.Response(200, json={"status_code": status})
            return super().__call__(request)

    with pytest.raises(PublishError, match=rf"could not prepare the video.*\({status.lower()}\)"):
        _publisher(Failing()).publish_instagram("1784", _post(), [], True, "https://x/v.mp4")


def test_facebook_video_posts_file_url_and_description() -> None:
    graph = Graph()
    p = _post(channel="facebook", placement="facebook_feed", video=_video(ratio="16:9", duration=40))
    assert _publisher(graph).publish_facebook("4455", p, [], "https://x/v.mp4") == ["c1"]
    method, path, body = graph.seen[-1]
    assert (method, path) == ("POST", "4455/videos")
    assert body == {"file_url": "https://x/v.mp4", "description": p.caption + "\n\n#tiongbahru"}
    with pytest.raises(PublishError, match="no link"):
        _publisher(graph).publish_facebook("4455", p, [])
    with pytest.raises(PublishError, match="stories"):
        _publisher(graph).publish_facebook(
            "4455", _post(channel="facebook", placement="facebook_story"), [], "u"
        )


# --- ScheduledPost, needs_republish and export ----------------------------------------------------


def test_a_changed_video_is_a_content_change_like_a_changed_picture() -> None:
    old = _post()
    assert not scheduling.content_changed(old, _post())
    assert scheduling.content_changed(old, _post(video=_video(blob_sha256="e" * 64)))
    assert scheduling.content_changed(old, _post(video=None))
    assert scheduling.content_changed(_post(video=None), old)
    # An old post written before the field existed still reads, as "pictures only".
    legacy = _post().model_dump(mode="json")
    del legacy["video"]
    assert ScheduledPost.model_validate(legacy).video is None


class _Ctx:
    def __init__(self, existing: list[ScheduledPost] | None = None) -> None:
        self._rows = [
            SimpleNamespace(body=p.model_dump(mode="json"), lineage_id=uuid.uuid4()) for p in existing or []
        ]

    def run_artifacts(self, kind: str) -> list[Any]:
        return self._rows if kind == "ScheduledPost" else []


def _concept() -> Any:
    return SimpleNamespace(id="k1", date="2026-12-01", format="single_image", hook="Three Crombolonis")


def _build(
    ctx: _Ctx, videos: dict[str, list[ScheduledVideo]] | None
) -> tuple[list[ScheduledPost], list[Any]]:
    copy = SimpleNamespace(
        placements=[
            PlacementCopy(placement=name, caption="Buy 3.", hashtags=[], alt_text="")
            for name in ("instagram_feed", "instagram_reel", "instagram_story", "facebook_feed")
        ]
    )
    requests = [
        SimpleNamespace(concept_id="k1", work_item_id="w1", language="en", ratio=r, frame_index=0)
        for r in ("4:5", "9:16")
    ]
    requests[1].work_item_id = "w2"
    assets = {
        "w1": SimpleNamespace(blob_sha256="a" * 64),
        "w2": SimpleNamespace(blob_sha256="b" * 64),
    }
    return schedule_posts(
        cast(Any, ctx),
        "camp",
        [_concept()],
        {"k1": cast(Any, copy)},
        cast(Any, requests),
        cast(Any, assets),
        videos,
    )


def test_export_attaches_the_video_to_reel_and_story_placements_only() -> None:
    posts, _ = _build(_Ctx(), {"k1": [_video(ratio="1:1"), _video(blob_sha256="f" * 64, work_item_id="v2")]})
    by = {p.placement: p for p in posts}
    assert by["instagram_reel"].video is not None
    assert by["instagram_story"].video is not None
    assert by["instagram_feed"].video is None and by["facebook_feed"].video is None
    # Both video placements prefer the 9:16 clip over the square one that comes first.
    for placement in ("instagram_reel", "instagram_story"):
        assert by[placement].video.blob_sha256 == "f" * 64  # pyright: ignore[reportOptionalMemberAccess]
    posts, _ = _build(_Ctx(), None)
    assert all(p.video is None for p in posts)


def test_a_new_video_after_hand_over_marks_the_post_needs_republish() -> None:
    first, _ = _build(_Ctx(), {"k1": [_video()]})
    reel = next(p for p in first if p.placement == "instagram_reel").model_copy(update={"state": "published"})
    unchanged = _Ctx([reel])
    posts, written = _build(unchanged, {"k1": [_video()]})
    assert next(p for p in posts if p.placement == "instagram_reel").state == "published"
    assert not any(w.body["placement"] == "instagram_reel" for w in written)  # nothing new to write
    posts, written = _build(unchanged, {"k1": [_video(blob_sha256="9" * 64)]})
    again = next(p for p in posts if p.placement == "instagram_reel")
    assert again.state == "needs_republish" and "video" in again.note
    assert any(w.body["placement"] == "instagram_reel" for w in written)


# --- the routes -----------------------------------------------------------------------------------


def _tenant() -> uuid.UUID:
    return uuid.UUID(get_settings().tenant_id)


def _setup(http: TestClient, monkeypatch: pytest.MonkeyPatch, graph: Graph) -> dict[str, Any]:
    monkeypatch.setenv("ATHENA_SECRETS_KEY", new_master_key())
    monkeypatch.setenv("ATHENA_PUBLIC_URL", "https://athena.example")
    get_settings.cache_clear()
    monkeypatch.setattr(
        routes_publish,
        "publisher",
        lambda token: MetaGraphPublisher(token, transport=httpx.MockTransport(graph), sleep=lambda _s: None),
    )
    k = _new(http, "Video Bakery " + uuid.uuid4().hex[:6])
    conn = {"page_id": "445566", "ig_user_id": "178400", "token": "EAAB" + "x" * 40 + "WXYZ"}
    assert http.put(f"/api/clients/{k['id']}/meta", json=conn).status_code == 200
    return k


def _seed(client_id: str, post: ScheduledPost, with_asset: bool = True) -> None:
    with get_sessionmaker().begin() as s:
        if with_asset:
            write_artifact(
                s,
                NewArtifact(
                    kind="VideoAsset",
                    body={
                        "blob_sha256": VIDEO_SHA,
                        "duration": 15,
                        "ratio": "9:16",
                        "keyframe_sha256": "",
                        "model": "test",
                        "request_id": "r",
                        "cost_usd": 0.0,
                    },
                    lineage_id=None,
                ),
                tenant_id=_tenant(),
                producer="test",
                workspace_id=uuid.UUID(client_id),
            )
        write_artifact(
            s,
            NewArtifact(kind="ScheduledPost", body=post.model_dump(mode="json"), lineage_id=None),
            tenant_id=_tenant(),
            producer="test",
            workspace_id=uuid.UUID(client_id),
        )


def _window(http: TestClient, client_id: str) -> list[dict[str, Any]]:
    r = http.get("/api/schedule", params={"client_id": client_id, "start": "2026-11-01", "end": "2026-12-31"})
    return cast(list[dict[str, Any]], r.json()["posts"])


def test_publish_a_reel_sends_a_signed_https_video_link_and_records_the_asset(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = Graph()
    k = _setup(client, monkeypatch, graph)
    _seed(k["id"], _post())
    [view] = _window(client, k["id"])
    assert view["has_video"] is True and view["video_seconds"] == 15 and view["frames"] == 0
    r = client.post(f"/api/scheduled-posts/{view['id']}/publish", json={"confirm": True})
    assert r.status_code == 200, r.text
    media = [b for m, p, b in graph.seen if m == "POST" and p == "178400/media"]
    assert len(media) == 1
    assert media[0]["media_type"] == "REELS" and media[0]["is_ai_generated"] == "true"
    assert media[0]["video_url"].startswith("https://athena.example/api/blob?")
    with get_sessionmaker()() as s:
        refs = s.scalars(select(AssetExternalRef)).all()
        assert [(x.platform, x.external_id.endswith("#video")) for x in refs] == [("meta_instagram", True)]
    with get_sessionmaker().begin() as s:  # the test teardown deletes artifacts these rows point at
        for ref in s.scalars(select(AssetExternalRef)).all():
            s.delete(ref)
    get_settings.cache_clear()


def test_schedule_and_publish_refuse_a_video_meta_would_refuse_before_sending_anything(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = Graph()
    k = _setup(client, monkeypatch, graph)
    _seed(k["id"], _post(video=_video(ratio="1:1")), with_asset=False)
    [view] = _window(client, k["id"])
    for action in ("publish", "schedule"):
        r = client.post(f"/api/scheduled-posts/{view['id']}/{action}", json={"confirm": True})
        assert r.status_code == 409 and "need a 9:16 video; this one is 1:1" in r.json()["detail"], r.text
    assert not [1 for m, _p, _b in graph.seen if m == "POST"]  # nothing reached Meta
    get_settings.cache_clear()


def test_a_video_needs_a_public_https_link(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = Graph()
    k = _setup(client, monkeypatch, graph)
    monkeypatch.setenv("ATHENA_PUBLIC_URL", "http://localhost:8000")
    get_settings.cache_clear()
    _seed(k["id"], _post(), with_asset=False)
    [view] = _window(client, k["id"])
    r = client.post(f"/api/scheduled-posts/{view['id']}/publish", json={"confirm": True})
    assert r.status_code == 409 and "public https link" in r.json()["detail"]
    get_settings.cache_clear()
