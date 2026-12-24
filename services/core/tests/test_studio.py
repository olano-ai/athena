"""Pictures and videos outside a post, and where their spend goes (ADR-0058)."""

import io
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select, text

from athena.db.engine import get_engine, get_sessionmaker
from athena.db.tables import Campaign, UsageEvent
from athena.tools import image_gen, video_gen
from tests.test_clients import _new, client  # noqa: F401  (fixture)


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, object]]:
    monkeypatch.setenv("ATHENA_OPENAI_API_KEY", "openai-test-key")
    monkeypatch.setenv("ATHENA_GOOGLE_AI_API_KEY", "google-test-key")
    monkeypatch.setenv("ATHENA_PUBLIC_URL", "https://athena.example")
    from athena.config import get_settings

    get_settings.cache_clear()
    saved = dict(image_gen.IMAGE_PROVIDERS)
    google = image_gen.FakeImageProvider(colour="#3a6b35", output_tokens=1120)
    openai = image_gen.FakeImageProvider(colour="#3a6b35", output_tokens=823)
    image_gen.register_image_provider("google_ai", google)
    image_gen.register_image_provider("openai", openai)
    video = video_gen.FakeVideoProvider(checks_until_done=2)
    monkeypatch.setitem(video_gen.VIDEO_PROVIDERS, "higgsfield", video)
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM app_setting; DELETE FROM model_routing_version"))
    yield {"google": google, "openai": openai, "video": video}
    image_gen.IMAGE_PROVIDERS.clear()
    image_gen.IMAGE_PROVIDERS.update(saved)
    get_settings.cache_clear()
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM app_setting"))


def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 64), (220, 180, 120)).save(out, "PNG")
    return out.getvalue()


def _usage(job_id: str) -> UsageEvent:
    with get_sessionmaker()() as s:
        return s.scalars(select(UsageEvent).where(UsageEvent.idempotency_key == f"studio:{job_id}")).one()


def test_a_picture_for_the_agency_needs_no_client_and_shows_in_spend(
    client: TestClient,  # noqa: F811
    fakes: dict[str, object],
) -> None:
    ref = client.post("/api/assistant/attachments", files={"file": ("box.png", _png(), "image/png")}).json()
    r = client.post(
        "/api/studio/images",
        json={
            "prompt": "A croissant on a marble counter, morning light",
            "ratio": "4:5",
            "reference_ids": [ref["id"]],
        },
    )
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["status"] == "done" and job["attributed_to"] == "the agency" and job["cost_usd"] > 0
    assert job["result"]["kind"] == "image" and job["result"]["url"]
    google: image_gen.FakeImageProvider = fakes["google"]  # type: ignore[assignment]
    assert google.references == [1]  # the attached picture went to the model as a reference
    assert "No text, lettering or logos" in google.requests[0].prompt
    usage = _usage(job["id"])
    assert usage.workspace_id is None and usage.campaign_id is None and usage.endpoint.startswith("image/")
    spend = client.get("/api/spend").json()
    assert spend["agency"]["spent_usd"] >= job["cost_usd"]
    assert any(line["name"] == "Image generation" for line in spend["agency"]["by_kind"])
    assert spend["all_usd"] >= spend["total_usd"] + job["cost_usd"] - 1e-6


def test_spend_can_be_attributed_to_a_client_and_campaign(
    client: TestClient,  # noqa: F811
    fakes: dict[str, object],
) -> None:
    k = _new(client, "Studio Bakery")
    photo = client.post(
        f"/api/clients/{k['id']}/files",
        files={"file": ("pastry.png", _png(), "image/png")},
        data={"purpose": "media", "rights_attested": "true"},
    ).json()
    with get_sessionmaker().begin() as s:
        camp = Campaign(workspace_id=uuid.UUID(k["id"]), name="CNY", status="briefed", created_by="t")
        s.add(camp)
        s.flush()
        camp_id = str(camp.id)
    job = client.post(
        "/api/studio/images",
        json={"prompt": "Our pastry in a CNY hamper", "campaign_id": camp_id, "reference_ids": [photo["id"]]},
    ).json()
    assert job["attributed_to"] == "Studio Bakery, CNY" and job["client_id"] == k["id"]
    usage = _usage(job["id"])
    assert str(usage.workspace_id) == k["id"] and str(usage.campaign_id) == camp_id
    spend = client.get("/api/spend").json()
    mine = next(c for c in spend["clients"] if c["id"] == k["id"])
    assert mine["spent_usd"] >= job["cost_usd"]
    other = _new(client, "Other Bakery")
    wrong = client.post(
        "/api/studio/images", json={"prompt": "x y z", "client_id": other["id"], "campaign_id": camp_id}
    )
    assert wrong.status_code == 422 and "another client" in wrong.text


def test_the_agency_cap_stops_spend_and_says_which_limit(
    client: TestClient,  # noqa: F811
    fakes: dict[str, object],
) -> None:
    spend = client.put("/api/spend/agency-cap", json={"amount_usd": 0.0001}).json()
    assert spend["cap_usd"] == 0.0001
    r = client.post("/api/studio/images", json={"prompt": "A test picture please"})
    assert r.status_code == 409 and "agency's own spending cap" in r.json()["detail"]
    k = _new(client, "Capped Bakery")
    # Client work is checked against the agency's cap too, and the message names the cap, not the client.
    r = client.post("/api/studio/images", json={"prompt": "A test picture please", "client_id": k["id"]})
    assert r.status_code == 409 and "agency's own spending cap" in r.json()["detail"]
    assert client.put("/api/spend/agency-cap", json={"amount_usd": None}).json()["cap_usd"] is None
    assert client.post("/api/studio/images", json={"prompt": "A test picture please"}).status_code == 201


def test_a_video_starts_from_a_picture_and_is_collected_when_ready(
    client: TestClient,  # noqa: F811
    fakes: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ATHENA_HIGGSFIELD_API_KEY", "id:secret")
    picture = client.post("/api/studio/images", json={"prompt": "A croissant, close up"}).json()
    started = client.post(
        "/api/studio/videos",
        json={"image_id": picture["result"]["id"], "prompt": "Steam rises, slow push in", "duration": 5},
    )
    assert started.status_code == 202, started.text
    job = started.json()
    assert job["status"] == "running" and job["poll_seconds"] and job["estimate_usd"] > 0
    video: video_gen.FakeVideoProvider = fakes["video"]  # type: ignore[assignment]
    endpoint, body = video.requests[0]
    assert body["image_url"].startswith("https://") and body["duration"] == 5
    assert endpoint == "kling-video/v2.5-turbo/standard/image-to-video"  # the draft model
    assert client.get(f"/api/studio/jobs/{job['id']}").json()["status"] == "running"
    done = client.get(f"/api/studio/jobs/{job['id']}").json()
    assert (
        done["status"] == "done"
        and done["result"]["kind"] == "video"
        and done["cost_usd"] == done["estimate_usd"]
    )
    assert _usage(job["id"]).unit_type == "video" and done["cost_usd"] == 0.75  # Higgsfield's price
    assert "sound" not in body and video.estimates == [(endpoint, body)]  # the draft model has no sound
    priced = client.post(
        "/api/studio/videos/price",
        json={"image_id": picture["result"]["id"], "prompt": "Steam rises", "duration": 10, "sound": True},
    ).json()
    assert priced["usd"] == 1.5 and priced["priced_by"] == "Higgsfield" and priced["duration"] == 10
    final = client.post(
        "/api/studio/videos/price",
        json={
            "image_id": picture["result"]["id"],
            "prompt": "Steam rises",
            "duration": 10,
            "sound": True,
            "quality": "final",
        },
    ).json()
    assert final["label"] == "Kling 2.6 Pro" and final["usd"] == 3.0  # sound is priced where it exists
    video.fail_estimate = True
    unpriced = client.post(
        "/api/studio/videos", json={"image_id": picture["result"]["id"], "prompt": "Steam rises"}
    )
    assert unpriced.status_code == 424 and "could not price" in unpriced.json()["detail"]
    assert len(video.requests) == 1  # nothing was sent to make a clip
    video.fail_estimate = False
    assert (
        client.post(
            "/api/studio/videos", json={"image_id": str(uuid.uuid4()), "prompt": "nothing to start from"}
        ).status_code
        == 422
    )


def test_the_assistant_can_offer_pictures_videos_and_reference_photos() -> None:
    from athena.assistant import loop
    from athena.schemas.assistant import Proposal

    for action in ("generate_image", "generate_video"):
        assert action in loop.ACTIONS
        Proposal(action=action, summary="x")  # type: ignore[arg-type]
    assert "reference_file_ids" in loop.ACTIONS["make_posts"]


def test_the_assistant_asks_higgsfield_for_a_videos_price(
    client: TestClient,  # noqa: F811
    fakes: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json

    from athena.assistant import loop
    from athena.config import get_settings
    from athena.db.tables import AppUser, AssistantAttachment

    picture = client.post("/api/studio/images", json={"prompt": "A croissant, close up"}).json()
    tenant = uuid.UUID(get_settings().tenant_id)
    with get_sessionmaker()() as s:
        owner = s.get_one(AssistantAttachment, uuid.UUID(picture["result"]["id"])).user_id
        user = s.get_one(AppUser, owner)
        args = {"image_id": picture["result"]["id"], "prompt": "Steam rises", "duration": 15}
        price = json.loads(loop.run_tool(s, "price_video", args, tenant, user))
        assert price == {
            "model": "Kling 2.5 Turbo Standard",  # the draft model
            "duration": 10,  # the nearest length it takes (5 or 10 s)
            "sound": False,
            "usd": 1.5,
            "priced_by": "Higgsfield",
        }
        with pytest.raises(loop.ToolError, match="one of your pictures"):
            loop.run_tool(s, "price_video", {"image_id": str(uuid.uuid4()), "prompt": "x y z"}, tenant, user)
