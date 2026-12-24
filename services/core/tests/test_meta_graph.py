"""Publishing through the Meta Graph API (ADR-0043), against a mocked Graph API."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from athena.api import routes_publish
from athena.artifacts import NewArtifact, write_artifact
from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import AssetExternalRef
from athena.publishers.meta_graph import MetaGraphPublisher, PublishError, graph_config, instagram_plan
from athena.schemas.publishing import ScheduledImage, ScheduledPost
from athena.secrets.crypto import new_master_key
from tests.test_clients import _new, client  # noqa: F401  (fixture)


def _post(**over: Any) -> ScheduledPost:
    body: dict[str, Any] = {
        "campaign_id": "c1",
        "concept_id": "k1",
        "placement": "instagram_feed",
        "channel": "instagram",
        "scheduled_at": "2026-12-01T19:30:00+08:00",
        "format": "carousel",
        "hook": "Three Crombolonis",
        "caption": "Buy 3 Crombolonis, the Kouign Amann is on us.",
        "hashtags": ["#tiongbahru"],
        "images": [
            ScheduledImage(blob_sha256="b" * 64, ratio="4:5", frame_index=1, work_item_id="w2"),
            ScheduledImage(blob_sha256="a" * 64, ratio="4:5", frame_index=0, work_item_id="w1"),
        ],
    }
    body.update(over)
    return ScheduledPost.model_validate(body)


def test_instagram_plans() -> None:
    [[one]] = instagram_plan(_post(images=[]), ["https://x/a.png"], ai_made=True)
    assert one.params == {
        "image_url": "https://x/a.png",
        "caption": _post().caption + "\n\n#tiongbahru",
        "is_ai_generated": "true",
    }
    [carousel] = instagram_plan(_post(), ["https://x/a.png", "https://x/b.png"], ai_made=True)
    *children, top = carousel
    assert [c.params for c in children] == [
        {"image_url": "https://x/a.png", "is_carousel_item": "true"},
        {"image_url": "https://x/b.png", "is_carousel_item": "true"},
    ]  # the AI flag goes on the carousel only, as Meta requires
    assert top.params["media_type"] == "CAROUSEL" and top.params["is_ai_generated"] == "true"
    stories = instagram_plan(
        _post(placement="instagram_story"), ["https://x/a.png", "https://x/b.png"], ai_made=False
    )
    assert [[c.params["media_type"] for c in g] for g in stories] == [["STORIES"], ["STORIES"]]
    with pytest.raises(PublishError):
        instagram_plan(_post(), ["u"] * 11, ai_made=False)


class Graph:
    """A small stand-in for graph.facebook.com: containers, their status, publishing, Page photos."""

    def __init__(self, fail_token: bool = False) -> None:
        self.n = 0
        self.seen: list[tuple[str, str, dict[str, Any]]] = []
        self.polls: dict[str, int] = {}
        self.fail_token = fail_token

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"].startswith("Bearer ")
        path = request.url.path.removeprefix(f"/{graph_config().version}/")
        body = json.loads(request.content) if request.content else dict(request.url.params)
        self.seen.append((request.method, path, body))
        if self.fail_token:
            return httpx.Response(400, json={"error": {"message": "Invalid OAuth access token", "code": 190}})
        if request.method == "GET" and body.get("fields") == "name":
            return httpx.Response(200, json={"id": path, "name": "Tiong Bahru Bakery"})
        if request.method == "GET":
            self.polls[path] = self.polls.get(path, 0) + 1
            return httpx.Response(
                200, json={"status_code": "IN_PROGRESS" if self.polls[path] == 1 else "FINISHED"}
            )
        self.n += 1
        if path.endswith("/feed") or path.endswith("/media_publish"):
            return httpx.Response(200, json={"id": f"post{self.n}"})
        return httpx.Response(200, json={"id": f"c{self.n}"})


def test_carousel_is_created_waited_on_and_published() -> None:
    graph = Graph()
    pub = MetaGraphPublisher("t" * 30, transport=httpx.MockTransport(graph), sleep=lambda _s: None)
    ids = pub.publish_instagram("1784", _post(), ["https://x/a.png", "https://x/b.png"], ai_made=False)
    assert ids == ["post4"]
    posts = [(p, b) for m, p, b in graph.seen if m == "POST"]
    assert [p for p, _ in posts] == ["1784/media", "1784/media", "1784/media", "1784/media_publish"]
    assert posts[2][1]["children"] == "c1,c2" and posts[3][1] == {"creation_id": "c3"}
    assert all(n == 2 for n in graph.polls.values())  # each container polled until FINISHED


def test_facebook_several_pictures_become_one_post() -> None:
    graph = Graph()
    pub = MetaGraphPublisher("t" * 30, transport=httpx.MockTransport(graph), sleep=lambda _s: None)
    p = _post(channel="facebook", placement="facebook_feed")
    assert pub.publish_facebook("4455", p, ["https://x/a.png", "https://x/b.png"]) == ["post3"]
    feed = graph.seen[-1]
    assert feed[1] == "4455/feed" and feed[2]["attached_media"] == [
        {"media_fbid": "c1"},
        {"media_fbid": "c2"},
    ]
    with pytest.raises(PublishError, match="stories"):
        pub.publish_facebook("4455", _post(channel="facebook", placement="facebook_story"), ["u"])


def test_connect_and_publish_now(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setenv("ATHENA_SECRETS_KEY", new_master_key())
    monkeypatch.setenv("ATHENA_PUBLIC_URL", "https://athena.example")
    get_settings.cache_clear()
    graph = Graph()
    monkeypatch.setattr(
        routes_publish,
        "publisher",
        lambda token: MetaGraphPublisher(token, transport=httpx.MockTransport(graph), sleep=lambda _s: None),
    )
    k = _new(client, "Graph Bakery")
    with get_sessionmaker().begin() as s:
        write_artifact(
            s,
            NewArtifact(kind="ScheduledPost", body=_post().model_dump(mode="json"), lineage_id=None),
            tenant_id=uuid.UUID(get_settings().tenant_id),
            producer="test",
            workspace_id=uuid.UUID(k["id"]),
        )
    sched = client.get(
        "/api/schedule", params={"client_id": k["id"], "start": "2026-11-01", "end": "2026-12-31"}
    )
    post_id = sched.json()["posts"][0]["id"]
    url = f"/api/clients/{k['id']}/meta"
    assert client.get(url).json()["connected"] is False
    assert client.post(f"/api/scheduled-posts/{post_id}/publish", json={"confirm": True}).status_code == 409

    token = "EAAB" + "x" * 40 + "WXYZ"
    graph.fail_token = True
    bad = client.put(url, json={"page_id": "445566", "ig_user_id": "178400", "token": token})
    assert (
        bad.status_code == 422
        and "Reconnect" in bad.json()["detail"]
        and "Nothing was saved" in bad.json()["detail"]
    )
    graph.fail_token = False
    ok = client.put(url, json={"page_id": "445566", "ig_user_id": "178400", "token": token})
    assert ok.status_code == 200 and ok.json()["label"] == "Tiong Bahru Bakery"
    assert ok.json()["token_suffix"] == "WXYZ" and token not in ok.text  # the token is never shown again

    assert client.post(f"/api/scheduled-posts/{post_id}/publish", json={"confirm": False}).status_code == 422
    graph.fail_token = True  # Meta refuses: the post is marked failed with the reason, nothing else changes
    refused = client.post(f"/api/scheduled-posts/{post_id}/publish", json={"confirm": True})
    assert refused.status_code == 502 and "Reconnect" in refused.json()["detail"]
    sched = client.get(
        "/api/schedule", params={"client_id": k["id"], "start": "2026-11-01", "end": "2026-12-31"}
    )
    assert sched.json()["posts"][0]["state"] == "failed"
    graph.fail_token = False
    r = client.post(f"/api/scheduled-posts/{post_id}/publish", json={"confirm": True})
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "published"
    media = [b for m, p, b in graph.seen if m == "POST" and p == "178400/media"]
    links = [b["image_url"] for b in media if "image_url" in b]
    assert links and all(u.startswith("https://athena.example/api/blob?") for u in links)
    # Nothing else was linked, as there are no Asset artifacts for these test pictures.
    with get_sessionmaker()() as s:
        assert s.scalars(select(AssetExternalRef)).all() == []
    again = client.post(f"/api/scheduled-posts/{post_id}/publish", json={"confirm": True})
    assert again.status_code == 409  # already published

    assert client.delete(url).status_code == 204 and client.get(url).json()["connected"] is False
    get_settings.cache_clear()


def test_schedule_on_meta_publishes_at_its_time_as_the_person(
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR-0043: a person presses Schedule; the due sweep sends it at its time, never early or late."""
    from datetime import UTC, datetime, timedelta

    from athena.db.tables import AuditEvent

    monkeypatch.setenv("ATHENA_SECRETS_KEY", new_master_key())
    monkeypatch.setenv("ATHENA_PUBLIC_URL", "https://athena.example")
    get_settings.cache_clear()
    graph = Graph()
    monkeypatch.setattr(
        routes_publish,
        "publisher",
        lambda token: MetaGraphPublisher(token, transport=httpx.MockTransport(graph), sleep=lambda _s: None),
    )
    k = _new(client, "Scheduled Graph Bakery")
    soon = datetime.now(UTC) + timedelta(hours=2)
    with get_sessionmaker().begin() as s:
        for hook in ("On time", "Missed"):
            write_artifact(
                s,
                NewArtifact(
                    kind="ScheduledPost",
                    body=_post(hook=hook, scheduled_at=soon.isoformat()).model_dump(mode="json"),
                    lineage_id=None,
                ),
                tenant_id=uuid.UUID(get_settings().tenant_id),
                producer="test",
                workspace_id=uuid.UUID(k["id"]),
            )
    window = {
        "client_id": k["id"],
        "start": f"{soon - timedelta(days=2):%Y-%m-%d}",
        "end": f"{soon + timedelta(days=2):%Y-%m-%d}",
    }
    ids = {p["hook"]: p["id"] for p in client.get("/api/schedule", params=window).json()["posts"]}
    url = f"/api/scheduled-posts/{ids['On time']}/schedule"
    assert client.post(url, json={"confirm": True}).status_code == 409  # no connection yet: nothing scheduled
    token = "EAAB" + "x" * 40 + "WXYZ"
    conn = {"page_id": "445566", "ig_user_id": "178400", "token": token}
    assert client.put(f"/api/clients/{k['id']}/meta", json=conn).status_code == 200
    assert client.post(url, json={"confirm": False}).status_code == 422
    past = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    assert client.post(url, json={"confirm": True, "scheduled_at": past}).status_code == 422
    r = client.post(url, json={"confirm": True})
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "scheduled" and r.json()["publisher"] == "meta_graph"
    missed = client.post(f"/api/scheduled-posts/{ids['Missed']}/schedule", json={"confirm": True})
    assert missed.status_code == 200

    def sweep(at: datetime) -> list[str]:
        with get_sessionmaker()() as db:
            return routes_publish.publish_due(db, now=at)

    published = len([1 for m, p, _ in graph.seen if m == "POST" and p.endswith("media_publish")])
    assert sweep(datetime.now(UTC)) == []  # not yet: nothing is sent early
    # The "Missed" post's worker was down for three hours: it is marked failed, not sent late.
    with get_sessionmaker().begin() as s:
        from athena import scheduling

        rows = {ScheduledPost.model_validate(a.body).hook: a for a in scheduling.current(s, a_tenant())}
        late = ScheduledPost.model_validate(rows["Missed"].body)
        late.scheduled_at = datetime.now(UTC) - timedelta(hours=3)
        write_artifact(
            s,
            NewArtifact(
                kind="ScheduledPost", body=late.model_dump(mode="json"), lineage_id=rows["Missed"].lineage_id
            ),
            tenant_id=a_tenant(),
            producer="test",
            workspace_id=uuid.UUID(k["id"]),
        )
    done = sweep(soon + timedelta(minutes=1))
    assert len(done) == 2 and any(d.endswith(": late") for d in done), done
    posts = {p["hook"]: p for p in client.get("/api/schedule", params=window).json()["posts"]}
    assert posts["On time"]["state"] == "published" and posts["On time"]["updated_by"].endswith("(scheduled)")
    assert posts["Missed"]["state"] == "failed" and "not sent late" in posts["Missed"]["note"]
    assert len([1 for m, p, _ in graph.seen if m == "POST" and p.endswith("media_publish")]) == published + 1
    assert sweep(soon + timedelta(minutes=2)) == []  # sent once, never twice
    with get_sessionmaker()() as s:
        assert s.scalars(select(AuditEvent).where(AuditEvent.action == "schedule.meta")).all()
    # Marking a post "scheduled elsewhere" by hand never hands it to the sweep.
    by_hand = client.post(
        f"/api/scheduled-posts/{ids['Missed']}/state", json={"state": "scheduled", "note": ""}
    )
    assert by_hand.status_code == 200 and by_hand.json()["publisher"] == "scheduler_csv"
    get_settings.cache_clear()


def a_tenant() -> uuid.UUID:
    return uuid.UUID(get_settings().tenant_id)
