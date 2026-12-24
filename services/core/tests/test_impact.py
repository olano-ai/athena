"""Change propagation after a brand library change (ADR-0031)."""

from __future__ import annotations

import copy
import json
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from athena.api import routes_brand, routes_impact, routes_posts
from athena.db.engine import get_sessionmaker
from athena.db.tables import Artifact
from athena.impact import causes_for, impact_rules
from athena.llm.providers import FakeProvider
from athena.schemas.production import BrandConstraints, BrandTokens, PaletteEntry, PromptSpec, TextLayers
from athena.tools import image_gen
from tests.test_clients import _new, client  # noqa: F401  (fixture)
from tests.test_generation import SCENE, _body, critic, generation  # noqa: F401  (fixture)
from tests.test_production import TEXT, _photo, _upload

LIBRARY: dict[str, Any] = {
    "brand_kit": {
        "colours": [
            {"hex": "#b5452b", "role": "primary"},
            {"hex": "#f4e9d8", "role": "background"},
            {"hex": "#2b2b2b", "role": "text"},
        ],
        "fonts": [{"family": "Lora", "role": "heading"}, {"family": "Inter", "role": "body"}],
        "visual_style": "Warm, natural light on wood.",
    },
    "company": {"name": "Impact Bakery", "description": "A bakery in Tiong Bahru."},
    "offerings": [],
}


def _spec(media: str, palette: list[str], heading: str = "Lora") -> PromptSpec:
    return PromptSpec(
        media_source=media,  # type: ignore[arg-type]
        aspect_ratio="4:5",
        text_layers=TextLayers(headline="Tarts"),
        template_family="bottom-scrim",
        template_version="1.0",
        brand=BrandTokens(heading_font=heading),
        brand_constraints=BrandConstraints(palette=[PaletteEntry(hex=h, role="primary") for h in palette])
        if media == "generated"
        else None,
    )


def test_rules_compare_field_by_field() -> None:
    rules = impact_rules().rules
    now = BrandTokens(heading_font="Lora")
    palette = BrandConstraints(palette=[PaletteEntry(hex=h, role="x") for h in ("#111111", "#222222")])
    gen = _spec("generated", ["#222222", "#111111"])
    assert causes_for(gen, gen, now, palette, rules) == []  # a reordered palette changes nothing
    changed = BrandConstraints(palette=[PaletteEntry(hex="#333333", role="x")])
    assert [r.key for r in causes_for(gen, gen, now, changed, rules)] == ["palette"]
    photo = _spec("supplied", [])
    assert causes_for(photo, None, now, changed, rules) == []  # the client's own photo is never regenerated
    keys = [r.key for r in causes_for(photo, None, BrandTokens(heading_font="Fraunces"), changed, rules)]
    assert keys == ["brand_look"]  # a font change is a free re-layout
    assert {r.key: r.action for r in rules} == {
        "brand_look": "relayout",
        "palette": "regenerate",
        "visual_style": "regenerate",
    }


def _decisions(client_id: str) -> list[dict[str, Any]]:
    """This client's decisions, oldest first (the test database holds other runs' rows too)."""
    with get_sessionmaker()() as s:
        rows = s.scalars(
            select(Artifact)
            .where(Artifact.kind == "ImpactDecision", Artifact.workspace_id == uuid.UUID(client_id))
            .order_by(Artifact.created_at, Artifact.version)
        )
        return [a.body for a in rows]


def test_a_library_change_relays_out_for_free_and_marks_paid_work(
    client: TestClient,  # noqa: F811
    generation: dict,  # type: ignore[type-arg]  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(routes_brand, "enqueue", routes_posts.enqueue)
    monkeypatch.setattr(routes_impact, "enqueue", routes_posts.enqueue)
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    google: image_gen.FakeImageProvider = generation["google"]  # type: ignore[assignment]
    k = _new(client, "Impact Bakery")
    url = f"/api/clients/{k['id']}/brand-library"
    lib = copy.deepcopy(LIBRARY)
    assert client.put(url, json={"library": lib}).json()["relaid_out"] == 0

    llm.replies = [critic()]
    fid = _upload(client, k["id"], _photo())
    photo_post = client.post(
        f"/api/clients/{k['id']}/posts",
        json={"file_id": fid, "ratios": ["4:5"], "family": "bottom-scrim", "text": TEXT.model_dump()},
    ).json()["id"]
    llm.replies = [json.dumps(SCENE), critic()]
    gen_post = client.post(f"/api/clients/{k['id']}/posts", json=_body()).json()["id"]
    assert client.get(f"/api/posts/{gen_post}").json()["items"][0]["state"] == "ready"
    assert client.get(f"/api/clients/{k['id']}/out-of-date").json()["items"] == []
    made = len(google.requests)

    # 1. A heading font change: both pictures are re-laid out at once, nothing is generated.
    lib["brand_kit"]["fonts"][0]["family"] = "Fraunces"
    llm.replies = [critic(), critic()]
    saved = client.put(url, json={"library": lib}).json()
    assert saved["relaid_out"] == 2 and saved["version"] == 2
    for post in (photo_post, gen_post):
        [item] = client.get(f"/api/posts/{post}").json()["items"]
        assert item["version"] == 2 and item["plate_source"] == "derived" and item["out_of_date"] == []
    assert len(google.requests) == made
    assert client.get(f"/api/clients/{k['id']}/out-of-date").json()["items"] == []

    # 2. A brand colour change: re-laid out for free, and the generated picture is marked with a cost.
    lib["brand_kit"]["colours"].append({"hex": "#7a8b3c", "role": "accent"})
    llm.replies = [critic(), critic()]
    assert client.put(url, json={"library": lib}).json()["relaid_out"] == 2
    view = client.get(f"/api/clients/{k['id']}/out-of-date").json()
    [stale] = view["items"]
    [gen_item] = client.get(f"/api/posts/{gen_post}").json()["items"]
    assert stale["work_item_id"] == gen_item["id"] and stale["post_set_id"] == gen_post
    assert [c["key"] for c in stale["causes"]] == ["palette"]  # traced through the re-laid-out plate
    assert gen_item["out_of_date"] == ["Brand colours changed"]
    assert 0.13 < view["total_usd"] < 0.15 and view["by_funding"] == {"agency": view["total_usd"]}
    assert view["groups"] == [
        {"key": "palette", "label": "Brand colours changed", "count": 1, "cost_usd": stale["cost_usd"]}
    ]
    assert client.get(f"/api/posts/{photo_post}").json()["items"][0]["out_of_date"] == []

    # 3. Regenerate all: refused unless the person confirmed the current total; then a new version.
    regen = f"/api/clients/{k['id']}/out-of-date/regenerate"
    assert client.post(regen, json={"confirm_total_usd": 0}).status_code == 409
    assert len(google.requests) == made and _decisions(k["id"]) == []  # no paid work without a confirmation
    llm.replies = [json.dumps(SCENE), critic()]
    r = client.post(regen, json={"confirm_total_usd": view["total_usd"]})
    assert r.status_code == 202, r.text
    assert r.json()["queued"] == 1 and len(google.requests) == made + 1
    [newest] = client.get(f"/api/posts/{gen_post}").json()["items"]
    assert newest["version"] == 4 and newest["plate_source"] == "generated" and newest["state"] == "ready"
    assert newest["out_of_date"] == []
    [decision] = _decisions(k["id"])
    assert decision["action"] == "regenerate" and decision["all"] is True
    assert decision["work_item_ids"] == [gen_item["id"]] and decision["library_version"] == 3

    # 4. Keep as is: recorded with a reason, and the badge clears until the library changes again.
    lib["brand_kit"]["visual_style"] = "Bright and minimal."
    assert client.put(url, json={"library": lib}).json()["relaid_out"] == 0
    [stale] = client.get(f"/api/clients/{k['id']}/out-of-date").json()["items"]
    assert [c["key"] for c in stale["causes"]] == ["visual_style"]
    keep = f"/api/clients/{k['id']}/out-of-date/keep"
    assert (
        client.post(keep, json={"work_item_ids": [stale["work_item_id"]], "reason": "x"}).status_code == 422
    )
    out = client.post(keep, json={"work_item_ids": [stale["work_item_id"]], "reason": "Client likes it"})
    assert out.status_code == 200 and out.json()["items"] == [] and out.json()["kept"] == 1
    assert _decisions(k["id"])[-1]["reason"] == "Client likes it"
    assert client.post(regen, json={"confirm_total_usd": 0}).status_code == 409  # nothing left to do

    # 5. Auto mode (ADR-0034) regenerates out-of-date pictures by itself, within the budgets.
    from athena.automode import POLICY, sweep

    client.patch(f"/api/clients/{k['id']}", json={"auto_regenerate": True})
    lib["brand_kit"]["visual_style"] = "Moody and dark."
    client.put(url, json={"library": lib})
    assert client.get(f"/api/clients/{k['id']}/out-of-date").json()["items"]
    llm.replies = [json.dumps(SCENE), critic()]
    with get_sessionmaker()() as db:
        out = sweep(db)
    routes_posts.enqueue(out.step_runs)
    assert "Impact Bakery: 1 out-of-date picture(s) regenerated" in out.done
    assert client.get(f"/api/clients/{k['id']}/out-of-date").json()["items"] == []
    assert _decisions(k["id"])[-1]["by"] == POLICY and _decisions(k["id"])[-1]["action"] == "regenerate"
    assert len(google.requests) == made + 2
