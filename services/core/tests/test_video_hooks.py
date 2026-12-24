"""Higgsfield's webhook for finished clips, with the reconciler as the fallback (ADR-0008, ADR-0047)."""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from athena.api import routes_posts, routes_video, routes_video_hooks
from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.llm.providers import FakeProvider
from athena.secrets.crypto import new_master_key
from athena.tools import video_gen
from athena.video_jobs import delivery_stats, reconcile
from tests.test_clients import _new, client  # noqa: F401  (fixture)
from tests.test_generation import critic, generation  # noqa: F401  (fixture)
from tests.test_production import TEXT, _photo, _upload

BODY = {"motion": "Steam rises from the pastry, slow push in", "duration": 5}


def _item(client: TestClient, generation: dict, name: str) -> tuple[str, str]:  # type: ignore[type-arg]  # noqa: F811
    """A finished picture: returns (post id, item id)."""
    k = _new(client, name)
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    llm.replies = [critic()]
    fid = _upload(client, k["id"], _photo())
    post = client.post(
        f"/api/clients/{k['id']}/posts",
        json={"file_id": fid, "ratios": ["9:16"], "family": "bottom-scrim", "text": TEXT.model_dump()},
    ).json()["id"]
    [item] = client.get(f"/api/posts/{post}").json()["items"]
    return post, item["id"]


@pytest.fixture
def hooked(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> video_gen.FakeVideoProvider:  # noqa: F811
    monkeypatch.setattr(routes_video, "enqueue", routes_posts.enqueue)
    monkeypatch.setattr(routes_video_hooks, "enqueue", routes_posts.enqueue)
    monkeypatch.setenv("ATHENA_HIGGSFIELD_API_KEY", "kid:ksecret")
    monkeypatch.setenv("ATHENA_PUBLIC_URL", "https://athena.example")
    monkeypatch.setenv("ATHENA_SECRETS_KEY", new_master_key())
    get_settings.cache_clear()
    fake = video_gen.FakeVideoProvider()
    monkeypatch.setitem(video_gen.VIDEO_PROVIDERS, "higgsfield", fake)
    return fake


def _clip(client: TestClient, item: str) -> dict:  # type: ignore[type-arg]  # noqa: F811
    r = client.post(f"/api/items/{item}/video", json=BODY)
    assert r.status_code == 202, r.text
    return r.json()


def _state(client: TestClient, post: str, clip_id: str) -> dict:  # type: ignore[type-arg]  # noqa: F811
    videos = client.get(f"/api/posts/{post}").json()["items"][0]["videos"]
    return next(c for c in videos if c["id"] == clip_id)


def test_the_clip_asks_for_a_webhook_and_the_webhook_brings_it_home(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    hooked: video_gen.FakeVideoProvider,
) -> None:
    post, item = _item(client, generation, "Hook Bakery")
    hooked.checks_until_done = 1
    clip = _clip(client, item)
    assert clip["state"] == "rendering"
    [url] = hooked.webhooks
    assert url is not None and url.startswith("https://athena.example/api/hooks/video/higgsfield?item=")
    parts = urlsplit(url)
    anon = TestClient(client.app)  # Higgsfield is not signed in
    # A forged signature moves nothing.
    forged = anon.post(f"{parts.path}?item={clip['id']}&sig=deadbeef")
    assert forged.status_code == 403
    odd = anon.post(f"{parts.path}?item={clip['id']}&sig=%C3%A9")  # non-ASCII: still the plain 403
    assert odd.status_code == 403
    assert _state(client, post, clip["id"])["state"] == "rendering"
    ok = anon.post(f"{parts.path}?{parts.query}", json={"status": "completed", "request_id": "ignored"})
    assert ok.status_code == 200 and ok.json() == {"received": True, "moved": True}
    assert _state(client, post, clip["id"])["state"] == "ready"  # the store step ran from the hook
    # A repeated delivery, and the reconciler arriving afterwards, find nothing left to do.
    again = anon.post(f"{parts.path}?{parts.query}")
    assert again.status_code == 200 and again.json()["moved"] is False
    with get_sessionmaker()() as s:
        assert reconcile(s) == []
        stats = delivery_stats(s)
    assert stats.webhook >= 1


def test_a_webhook_that_arrives_early_changes_nothing_and_the_reconciler_finishes_the_job(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    hooked: video_gen.FakeVideoProvider,
) -> None:
    post, item = _item(client, generation, "Lost Hook Bakery")
    hooked.checks_until_done = 3  # still rendering at the first looks
    clip = _clip(client, item)
    parts = urlsplit(hooked.webhooks[0] or "")
    anon = TestClient(client.app)
    early = anon.post(f"{parts.path}?{parts.query}")
    assert early.json()["moved"] is False  # the message is a hint: Higgsfield said it is still running
    assert _state(client, post, clip["id"])["state"] == "rendering"
    with get_sessionmaker()() as s:
        before = delivery_stats(s)
        routes_posts.enqueue(reconcile(s))  # the webhook never came: the reconciler's looks
        routes_posts.enqueue(reconcile(s))
    assert _state(client, post, clip["id"])["state"] == "ready"
    with get_sessionmaker()() as s:
        after = delivery_stats(s)
    assert after.reconciler == before.reconciler + 1


def test_no_public_address_means_no_webhook_and_the_reconciler_works_alone(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    hooked: video_gen.FakeVideoProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ATHENA_PUBLIC_URL", "http://localhost:3000")  # Higgsfield cannot reach it
    get_settings.cache_clear()
    post, item = _item(client, generation, "No Hook Bakery")
    clip = _clip(client, item)
    assert hooked.webhooks == [None]
    with get_sessionmaker()() as s:
        routes_posts.enqueue(reconcile(s, now=datetime.now(UTC)))
    assert _state(client, post, clip["id"])["state"] == "ready"


def test_the_alert_fires_when_the_reconciler_does_the_webhooks_job() -> None:
    from athena.video_jobs import DeliveryStats

    assert not DeliveryStats(webhook=9, reconciler=1).alert
    assert DeliveryStats(webhook=3, reconciler=3).alert
    assert not DeliveryStats(webhook=0, reconciler=2).alert  # too few to say
