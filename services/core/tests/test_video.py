"""Video (ADR-0008): image to video through Higgsfield, behind a key, metered and budget-checked."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from athena.api import routes_posts, routes_video
from athena.db.engine import get_sessionmaker
from athena.db.tables import UsageEvent
from athena.llm.adapters import _Http  # pyright: ignore[reportPrivateUsage]
from athena.llm.providers import FakeProvider, ProviderFault
from athena.steps import video as _video_steps  # noqa: F401  (registers video.submit and video.store)
from athena.tools import video_gen
from athena.video_jobs import reconcile
from tests.test_clients import _new, client  # noqa: F401  (fixture)
from tests.test_generation import critic, generation  # noqa: F401  (fixture)
from tests.test_production import TEXT, _photo, _upload


def test_request_bodies_follow_each_model() -> None:
    cfg = video_gen.video_config()
    std, pro = cfg.model("higgsfield/kling-3.0-std"), cfg.model("higgsfield/kling-2.6-pro")
    body = video_gen.render_higgsfield(
        std, prompt="Steam rises", image_url="https://x/a.png", duration=7, ratio="9:16"
    )
    # The nearest length offered, and sound sent explicitly (off unless asked: it changes the price).
    assert body == {"prompt": "Steam rises", "image_url": "https://x/a.png", "duration": 5, "sound": "off"}
    pro_body = video_gen.render_higgsfield(
        pro, prompt="p", image_url="u", duration=9, ratio="9:16", sound=True
    )
    assert pro_body["duration"] == 10 and pro_body["aspect_ratio"] == "9:16" and pro_body["sound"] == "on"
    assert (
        video_gen.render_higgsfield(pro, prompt="p", image_url="u", duration=5, ratio="4:5").get(
            "aspect_ratio"
        )
        is None
    )


def test_prices_come_from_higgsfields_estimate_not_from_athena(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATHENA_HIGGSFIELD_API_KEY", "kid:ksecret")
    assert "usd_per_second" not in video_gen.VideoModel.model_fields  # no price table of ours
    seen: list[httpx.Request] = []
    answer = {"usd": "0.84"}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=answer)

    provider = video_gen.HiggsfieldVideoProvider(
        http=_Http("Higgsfield", transport=httpx.MockTransport(handler))
    )
    body = {"prompt": "p", "image_url": "https://x/a.png", "duration": 10, "sound": "off"}
    assert provider.estimate("kling-video/v3.0/pro/image-to-video", body) == 840_000
    req = seen[0]
    assert req.method == "POST"
    assert req.url == "https://api.higgsfield.ai/estimate/kling-video/v3.0/pro/image-to-video"
    assert req.headers["authorization"] == "Key kid:ksecret" and json.loads(req.content) == body
    answer["usd"] = "not a price"
    with pytest.raises(ProviderFault, match="not a price"):
        provider.estimate("kling-video/v3.0/pro/image-to-video", body)


def test_the_transport_submits_polls_and_downloads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATHENA_HIGGSFIELD_API_KEY", "kid:ksecret")
    seen: list[httpx.Request] = []
    polls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "status": "queued",
                    "request_id": "r1",
                    "status_url": "https://api.higgsfield.ai/requests/r1/status",
                },
            )
        if request.url.path.endswith("/status"):
            polls["n"] += 1
            if polls["n"] < 2:
                return httpx.Response(200, json={"status": "in_progress", "request_id": "r1"})
            return httpx.Response(
                200,
                json={
                    "status": "completed",
                    "request_id": "r1",
                    "video": {"url": "https://cdn.example/out.mp4"},
                },
            )
        return httpx.Response(200, content=b"mp4-bytes")

    transport = httpx.MockTransport(handler)
    provider = video_gen.HiggsfieldVideoProvider(
        http=_Http("Higgsfield", transport=transport), transport=transport, sleep=lambda _s: None
    )
    out = provider.generate(
        "kling-video/v3.0/std/image-to-video", {"prompt": "p", "image_url": "u", "duration": 5}, "idem-1"
    )
    assert out.request_id == "r1" and out.data == b"mp4-bytes"
    post = seen[0]
    assert post.url == "https://api.higgsfield.ai/kling-video/v3.0/std/image-to-video"
    assert post.headers["authorization"] == "Key kid:ksecret" and post.headers["idempotency-key"] == "idem-1"
    assert json.loads(post.content) == {"prompt": "p", "image_url": "u", "duration": 5}
    assert polls["n"] == 2


def test_a_finished_picture_becomes_a_metered_clip(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(routes_video, "enqueue", routes_posts.enqueue)
    fake = video_gen.FakeVideoProvider()
    monkeypatch.setitem(video_gen.VIDEO_PROVIDERS, "higgsfield", fake)
    k = _new(client, "Video Bakery")
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    llm.replies = [critic()]
    fid = _upload(client, k["id"], _photo())
    post = client.post(
        f"/api/clients/{k['id']}/posts",
        json={"file_id": fid, "ratios": ["9:16"], "family": "bottom-scrim", "text": TEXT.model_dump()},
    ).json()["id"]
    [item] = client.get(f"/api/posts/{post}").json()["items"]
    body = {"motion": "Steam rises from the pastry, slow push in", "duration": 5}
    monkeypatch.delenv("ATHENA_HIGGSFIELD_API_KEY", raising=False)
    assert client.get("/api/video").json()["available"] is False
    assert client.post(f"/api/items/{item['id']}/video", json=body).status_code == 409  # no key, no video
    monkeypatch.setenv("ATHENA_HIGGSFIELD_API_KEY", "kid:ksecret")
    assert client.get("/api/video").json()["available"] is True
    # ADR-0024: a photo of people is animated only with their consent on record.
    assert client.patch(f"/api/files/{fid}", json={"shows_people": True}).json()["people_consent"] is False
    refused = client.post(f"/api/items/{item['id']}/video", json=body)
    assert refused.status_code == 409 and "consent" in refused.json()["detail"]
    assert client.patch(f"/api/files/{fid}", json={"people_consent": True}).json()["people_consent"] is True
    fake.checks_until_done = 2
    r = client.post(f"/api/items/{item['id']}/video", json=body)
    assert r.status_code == 202, r.text
    clip = r.json()
    assert clip["state"] == "rendering" and clip["url"] is None  # submitted; no worker waits for it
    # ADR-0008: the reconciler looks once a minute; the first look finds it still rendering.
    with get_sessionmaker()() as s:
        assert reconcile(s) == []
    with get_sessionmaker()() as s:
        routes_posts.enqueue(reconcile(s))  # done: video.store downloads, meters and stores it
    [now] = client.get(f"/api/posts/{post}").json()["items"][0]["videos"]
    assert now["state"] == "ready" and now["url"] and now["duration"] == 5
    endpoint, sent = fake.requests[0]
    cfg = video_gen.video_config()
    assert endpoint == cfg.model(cfg.draft).endpoint  # the draft model by default
    assert fake.estimates == [(endpoint, sent)]  # priced by Higgsfield with the very body it was sent
    assert sent["prompt"].startswith("Steam rises") and sent["image_url"].startswith(("http", "/api/blob"))
    [again] = client.get(f"/api/posts/{post}").json()["items"]  # the clip is listed on its picture
    assert [v["id"] for v in again["videos"]] == [clip["id"]]
    with get_sessionmaker()() as s:
        usage = s.scalars(
            select(UsageEvent).where(
                UsageEvent.workspace_id == uuid.UUID(k["id"]), UsageEvent.provider == "higgsfield"
            )
        ).all()
    assert len(usage) == 1 and usage[0].units == 5 and usage[0].cost_usd_micros == 750_000
    # The price shown before making a clip is Higgsfield's, for the same request (sound doubles it here).
    price = client.post(f"/api/items/{item['id']}/video/price", json={"duration": 10}).json()
    assert price == {
        "label": video_gen.video_config().model(video_gen.video_config().draft).label,  # draft by default
        "duration": 10,
        "sound": False,
        "usd": 1.5,
        "priced_by": "Higgsfield",
    }
    loud = client.post(
        f"/api/items/{item['id']}/video/price", json={"duration": 5, "sound": True, "purpose": "final"}
    ).json()  # the final model takes sound
    assert loud["usd"] == 1.5 and fake.estimates[-1][1]["sound"] == "on"
    # When Higgsfield cannot price a clip, nothing is sent and nothing is spent.
    fake.fail_estimate = True
    assert client.post(f"/api/items/{item['id']}/video/price", json={}).status_code == 424
    unpriced = client.post(f"/api/items/{item['id']}/video", json=body).json()
    assert unpriced["state"] == "needs_attention" and len(fake.requests) == 1
    fake.fail_estimate = False
    # A failing provider leaves the clip needing attention, with the reason, not the post.
    fake.fail = True
    failed = client.post(f"/api/items/{item['id']}/video", json=body).json()
    assert failed["state"] == "needs_attention"
    # A clip the provider gives up on, and one that takes too long, need attention with the reason.
    fake.fail = False
    late = client.post(f"/api/items/{item['id']}/video", json=body).json()
    gave_up = client.post(f"/api/items/{item['id']}/video", json=body).json()
    monkeypatch.setattr(
        fake,
        "check",
        lambda url, **_kw: (
            video_gen.VideoStatus("failed", reason="Higgsfield could not make this video (nsfw)")
            if url.endswith(str(len(fake.requests)))
            else video_gen.VideoStatus("running")
        ),
    )
    with get_sessionmaker()() as s:
        reconcile(s, now=datetime.now(UTC) + timedelta(minutes=45))
    clips = {c["id"]: c for c in client.get(f"/api/posts/{post}").json()["items"][0]["videos"]}
    assert clips[gave_up["id"]]["state"] == "needs_attention" and "nsfw" in clips[gave_up["id"]]["error"]
    assert (
        clips[late["id"]]["state"] == "needs_attention"
        and "longer than 30 minutes" in clips[late["id"]]["error"]
    )
    assert clips[failed["id"]]["error"]  # the submit step's own error


def test_consent_for_people_survives_a_re_layout_of_the_picture(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR-0024: a later version starts from a derived plate with no Upload row; consent still applies."""
    from athena.api import routes_assets

    monkeypatch.setattr(routes_video, "enqueue", routes_posts.enqueue)
    monkeypatch.setattr(routes_assets, "enqueue", routes_posts.enqueue)
    monkeypatch.setenv("ATHENA_HIGGSFIELD_API_KEY", "kid:ksecret")
    monkeypatch.setitem(video_gen.VIDEO_PROVIDERS, "higgsfield", video_gen.FakeVideoProvider())
    k = _new(client, "Consent Bakery")
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    llm.replies = [critic()]
    fid = _upload(client, k["id"], _photo())
    assert client.patch(f"/api/files/{fid}", json={"shows_people": True}).json()["people_consent"] is False
    post = client.post(  # posting the photo as it is is allowed without consent
        f"/api/clients/{k['id']}/posts",
        json={"file_id": fid, "ratios": ["9:16"], "family": "bottom-scrim", "text": TEXT.model_dump()},
    ).json()["id"]
    [first] = client.get(f"/api/posts/{post}").json()["items"]
    body = {"motion": "A slow push in", "duration": 5}
    assert client.post(f"/api/items/{first['id']}/video", json=body).status_code == 409
    llm.replies = [critic()]
    plan = {"kind": "text_layout", "headline": "New words", "summary": "New headline."}
    assert client.post(f"/api/items/{first['id']}/edit/apply", json=plan).status_code == 202
    [second] = client.get(f"/api/posts/{post}").json()["items"]
    assert second["plate_source"] == "derived" and second["id"] != first["id"]
    refused = client.post(f"/api/items/{second['id']}/video", json=body)
    assert refused.status_code == 409 and "consent" in refused.json()["detail"]
    assert client.patch(f"/api/files/{fid}", json={"people_consent": True}).status_code == 200
    assert client.post(f"/api/items/{second['id']}/video", json=body).status_code == 202
