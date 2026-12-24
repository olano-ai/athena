"""Provenance by role (ADR-0033): what each view may see, decided on the server."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from athena.api.views import scrub_post_set, view_for
from athena.llm.providers import FakeProvider
from athena.schemas.api import GenerationDetail, PostItem, PostSet
from tests.test_clients import _new, client  # noqa: F401  (fixture)
from tests.test_generation import SCENE, _body, critic, generation  # noqa: F401  (fixture)


def _set() -> PostSet:
    g = GenerationDetail(
        provider="google_ai",
        model="image-model",
        renderer="nano_banana@1.0",
        quality="2K",
        cost_usd=0.134,
        duration_ms=900,
        attempt=1,
        prompt="A raw prompt",
        skipped=["too dear"],
        fix_notes=["Kept the lower third plain."],
    )
    return PostSet(
        id="p",
        headline="Tarts",
        family="bottom-scrim",
        created_at=datetime(2026, 11, 7, tzinfo=UTC),
        client_id="c",
        state="review",
        cost_usd=0.2,
        items=[PostItem(id="i", ratio="4:5", state="ready", generation=g)],
    )


def test_roles_get_their_default_view_and_can_only_narrow_it() -> None:
    assert view_for("admin", None) == "advanced" and view_for("admin", "staff") == "staff"
    assert view_for("producer", None) == "staff" and view_for("producer", "advanced") == "advanced"
    assert view_for("approver", "client") == "client" and view_for("producer", "nonsense") == "staff"
    assert view_for("client", "advanced") == "client"  # a client reviewer can never widen it
    assert view_for("someone", None) == "client"  # unknown roles get the narrowest view


def test_each_view_strips_what_it_may_not_see() -> None:
    advanced = scrub_post_set(_set(), "advanced").items[0].generation
    assert advanced is not None and advanced.prompt == "A raw prompt" and advanced.model == "image-model"
    staff = scrub_post_set(_set(), "staff")
    g = staff.items[0].generation
    assert g is not None and g.cost_usd == 0.134 and g.fix_notes == ["Kept the lower third plain."]
    assert (g.provider, g.model, g.renderer, g.prompt, g.skipped) == (None, None, None, None, [])
    assert staff.cost_usd == 0.2
    client_view = scrub_post_set(_set(), "client")
    assert client_view.items[0].generation is None and client_view.cost_usd == 0.0
    assert _set().items[0].generation.prompt == "A raw prompt"  # type: ignore[union-attr]  # not mutated


def test_the_api_serves_the_view_the_request_asks_for(client: TestClient, generation: dict) -> None:  # type: ignore[type-arg]  # noqa: F811
    k = _new(client, "View Bakery")
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    llm.replies = [json.dumps(SCENE), critic()]
    post = client.post(f"/api/clients/{k['id']}/posts", json=_body()).json()["id"]
    full = client.get(f"/api/posts/{post}").json()["items"][0]["generation"]
    assert full["prompt"] and full["model"]  # the test admin: Advanced by default
    staff = client.get(f"/api/posts/{post}", headers={"X-Athena-View": "staff"}).json()["items"][0][
        "generation"
    ]
    assert staff["prompt"] is None and staff["model"] is None and staff["cost_usd"] > 0
    seen = client.get(f"/api/clients/{k['id']}/posts", headers={"X-Athena-View": "client"}).json()[0]
    assert seen["items"][0]["generation"] is None and seen["cost_usd"] == 0
    assert client.get("/api/auth/me", headers={"X-Athena-View": "staff"}).json()["view"] == "staff"
