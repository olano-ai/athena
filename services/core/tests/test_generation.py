# ruff: noqa: F811
"""Generated posts end to end (ADR-0012, ADR-0014, ADR-0044, ADR-0047): the compile call, routing under
the ceilings, metering with a funding source, the deterministic QA and the fix loop, through the API."""

import io
import json
import uuid
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from sqlalchemy import select

from athena.api import routes_posts
from athena.db.engine import get_sessionmaker
from athena.db.tables import Budget, UsageEvent, Workspace
from athena.llm.providers import PROVIDERS, FakeProvider, register_provider
from athena.metering.ledger import month_key
from athena.orchestration import runner
from athena.schemas.production import (
    BrandConstraints,
    BrandTokens,
    Defect,
    PaletteEntry,
    PromptSpec,
    QAReport,
    TextLayers,
)
from athena.steps.production import patch_spec
from athena.tools import image_gen
from tests.test_clients import _new, client  # noqa: F401  (fixture)
from tests.test_production import TEXT, _photo, _upload

SCENE = {
    "subject": "A tin of golden pineapple tarts on a wooden board",
    "scene": "A sunlit Tiong Bahru kitchen",
    "composition": "Subject in the upper two thirds, lower third plain",
    "lighting": "Soft window light",
    "style": "An editorial food photograph",
    "mood": "Warm",
    "avoid": ["plastic sheen"],
    "rationale": "Shows the product as it is.",
}

CRITIC_OK = {
    "scores": [
        {"criterion": c, "score": 4, "evidence": "Looks right."}
        for c in ("brand_adherence", "concept_fidelity", "ai_look", "pseudo_logo", "integration")
    ],
    "defects": [],
    "summary": "Ready to show.",
}


@pytest.fixture(autouse=True, scope="module")
def _one_browser() -> Iterator[None]:
    """One Chromium for every render in this module, instead of one per picture (CI time)."""
    from athena.renderers.compose import reuse_browser

    with reuse_browser():
        yield


def critic(**scores: int) -> str:
    body = json.loads(json.dumps(CRITIC_OK))
    for s in body["scores"]:
        s["score"] = scores.get(s["criterion"], s["score"])
    return json.dumps(body)


@pytest.fixture
def generation(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, object]]:
    """Run steps inline with the T2 model and both image transports faked, and both keys present."""

    def run_now(ids: Iterable[uuid.UUID]) -> None:
        for i in list(ids):
            run_now(runner.execute(i, worker_id="test").enqueue)

    monkeypatch.setattr(routes_posts, "enqueue", run_now)
    monkeypatch.setenv("ATHENA_OPENAI_API_KEY", "openai-test-key")
    monkeypatch.setenv("ATHENA_GOOGLE_AI_API_KEY", "google-test-key")
    saved, saved_images = dict(PROVIDERS), dict(image_gen.IMAGE_PROVIDERS)
    llm = FakeProvider([])
    for name in ("anthropic", "openai", "openai_codex", "google_ai"):
        register_provider(name, llm)
    google = image_gen.FakeImageProvider(colour="#b5452b", output_tokens=1120)
    openai = image_gen.FakeImageProvider(colour="#b5452b", output_tokens=823)
    image_gen.register_image_provider("google_ai", google)
    image_gen.register_image_provider("openai", openai)
    yield {"llm": llm, "google": google, "openai": openai}
    PROVIDERS.clear()
    PROVIDERS.update(saved)
    image_gen.IMAGE_PROVIDERS.clear()
    image_gen.IMAGE_PROVIDERS.update(saved_images)


def _body(**over: object) -> dict[str, object]:
    body: dict[str, object] = {
        "source": "generate",
        "ratios": ["4:5"],
        "family": "bottom-scrim",
        "text": TEXT.model_dump(),
        "idea": "Our pineapple tarts on the counter of our Tiong Bahru kitchen, morning light",
        "purpose": "final",
    }
    body.update(over)
    return body


def test_generation_info_depends_on_keys_and_ceilings(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:  # noqa: F811
    monkeypatch.delenv("ATHENA_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ATHENA_GOOGLE_AI_API_KEY", raising=False)
    info = client.get("/api/generation").json()
    assert info["available"] is False and "need a provider key" in info["note"]
    assert [m["label"] for m in info["models"]] == ["Nano Banana Pro", "GPT Image 2.5 Flare", "Nano Banana 2"]
    pro = info["models"][0]
    assert pro["draft_usd"] is None and 0.13 < pro["final_usd"] < 0.14  # above the draft ceiling, under final
    monkeypatch.setenv("ATHENA_OPENAI_API_KEY", "openai-test-key")
    info = client.get("/api/generation").json()
    assert info["available"] is True and 0.02 < info["draft_usd"] < 0.03 and 0.2 < info["final_usd"] < 0.3


def test_a_final_post_is_generated_metered_and_checked(client: TestClient, generation: dict) -> None:  # type: ignore[type-arg]  # noqa: F811
    k = _new(client, "Tart Studio")
    ref = _upload(client, k["id"], _photo())
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    llm.replies = [json.dumps(SCENE), critic()]
    r = client.post(
        f"/api/clients/{k['id']}/posts", json=_body(product_file_ids=[ref], offering="CNY Hamper")
    )
    assert r.status_code == 202, r.text
    p = client.get(f"/api/posts/{r.json()['id']}").json()
    assert p["state"] == "review" and p["source"] == "generate" and p["purpose"] == "final"
    [item] = p["items"]
    assert item["state"] == "ready" and item["plate_source"] == "generated" and item["url"], item
    assert (item["width"], item["height"]) == (1080, 1350)
    gen = item["generation"]
    assert (
        gen["model"] == "gemini-3-pro-image"
        and gen["renderer"] == "nano_banana@1.0"
        and gen["quality"] == "2K"
    )
    assert 0.13 < gen["cost_usd"] < 0.15 and gen["attempt"] == 0 and gen["skipped"] == []
    assert "golden pineapple tarts" in gen["prompt"] and "lower third" in gen["prompt"]
    assert (
        "the CNY tart tin" not in gen["prompt"]
    )  # the reference note comes from the upload, not the fixture
    # What the compile call saw: staff's idea plainly, the template's zone, the product photo mentioned.
    sent = llm.requests[0].messages[0].content
    assert "Idea from the agency: Our pineapple tarts" in sent and "lower third" in sent
    # The critic saw the finished post and the product photo, and is not from the generator's family.
    judged = llm.requests[1]
    assert len(judged.messages[0].images) == 2 and judged.model_id == "claude-sonnet-5-5"
    assert "senior designer" in judged.system and "pseudo_logo" in judged.system
    assert "1 photo(s) of the product are attached" in sent
    google: image_gen.FakeImageProvider = generation["google"]  # type: ignore[assignment]
    assert google.references == [1]
    checks = {c["name"]: c for c in item["qa"]["checks"]}
    assert (
        checks["technical"]["passed"] and checks["palette"]["advisory"]
    )  # no brand library: nothing to compare
    assert checks["composition"]["passed"] and item["qa"]["defects"] == []
    assert checks["vision_rubric"]["passed"] and checks["vision_rubric"]["score"] == 4.0
    # Metered once, on the agency's account, with the model call for the compile step beside it.
    with get_sessionmaker()() as s:
        ws = s.get_one(Workspace, uuid.UUID(k["id"]))
        events = list(s.scalars(select(UsageEvent).where(UsageEvent.workspace_id == ws.id)))
    kinds = sorted(e.endpoint for e in events)
    assert kinds == ["image/gemini-3-pro-image", "llm/claude-sonnet-5-5", "llm/claude-sonnet-5-5"]
    assert all(e.funding_source == "agency" for e in events)
    assert p["cost_usd"] == round(sum(e.cost_usd_micros for e in events) / 1e6, 4) > 0.13


def test_a_draft_skips_models_above_the_ceiling(client: TestClient, generation: dict) -> None:  # type: ignore[type-arg]  # noqa: F811
    k = _new(client, "Draft Bakery")
    generation["llm"].replies = [json.dumps(SCENE), critic()]  # type: ignore[attr-defined]
    r = client.post(f"/api/clients/{k['id']}/posts", json=_body(purpose="draft"))
    assert r.status_code == 202, r.text
    [item] = client.get(f"/api/posts/{r.json()['id']}").json()["items"]
    assert item["state"] == "ready"
    gen = item["generation"]
    assert gen["model"] == "gpt-image-2.5-flare" and gen["quality"] == "low" and gen["cost_usd"] < 0.07
    assert len(gen["skipped"]) == 1 and gen["skipped"][0].startswith("Nano Banana Pro: about US$0.13")


def test_a_busy_text_zone_runs_the_fix_loop_twice_then_needs_attention(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]
) -> None:
    def clutter(img: Image.Image) -> None:  # dense lines where the headline will go
        d = ImageDraw.Draw(img)
        w, h = img.size
        for y in range(int(h * 0.7), h, 48):  # a coarse checkerboard survives downscaling
            for x in range(0, w, 48):
                if (x // 48 + y // 48) % 2:
                    d.rectangle([x, y, x + 47, y + 47], fill="#ffffff")

    google: image_gen.FakeImageProvider = generation["google"]  # type: ignore[assignment]
    google.paint = clutter
    generation["openai"].paint = clutter  # type: ignore[attr-defined]
    k = _new(client, "Busy Bakery")
    generation["llm"].replies = [json.dumps(SCENE)]  # type: ignore[attr-defined]
    r = client.post(f"/api/clients/{k['id']}/posts", json=_body())
    assert r.status_code == 202, r.text
    p = client.get(f"/api/posts/{r.json()['id']}").json()
    [item] = p["items"]
    assert item["state"] == "needs_attention" and item["attempt"] == 2, (item["qa"], item["generation"])
    assert item["qa"]["attempt"] == 2 and item["qa"]["defects"][0]["code"] == "cluttered_safe_zone"
    gen = item["generation"]
    assert gen["attempt"] == 2 and len(gen["fix_notes"]) == 2
    assert gen["fix_notes"][0].startswith("Moved all detail out of the lower third")
    # The second retry switched to the alternate model (ADR-0014), and each call was metered.
    assert gen["model"] == "gpt-image-2.5-flare" and "completely plain" in gen["prompt"]
    assert len(google.requests) == 2 and len(generation["openai"].requests) == 1  # type: ignore[attr-defined]
    with get_sessionmaker()() as s:
        ws = s.get_one(Workspace, uuid.UUID(k["id"]))
        images = [
            e
            for e in s.scalars(select(UsageEvent).where(UsageEvent.workspace_id == ws.id))
            if e.unit_type == "image"
        ]
    assert len(images) == 3


def test_generation_needs_an_idea_a_key_and_budget(client: TestClient, generation: dict) -> None:  # type: ignore[type-arg]  # noqa: F811
    k = _new(client, "Careful Bakery")
    assert client.post(f"/api/clients/{k['id']}/posts", json=_body(idea="tarts")).status_code == 422
    r = client.post(f"/api/clients/{k['id']}/posts", json=_body(funding_source="client"))
    assert r.status_code == 422 and "not built yet" in r.json()["detail"]
    with get_sessionmaker().begin() as s:
        s.add(
            Budget(
                workspace_id=uuid.UUID(k["id"]),
                scope="workspace_month",
                period=month_key(datetime.now(UTC)),
                amount_usd_micros=100_000,  # ten cents: less than one final image's ceiling
            )
        )
    r = client.post(f"/api/clients/{k['id']}/posts", json=_body())
    assert r.status_code == 409 and "budget" in r.json()["detail"]
    assert generation["llm"].requests == []  # type: ignore[attr-defined]  # nothing ran, nothing was spent


def test_photo_posts_still_work_with_the_new_request_shape(client: TestClient, generation: dict) -> None:  # type: ignore[type-arg]  # noqa: F811
    k = _new(client, "Photo Bakery")
    fid = _upload(client, k["id"], _photo())
    r = client.post(
        f"/api/clients/{k['id']}/posts",
        json={"file_id": fid, "ratios": ["1:1"], "family": "framed", "text": TEXT.model_dump()},
    )
    assert r.status_code == 202, r.text
    p = client.get(f"/api/posts/{r.json()['id']}").json()
    item = p["items"][0]
    assert p["source"] == "photo" and item["plate_source"] == "uploaded" and item["state"] == "ready"
    # No image model; the only model call is the critic, which here could not run and says so.
    [req] = generation["llm"].requests  # type: ignore[attr-defined]
    assert "client's own photo" in req.system and "concept_fidelity" not in req.system
    vision = next(c for c in item["qa"]["checks"] if c["name"] == "vision_rubric")
    assert vision["advisory"] and vision["detail"].startswith("Not run")


def test_patch_spec_is_pure_and_explains_itself() -> None:
    spec = PromptSpec(
        media_source="generated",
        aspect_ratio="1:1",
        text_layers=TextLayers(headline="Hi"),
        template_family="bottom-scrim",
        template_version="1.0",
        brand=BrandTokens(),
        subject="tarts",
        style="editorial photo",
        safe_zones=["the lower third of the frame"],
        brand_constraints=BrandConstraints(
            palette=[PaletteEntry(hex="#b5452b", role="primary", name="terracotta")]
        ),
    )
    report = QAReport(
        passed=False,
        checks=[],
        defects=[
            Defect(code="off_palette", severity="major", evidence="ΔE 30", fix_hint="spec_patch"),
            Defect(code="cluttered_safe_zone", severity="major", evidence="busy", fix_hint="spec_patch"),
            Defect(
                code="ai_look", severity="minor", evidence="waxy", fix_hint="spec_patch"
            ),  # minor: ignored
        ],
    )
    patched = patch_spec(spec, report)
    assert patched.attempt == 1 and len(patched.fix_notes) == 2
    assert "terracotta #b5452b" in patched.style and "completely plain" in patched.composition
    assert "waxy skin" not in patched.avoid
    assert spec.attempt == 0 and spec.fix_notes == []  # the input is untouched


def test_flat_plate_has_no_clutter() -> None:
    from athena.qa.palette import palette_distance, zone_clutter

    buf = io.BytesIO()
    Image.new("RGB", (400, 500), "#2e6fd1").save(buf, "PNG")
    blue = buf.getvalue()
    far = palette_distance(blue, ["#b5452b", "#f6efe2"])
    assert far.delta_e is not None and far.delta_e > 24 and far.nearest[0][1] == "#b5452b"
    near = palette_distance(blue, ["#2e6fd1"])
    assert near.delta_e == 0.0
    clutter = zone_clutter(blue, "the lower third of the frame")
    assert clutter is not None and clutter.zone_edges < 5  # only the frame's border
    assert zone_clutter(blue, "somewhere odd") is None


def test_a_low_critic_score_runs_the_fix_loop_and_a_blocker_blocks(
    client: TestClient,
    generation: dict,  # type: ignore[type-arg]
) -> None:
    k = _new(client, "Critic Bakery")
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    llm.replies = [json.dumps(SCENE), critic(ai_look=2), critic()]
    r = client.post(f"/api/clients/{k['id']}/posts", json=_body())
    [item] = client.get(f"/api/posts/{r.json()['id']}").json()["items"]
    assert item["state"] == "ready" and item["attempt"] == 1, item["qa"]
    assert item["generation"]["fix_notes"] == ["Asked for a more natural, documentary look."]
    assert "documentary" in item["generation"]["prompt"]

    k2 = _new(client, "Blocked Bakery")
    unsafe = json.loads(critic())
    unsafe["defects"] = [{"code": "safety", "severity": "blocker", "evidence": "Shows a weapon."}]
    llm.replies = [json.dumps(SCENE), json.dumps(unsafe)]
    r = client.post(f"/api/clients/{k2['id']}/posts", json=_body())
    [item] = client.get(f"/api/posts/{r.json()['id']}").json()["items"]
    assert item["state"] == "blocked" and item["qa"]["defects"][0]["code"] == "safety"

    # ADR-0024: a safety finding is never minor, whatever the critic says; a person must look.
    k3 = _new(client, "Careful Bakery")
    child = json.loads(critic())
    child["defects"] = [{"code": "safety", "severity": "minor", "evidence": "A child holds the tart."}]
    llm.replies = [json.dumps(SCENE), json.dumps(child), json.dumps(SCENE), json.dumps(child)] * 2
    r = client.post(f"/api/clients/{k3['id']}/posts", json=_body())
    [item] = client.get(f"/api/posts/{r.json()['id']}").json()["items"]
    safety = [d for d in item["qa"]["defects"] if d["code"] == "safety"]
    assert item["state"] != "ready" and safety and safety[0]["severity"] == "major", item["state"]


def test_the_critic_is_never_the_generators_family(monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import date

    from athena.llm.routing import ModelRef, Route, Routing
    from athena.qa import critic as cr

    def ref(provider: str, family: str) -> ModelRef:
        return ModelRef(
            provider=provider, model_id=f"{provider}-v", family=family, usd_per_mtok_in=1,
            usd_per_mtok_out=1, checked=date(2026, 11, 7),
        )  # fmt: skip

    claude, gemini = ref("anthropic", "claude"), ref("google_ai", "gemini")
    monkeypatch.setattr(
        cr, "get_routing", lambda: Routing(tiers={"V": Route(primary=gemini, fallbacks=[claude])})
    )
    only = cr.critic_routing("gemini")
    assert only is not None and [m.family for m in only.tiers["V"].models] == ["claude"]
    assert cr.critic_routing("claude") is not None
    monkeypatch.setattr(cr, "get_routing", lambda: Routing(tiers={"V": Route(primary=gemini)}))
    assert cr.critic_routing("gemini") is None
    assert cr.family_of("google_ai", "gemini-3-pro-image") == "gemini"


def test_a_carousel_waits_for_frame_one_and_checks_the_set(
    client: TestClient,
    generation: dict,  # type: ignore[type-arg]
) -> None:
    k = _new(client, "Carousel Bakery")
    photo = _upload(client, k["id"], _photo())
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    # frame 1 is the client's photo (the critic runs on it); frames 2 and 3 compile, generate, critic.
    llm.replies = [critic(), json.dumps(SCENE), critic(), json.dumps(SCENE), critic()]
    frames = [
        {"source": "photo", "file_id": photo, "role": "cover", "text": {"headline": "Three new tarts"}},
        {
            "source": "generate",
            "idea": "The pistachio tart, cut open, on a marble counter",
            "role": "body",
            "text": {"headline": "Pistachio, rolled by hand"},
        },
        {
            "source": "generate",
            "idea": "A box of all three tarts with a ribbon, ready to give",
            "role": "cta",
            "text": {"headline": "Pre-order the box", "cta": "Order now"},
        },
    ]
    body = _body(ratios=["4:5"], frames=frames, text={"headline": "Three new tarts"})
    r = client.post(f"/api/clients/{k['id']}/posts", json=body)
    assert r.status_code == 202, r.text
    p = client.get(f"/api/posts/{r.json()['id']}").json()
    assert p["state"] == "review" and p["format"] == "carousel" and p["frame_count"] == 3
    assert [i["frame_index"] for i in p["items"]] == [0, 1, 2]
    assert [i["state"] for i in p["items"]] == ["ready", "ready", "ready"], p["items"]
    assert [i["plate_source"] for i in p["items"]] == ["uploaded", "generated", "generated"]
    # Frames 2 and 3 took frame 1's picture as a continuity reference, and the same look.
    google: image_gen.FakeImageProvider = generation["google"]  # type: ignore[assignment]
    assert google.references == [1, 1]
    assert "frame 1 of this carousel" in p["items"][1]["generation"]["prompt"]
    [s] = p["sets"]
    assert s["ratio"] == "4:5" and s["item_ids"] == [i["id"] for i in p["items"]]
    checks = {c["name"]: c for c in s["continuity"]}
    assert checks["all_frames"]["passed"] and checks["copy_flow"]["passed"], checks
    assert "continuity" in checks


def test_carousel_rules(client: TestClient, generation: dict) -> None:  # type: ignore[type-arg]
    k = _new(client, "Rules Bakery")
    photo = _upload(client, k["id"], _photo())
    frame = {"source": "photo", "file_id": photo, "text": {"headline": "One"}}
    r = client.post(f"/api/clients/{k['id']}/posts", json=_body(ratios=["9:16"], frames=[frame, frame]))
    assert r.status_code == 422 and "1:1" in r.json()["detail"]
    r = client.post(f"/api/clients/{k['id']}/posts", json=_body(ratios=["1:1"], frames=[frame]))
    assert r.status_code == 422 and "2 to 10" in r.json()["detail"]
    bad = {"source": "generate", "idea": "x", "text": {"headline": "Two"}}
    r = client.post(f"/api/clients/{k['id']}/posts", json=_body(ratios=["1:1"], frames=[frame, bad]))
    assert r.status_code == 422 and "(frame 2)" in r.json()["detail"]


def test_edit_with_ai_text_then_image_then_restore(
    client: TestClient,
    generation: dict,  # type: ignore[type-arg]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from athena.api import routes_assets

    monkeypatch.setattr(routes_assets, "enqueue", routes_posts.enqueue)
    k = _new(client, "Edit Bakery")
    fid = _upload(client, k["id"], _photo())
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    llm.replies = [critic()]  # the first post's critic
    r = client.post(
        f"/api/clients/{k['id']}/posts",
        json={"file_id": fid, "ratios": ["4:5"], "family": "bottom-scrim", "text": TEXT.model_dump()},
    )
    post = r.json()["id"]
    [first] = client.get(f"/api/posts/{post}").json()["items"]
    assert first["version"] == 1 and first["state"] == "ready"

    # 1. A text change: no generation, a new version on the same picture.
    plan = {"kind": "text_layout", "headline": "Tarts for the new year", "summary": "New headline."}
    llm.replies = [json.dumps(plan)]
    prop = client.post(
        f"/api/items/{first['id']}/edit/propose", json={"message": "Say tarts for the new year"}
    )
    assert prop.status_code == 200, prop.text
    assert prop.json()["cost_usd"] == 0 and prop.json()["plan"]["kind"] == "text_layout"
    llm.replies = [critic()]
    r = client.post(f"/api/items/{first['id']}/edit/apply", json=prop.json()["plan"])
    assert r.status_code == 202, r.text
    [second] = client.get(f"/api/posts/{post}").json()["items"]
    assert second["version"] == 2 and second["previous_id"] == first["id"] and second["state"] == "ready"
    assert second["headline"] == "Tarts for the new year" and second["plate_source"] == "derived"
    assert first["previous_url"] is None and second["previous_url"]  # ADR-0054: compare with v1
    assert second["previous_url"].split("?")[0] == first["url"].split("?")[0]
    assert second["change"] == "New headline."  # the edit's own summary
    google: image_gen.FakeImageProvider = generation["google"]  # type: ignore[assignment]
    assert google.requests == []  # nothing generated

    # 2. An image edit: metered, the current picture is the base reference.
    plan = {"kind": "edit_image", "instruction": "Warmer morning light", "summary": "Warmer light."}
    llm.replies = [json.dumps(plan)]
    prop = client.post(
        f"/api/items/{second['id']}/edit/propose", json={"message": "Make the light warmer"}
    ).json()
    assert 0.13 < prop["cost_usd"] < 0.14
    llm.replies = [critic()]
    r = client.post(f"/api/items/{second['id']}/edit/apply", json=prop["plan"])
    assert r.status_code == 202, r.text
    [third] = client.get(f"/api/posts/{post}").json()["items"]
    assert third["version"] == 3 and third["plate_source"] == "generated" and third["state"] == "ready", third
    assert (
        google.references == [1] and "image 1 is the picture to change" in google.requests[0].prompt.lower()
    )
    assert "Warmer morning light" in google.requests[0].prompt
    assert third["change"] == "Warmer morning light"
    # The current picture goes in as image 1: the picture under the text (cream with the striped
    # subject), not the finished post, so the template lays the text on the edited picture afresh.
    with Image.open(io.BytesIO(google.reference_images[0])) as ref:
        w, h = ref.size
        rgb = ref.convert("RGB")
        bottom = rgb.getpixel((w // 6, h - 5))
    assert abs(w / h - 4 / 5) < 0.02, (w, h)
    assert isinstance(bottom, tuple) and all(
        abs(a - b) < 25 for a, b in zip(bottom, (0xE9, 0xD8, 0xB8), strict=True)
    )
    assert third["headline"] == "Tarts for the new year"  # the text change is kept

    # 3. Back to the previous version: free, its picture and text re-laid out.
    llm.replies = [critic()]
    r = client.post(f"/api/items/{third['id']}/restore")
    assert r.status_code == 202, r.text
    [fourth] = client.get(f"/api/posts/{post}").json()["items"]
    assert fourth["version"] == 4 and fourth["plate_source"] == "derived" and len(google.requests) == 1
    assert (
        client.post(f"/api/items/{first['id']}/restore").status_code == 409
    )  # the first has nothing before it


def test_a_photo_of_people_needs_their_consent_before_ai_uses_it(
    client: TestClient, generation: dict
) -> None:  # type: ignore[type-arg]  # noqa: F811
    """ADR-0024: a client photo that shows people goes to a generator only with their consent."""
    k = _new(client, "Crew Bakery")
    ref = _upload(client, k["id"], _photo())
    client.patch(f"/api/files/{ref}", json={"shows_people": True})
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    llm.replies = [json.dumps(SCENE), critic()]
    r = client.post(
        f"/api/clients/{k['id']}/posts", json=_body(product_file_ids=[ref], offering="CNY Hamper")
    )
    [item] = client.get(f"/api/posts/{r.json()['id']}").json()["items"]
    assert item["state"] == "needs_attention" and llm.requests == []  # stopped before any model call
    assert "consent" in item["error"] and "tarts.jpg" in item["error"]


def test_a_generated_picture_can_be_made_again_as_a_new_version(
    client: TestClient,
    generation: dict,  # type: ignore[type-arg]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regenerate: a fresh picture from the post's idea (not an edit of the old one), metered, with
    the text kept; the client's own photo has nothing to regenerate."""
    from athena.api import routes_assets

    monkeypatch.setattr(routes_assets, "enqueue", routes_posts.enqueue)
    k = _new(client, "Again Bakery")
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    google: image_gen.FakeImageProvider = generation["google"]  # type: ignore[assignment]
    llm.replies = [json.dumps(SCENE), critic()]
    post = client.post(f"/api/clients/{k['id']}/posts", json=_body()).json()["id"]
    [first] = client.get(f"/api/posts/{post}").json()["items"]
    assert first["state"] == "ready" and first["can_regenerate"], first
    # ADR-0067: the picture's own steps, each finished, with what generating it cost.
    steps = {x["step"]: x for x in first["steps"]}
    assert {"spec.compile", "image.generate", "qa.check"} <= set(steps), steps
    assert all(x["status"] == "succeeded" and x["started_at"] for x in steps.values())
    assert steps["image.generate"]["cost_usd"] > 0
    made = len(google.requests)

    llm.replies = [json.dumps(SCENE), critic()]
    r = client.post(f"/api/items/{first['id']}/regenerate")
    assert r.status_code == 202, r.text
    [second] = client.get(f"/api/posts/{post}").json()["items"]
    assert second["version"] == 2 and second["previous_id"] == first["id"] and second["state"] == "ready"
    assert second["plate_source"] == "generated" and second["headline"] == first["headline"]
    assert second["change"] == "Made again" and second["previous_url"]
    assert len(google.requests) == made + 1 and google.references[-1] == 0  # fresh, not an edit

    fid = _upload(client, k["id"], _photo())
    llm.replies = [critic()]
    photo_post = client.post(
        f"/api/clients/{k['id']}/posts",
        json={"file_id": fid, "ratios": ["4:5"], "family": "bottom-scrim", "text": TEXT.model_dump()},
    ).json()["id"]
    [own] = client.get(f"/api/posts/{photo_post}").json()["items"]
    assert not own["can_regenerate"]
    refused = client.post(f"/api/items/{own['id']}/regenerate")
    assert refused.status_code == 409 and "client's own photo" in refused.json()["detail"]
