# ruff: noqa: F811
"""Higgsfield presets and batches as routes behind the adapter (ADR-0048)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import select

from athena import preset_routes
from athena.api import routes_assets, routes_posts, routes_presets
from athena.config import find_upwards, get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import UsageEvent
from athena.llm.providers import FakeProvider
from athena.preset_routes import PresetConfig, RouteUnavailable, resolve
from athena.schemas.production import PresetBlock
from athena.steps import preset as _preset_steps  # noqa: F401  (registers preset.batch)
from athena.tools import higgsfield_preset as hp
from tests.test_clients import _new, client  # noqa: F401  (fixture)
from tests.test_generation import critic, generation  # noqa: F401  (fixture)
from tests.test_production import TEXT, _photo, _upload


def cfg(**over: object) -> PresetConfig:
    raw = yaml.safe_load(find_upwards("config/preset_routes.yaml").read_text())
    raw.update(
        enabled=True,
        presets=[
            {"id": "p-shot", "label": "Product on marble", "uses": ["product_shot"]},
            {"id": "p-ugc", "label": "UGC creator", "uses": ["ugc_style"], "ai_persona": True},
        ],
    )
    raw.update(over)
    return PresetConfig.model_validate(raw)


# --- the router: only listed uses, only by name, never a default --------------------------------


def test_the_shipped_config_is_switched_off() -> None:
    assert preset_routes.preset_config().enabled is False
    with pytest.raises(RouteUnavailable, match="switched off"):
        resolve("preset", "product_shot", preset_id="p-shot", key_available=True)


def test_presets_and_batches_resolve_only_for_listed_uses_with_a_key() -> None:
    c = cfg()
    ok = resolve("preset", "product_shot", preset_id="p-shot", key_available=True, config=c)
    assert ok.kind == "preset" and ok.family == "marketing_studio_image" and ok.preset is not None
    assert resolve("batch", "more_options", key_available=True, config=c).family == "ads_studio"
    with pytest.raises(RouteUnavailable, match="not allowed"):
        resolve("preset", "ugc_style", preset_id="p-shot", key_available=True, config=c)
    with pytest.raises(RouteUnavailable, match="not on the list"):
        resolve("preset", "product_shot", preset_id="nope", key_available=True, config=c)
    with pytest.raises(RouteUnavailable, match="not something a batch"):
        resolve("batch", "hero_shot", key_available=True, config=c)
    with pytest.raises(RouteUnavailable, match="need a Higgsfield key"):
        resolve("preset", "product_shot", preset_id="p-shot", key_available=False, config=c)
    with pytest.raises(RouteUnavailable):  # no preset named: no preset route, never a default
        resolve("preset", "product_shot", key_available=True, config=c)


def test_request_bodies_carry_athenas_own_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preset_routes, "preset_config", lambda: cfg())
    block = PresetBlock(preset_id="p-shot", use="product_shot", ratio="4:5")
    body = preset_routes.render_preset(
        block, prompt="Tarts on marble", image_urls=["https://a", "https://b", "https://c"]
    )
    assert body == {
        "prompt": "Tarts on marble",
        "preset_id": "p-shot",
        "enhance_prompt": True,
        "images": ["https://a", "https://b"],  # one or two images, product first
        "aspect_ratio": "4:5",
    }
    from athena.schemas.production import BrandTokens

    brief = preset_routes.ads_brief(
        idea="Hamper for CNY",
        headline="Rolled by hand",
        brand=BrandTokens(),
        brand_name="Kampong Crumb",
        audience="Families",
        offering="CNY hamper",
    )
    assert "Brand: Kampong Crumb" in brief and "Brand colours:" in brief and "Do not draw logos" in brief
    sent = preset_routes.render_batch(brief, count=20, image_urls=[])
    assert sent["num_concepts"] == 8  # at most eight candidates per request


def test_an_ai_persona_never_speaks_as_a_customer() -> None:
    assert preset_routes.is_testimonial("“Best tarts ever”")
    assert preset_routes.is_testimonial("I love these tarts")
    assert not preset_routes.is_testimonial("Pineapple tarts, rolled by hand since 1987")


# --- through the API ---------------------------------------------------------------------------


@pytest.fixture
def presets(
    monkeypatch: pytest.MonkeyPatch, client: TestClient, generation: dict, tmp_path: Path
) -> Iterator[hp.FakePresetProvider]:  # type: ignore[type-arg]
    raw = yaml.safe_load(find_upwards("config/preset_routes.yaml").read_text())
    raw.update(enabled=True, presets=[p.model_dump() for p in cfg().presets])
    path = tmp_path / "preset_routes.yaml"
    path.write_text(yaml.safe_dump(raw))
    monkeypatch.setenv("ATHENA_PRESET_CONFIG", str(path))
    preset_routes.preset_config.cache_clear()
    monkeypatch.setattr(routes_presets, "enqueue", routes_posts.enqueue)
    monkeypatch.setattr(routes_assets, "enqueue", routes_posts.enqueue)
    monkeypatch.setenv("ATHENA_HIGGSFIELD_API_KEY", "kid:ksecret")
    get_settings.cache_clear()
    fake = hp.FakePresetProvider()
    monkeypatch.setitem(hp.PRESET_PROVIDERS, "higgsfield", fake)
    yield fake
    preset_routes.preset_config.cache_clear()


def _post(client: TestClient, name: str, **extra: object) -> tuple[dict, object]:  # type: ignore[type-arg]
    k = _new(client, name)
    r = client.post(
        f"/api/clients/{k['id']}/posts",
        json={
            "source": "generate",
            "idea": "Pineapple tarts on a marble counter, soft morning light",
            "ratios": ["4:5"],
            "family": "bottom-scrim",
            "text": TEXT.model_dump(),
            **extra,
        },
    )
    return k, r


def test_a_template_makes_an_ordinary_plate_that_is_composited_checked_and_metered(
    client: TestClient, generation: dict, presets: hp.FakePresetProvider
) -> None:
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    llm.replies = [critic()]
    info = client.get("/api/presets").json()
    assert info["available"] is True and [p["id"] for p in info["presets"]] == ["p-shot", "p-ugc"]
    k, r = _post(client, "Template Bakery", preset_id="p-shot", preset_use="product_shot")
    assert r.status_code == 202, r.text  # type: ignore[attr-defined]
    [item] = client.get(f"/api/posts/{r.json()['id']}").json()["items"]  # type: ignore[attr-defined]
    assert item["state"] == "ready" and item["qa"] is not None  # QA ran on the preset output
    assert item["preset_label"] == "Product on marble" and item["ai_persona"] is False
    assert item["generation"]["renderer"] == f"higgsfield_preset@{preset_routes.preset_config().version}"
    [(endpoint, sent)] = presets.requests
    assert endpoint == "marketing-studio/image" and sent["preset_id"] == "p-shot"
    assert "No text and no logos" in sent["prompt"] and sent["enhance_prompt"] is True
    with get_sessionmaker()() as s:
        usage = s.scalars(
            select(UsageEvent).where(
                UsageEvent.provider == "higgsfield", UsageEvent.endpoint == "image/marketing-studio/image"
            )
        ).all()
    assert [u.cost_usd_micros for u in usage][-1:] == [200_000]  # Higgsfield's own estimate
    assert k["id"]


def test_an_avatar_template_is_labelled_and_refuses_testimonial_text(
    client: TestClient, generation: dict, presets: hp.FakePresetProvider
) -> None:
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    llm.replies = [critic()]
    _k, r = _post(client, "Persona Bakery", preset_id="p-ugc", preset_use="ugc_style")
    [item] = client.get(f"/api/posts/{r.json()['id']}").json()["items"]  # type: ignore[attr-defined]
    assert item["state"] == "ready" and item["ai_persona"] is True  # "AI persona" on the Gate card
    quote = {**TEXT.model_dump(), "headline": "“Best tarts I have ever had”"}
    before = len(presets.requests)
    _k, r2 = _post(client, "Quote Bakery", preset_id="p-ugc", preset_use="ugc_style", text=quote)
    [stopped] = client.get(f"/api/posts/{r2.json()['id']}").json()["items"]  # type: ignore[attr-defined]
    assert stopped["state"] == "needs_attention" and "testimonial" in stopped["error"]
    assert len(presets.requests) == before  # nothing was made or spent


def test_an_unavailable_route_is_refused_before_anything_is_queued(
    client: TestClient, generation: dict, presets: hp.FakePresetProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    _k, wrong_use = _post(client, "Wrong Use Bakery", preset_id="p-shot", preset_use="ugc_style")
    assert wrong_use.status_code == 409 and "not allowed" in wrong_use.json()["detail"]  # type: ignore[attr-defined]
    _k, unlisted = _post(client, "Unlisted Bakery", preset_id="zzz", preset_use="product_shot")
    assert unlisted.status_code == 409  # type: ignore[attr-defined]
    monkeypatch.delenv("ATHENA_HIGGSFIELD_API_KEY", raising=False)
    _k, nokey = _post(client, "No Key Bakery", preset_id="p-shot", preset_use="product_shot")
    assert nokey.status_code == 409 and "Higgsfield key" in nokey.json()["detail"]  # type: ignore[attr-defined]
    assert presets.requests == []


def test_a_batch_gives_candidates_and_choosing_one_makes_an_ordinary_new_version(
    client: TestClient, generation: dict, presets: hp.FakePresetProvider
) -> None:
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    llm.replies = [critic(), critic()]
    k = _new(client, "Batch Bakery")
    fid = _upload(client, k["id"], _photo())
    pid = client.post(
        f"/api/clients/{k['id']}/posts",
        json={"file_id": fid, "ratios": ["4:5"], "family": "bottom-scrim", "text": TEXT.model_dump()},
    ).json()["id"]
    [item] = client.get(f"/api/posts/{pid}").json()["items"]
    priced = client.post(f"/api/items/{item['id']}/batch/price", json={"count": 3}).json()
    assert priced == {"usd": 0.6, "count": 3, "priced_by": "Higgsfield"} and presets.requests == []
    r = client.post(f"/api/items/{item['id']}/batch", json={"count": 3})
    assert r.status_code == 202, r.text
    [batch] = client.get(f"/api/items/{item['id']}/batches").json()
    assert batch["state"] == "ready" and len(batch["candidates"]) == 3 and batch["cost_usd"] == 0.6
    assert [s["step"] for s in batch["steps"]] == ["preset.batch"]
    [(endpoint, sent)] = presets.requests
    assert endpoint == "higgsfield/ads-studio/v1.0" and sent["num_concepts"] == 3
    assert "Brand: Batch Bakery" in sent["brief"]  # Athena's own brand input, not Higgsfield's brand kit
    chosen = client.post(f"/api/items/{item['id']}/batch/{batch['id']}/pick", json={"index": 1})
    assert chosen.status_code == 202, chosen.text
    after = {i["id"]: i for i in client.get(f"/api/posts/{pid}").json()["items"]}
    new = after[chosen.json()["work_item_id"]]
    assert new["state"] == "ready" and new["version"] == 2 and new["qa"] is not None  # composited and checked
    assert client.post(
        f"/api/items/{item['id']}/batch/{batch['id']}/pick", json={"index": 9}
    ).status_code in (404, 422)
    # A refused batch is charged nothing and says so.
    presets.refuse = True
    client.post(f"/api/items/{new['id']}/batch", json={"count": 2})
    stopped = client.get(f"/api/items/{new['id']}/batches").json()[-1]
    assert stopped["state"] == "needs_attention" and "Nothing was charged" in stopped["error"]
