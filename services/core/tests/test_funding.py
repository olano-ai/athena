# ruff: noqa: F811
"""A person's own Higgsfield plan as an explicit funding source, never switched silently (ADR-0028, 0047)."""

from __future__ import annotations

import io
import json
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from athena import funding
from athena import higgsfield_mcp as hf
from athena.api import routes_assets, routes_posts
from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import AppUser, UsageEvent, UserConnection
from athena.llm.providers import FakeProvider
from athena.secrets.crypto import new_master_key
from athena.tools.fetch import SafeFetcher
from tests.test_clients import _new, client  # noqa: F401  (fixture)
from tests.test_generation import SCENE, _body, critic, generation  # noqa: F401  (fixture)
from tests.test_higgsfield_mcp import FakeHiggsfield


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (800, 1000), (120, 60, 30)).save(buf, "PNG")
    return buf.getvalue()


class PlanServer(FakeHiggsfield):
    """The fake MCP server, plus the CDN the picture link points at."""

    def __init__(self) -> None:
        super().__init__()
        self.fail_tool = False
        self.fetched: list[str] = []

    def __call__(self, r: httpx.Request) -> httpx.Response:
        # The guarded fetcher dials the checked address and names the host in the Host header.
        host = r.headers.get("host", r.url.host)
        self.fetched.append(host)
        if host == "cdn.higgsfield.ai":
            return httpx.Response(200, content=_png(), headers={"content-type": "image/png"})
        if host == "redirect.higgsfield.ai":
            return httpx.Response(302, headers={"location": "https://10.0.0.5/secret.png"})
        if host == "big.higgsfield.ai":
            return httpx.Response(
                200, content=b"x" * (funding.MAX_IMAGE_BYTES + 1), headers={"content-type": "image/png"}
            )
        if self.fail_tool and str(r.url).split("?")[0] == "https://mcp.higgsfield.ai/mcp":
            msg = json.loads(r.content)
            if msg.get("method") == "tools/call":
                body = json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": msg["id"],
                        "result": {
                            "isError": True,
                            "content": [{"type": "text", "text": "Not enough credits."}],
                        },
                    }
                )
                return httpx.Response(
                    200,
                    text=f"event: message\ndata: {body}\n\n",
                    headers={"content-type": "text/event-stream"},
                )
        return super().__call__(r)


@pytest.fixture
def plan(  # type: ignore[type-arg]
    monkeypatch: pytest.MonkeyPatch, client: TestClient, generation: dict
) -> Iterator[PlanServer]:
    server = PlanServer()
    monkeypatch.setattr(hf, "transport", httpx.MockTransport(server))
    monkeypatch.setattr(
        funding,
        "fetcher",
        lambda: SafeFetcher(
            resolver=lambda h, p: ["10.0.0.5"] if h.startswith("10.") else ["93.184.216.34"],
            max_bytes=funding.MAX_IMAGE_BYTES,
            transport=httpx.MockTransport(server),
        ),
    )
    monkeypatch.setenv("ATHENA_SECRETS_KEY", new_master_key())
    get_settings.cache_clear()
    monkeypatch.setattr(routes_assets, "enqueue", routes_posts.enqueue)
    _forget_connections()
    yield server
    _forget_connections()


def _forget_connections() -> None:
    with get_sessionmaker().begin() as s:
        for row in s.scalars(select(UserConnection)):
            s.delete(row)


def _switch_on(monkeypatch: pytest.MonkeyPatch, **over: Any) -> None:
    real = hf.config()
    cfg = real.plan_generation.model_copy(update={"enabled": True, "image_tool": "generate_image", **over})
    monkeypatch.setattr(hf, "config", lambda: real.model_copy(update={"plan_generation": cfg}))


def _connect(client: TestClient) -> uuid.UUID:
    """The signed-in person has connected their own Higgsfield account (tokens sealed as in production)."""
    with get_sessionmaker().begin() as s:
        user = s.scalars(select(AppUser)).first()
        assert user is not None
        row = UserConnection(
            user_id=user.id, provider=hf.PROVIDER, status="pending", client_id="c", token_endpoint="https://t"
        )
        s.add(row)
        hf._store(row, {"access_token": "at-1", "refresh_token": "rt-1", "expires_in": 3600})  # pyright: ignore[reportPrivateUsage]
        return user.id


def _plan_post(client: TestClient, name: str, **over: object) -> tuple[str, Any]:
    k = _new(client, name)
    r = client.post(
        f"/api/clients/{k['id']}/posts",
        json=_body(funding_source="person_higgsfield", confirm_plan_spend=True, **over),
    )
    return k["id"], r


def test_it_is_switched_off_until_the_owner_names_the_tool(
    client: TestClient, generation: dict, plan: PlanServer
) -> None:
    assert hf.config().plan_generation.enabled is False
    _connect(client)
    mine = {o["source"]: o for o in client.get("/api/me/funding").json()["options"]}
    assert mine["agency"]["available"] is True
    assert (
        mine["person_higgsfield"]["available"] is False
        and "switched off" in mine["person_higgsfield"]["note"]
    )
    _cid, r = _plan_post(client, "Off Bakery")
    assert r.status_code == 409 and "switched off" in r.json()["detail"]
    assert plan.calls == []


def test_a_plan_needs_a_connection_and_the_persons_confirmation(
    client: TestClient, generation: dict, plan: PlanServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    _switch_on(monkeypatch)
    _cid, nope = _plan_post(client, "Unconnected Bakery")
    assert nope.status_code == 409 and "Connect your Higgsfield account" in nope.json()["detail"]
    _connect(client)
    k = _new(client, "Unconfirmed Bakery")
    unconfirmed = client.post(f"/api/clients/{k['id']}/posts", json=_body(funding_source="person_higgsfield"))
    assert (
        unconfirmed.status_code == 422 and "spend your own Higgsfield credits" in unconfirmed.json()["detail"]
    )
    template = client.post(
        f"/api/clients/{k['id']}/posts",
        json=_body(
            funding_source="person_higgsfield", confirm_plan_spend=True, preset_id="p", preset_use="x"
        ),
    )
    assert template.status_code == 422 and "agency" in template.json()["detail"]
    assert plan.calls == []


def test_a_picture_made_on_the_persons_plan_is_metered_in_calls_not_dollars(
    client: TestClient, generation: dict, plan: PlanServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    _switch_on(monkeypatch)
    _connect(client)
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    llm.replies = [json.dumps(SCENE), critic()]
    cid, r = _plan_post(client, "Plan Bakery")
    assert r.status_code == 202, r.text
    [item] = client.get(f"/api/posts/{r.json()['id']}").json()["items"]
    assert item["state"] == "ready" and item["qa"] is not None  # composited and checked like any plate
    assert item["generation"]["renderer"] == "higgsfield_mcp_plan@1" and item["generation"]["cost_usd"] == 0
    [(tool, args)] = [c for c in plan.calls if c[0] == "generate_image"]
    # Higgsfield's generate_image takes its arguments under `params`, with the model named (2026-11-13).
    params = args["params"]
    assert (
        tool == "generate_image"
        and params["model"] == "gpt_image_2_6"
        and "No text and no logos" in params["prompt"]
        and params["aspect_ratio"] == "4:5"
    )
    assert generation["google"].requests == [] and generation["openai"].requests == []  # no agency generation
    with get_sessionmaker()() as s:
        usage = s.scalars(select(UsageEvent).where(UsageEvent.workspace_id == uuid.UUID(cid))).all()
    mcp = [u for u in usage if u.provider == "higgsfield_mcp"]
    assert len(mcp) == 1 and mcp[0].funding_source == "person_higgsfield" and mcp[0].cost_usd_micros == 0
    assert not [u for u in usage if u.funding_source == "agency" and u.unit_type == "image"]


def test_a_failing_plan_stops_the_picture_and_only_a_person_can_move_it_to_the_agency(
    client: TestClient, generation: dict, plan: PlanServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    _switch_on(monkeypatch)
    _connect(client)
    plan.fail_tool = True
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    llm.replies = [json.dumps(SCENE), json.dumps(SCENE), critic()]
    _cid, r = _plan_post(client, "Failing Plan Bakery")
    pid = r.json()["id"]
    [item] = client.get(f"/api/posts/{pid}").json()["items"]
    assert item["state"] == "needs_attention"
    assert "Not enough credits" in item["error"] and "did not switch accounts" in item["error"]
    assert generation["google"].requests == [] and generation["openai"].requests == []  # no silent fallback
    url = f"/api/items/{item['id']}/funding"
    assert client.post(url, json={"confirm": False}).status_code == 422  # the price must be confirmed
    moved = client.post(url, json={"confirm": True})
    assert moved.status_code == 202, moved.text
    after = {i["id"]: i for i in client.get(f"/api/posts/{pid}").json()["items"]}
    new = after[moved.json()["work_item_id"]]
    assert (
        new["state"] == "ready" and new["version"] == 2 and new["generation"]["provider"] != "higgsfield_mcp"
    )
    assert (
        len(generation["google"].requests) + len(generation["openai"].requests) == 1
    )  # now, by their choice
    assert client.post(url, json={"confirm": True}).status_code == 409  # a finished picture cannot be moved


def test_a_run_is_capped_by_its_number_of_calls(
    client: TestClient, generation: dict, plan: PlanServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    _switch_on(monkeypatch, max_calls_per_run=0)
    _connect(client)
    llm: FakeProvider = generation["llm"]  # type: ignore[assignment]
    llm.replies = [json.dumps(SCENE), json.dumps(SCENE)]
    _cid, r = _plan_post(client, "Capped Bakery")
    [item] = client.get(f"/api/posts/{r.json()['id']}").json()["items"]
    assert item["state"] == "needs_attention" and "the most it may" in item["error"]
    assert [c for c in plan.calls if c[0] == "generate_image"] == []


def _links(monkeypatch: pytest.MonkeyPatch, *links: str) -> None:
    out = hf.ToolResult(text="done", links=list(links), is_error=False)
    monkeypatch.setattr(hf, "call", lambda *a, **k: out)


def test_picture_links_from_a_tool_go_through_the_guarded_fetcher(
    client: TestClient, plan: PlanServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    _switch_on(monkeypatch)
    uid = _connect(client)

    def run() -> bytes:
        with get_sessionmaker().begin() as s:
            return funding.generate_on_plan(s, uid, prompt="p", ratio="4:5", image_urls=[])

    # A link to a private address is skipped, not fetched; the next public one is used.
    _links(monkeypatch, "https://10.0.0.5/a.png", "https://cdn.higgsfield.ai/out/1.png")
    assert run().startswith(b"\x89PNG") and "10.0.0.5" not in plan.fetched
    # A redirect to a private host is refused, so there is no picture.
    plan.fetched.clear()
    _links(monkeypatch, "https://redirect.higgsfield.ai/x.png")
    with pytest.raises(funding.PlanFailed):
        run()
    assert "10.0.0.5" not in plan.fetched
    # A body over the cap stops while it is read.
    _links(monkeypatch, "https://big.higgsfield.ai/x.png")
    with pytest.raises(funding.PlanFailed, match="too large"):
        run()


def test_references_are_imported_first_and_a_job_is_waited_for(
    client: TestClient, plan: PlanServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real tool list (2026-11-13): reference pictures go in as media ids from media_import_url,
    and generate_image may answer with a job id whose picture jobs_wait returns later."""
    _switch_on(monkeypatch)
    uid = _connect(client)
    media, job = "11111111-2222-4333-8444-555555555555", "99999999-8888-4777-8666-555555555555"
    calls: list[tuple[str, dict[str, Any]]] = []
    answers = iter(
        [
            hf.ToolResult(text=f'{{"media_id": "{media}"}}', links=[], is_error=False),
            hf.ToolResult(text=f'{{"job_id": "{job}", "status": "queued"}}', links=[], is_error=False),
            hf.ToolResult(text='{"all_terminal": false}', links=[], is_error=False),
            hf.ToolResult(text="done", links=["https://cdn.higgsfield.ai/out/1.png"], is_error=False),
        ]
    )

    def fake_call(db: Any, user: Any, name: str, arguments: dict[str, Any], *, read_only: bool) -> Any:
        calls.append((name, arguments))
        return next(answers)

    monkeypatch.setattr(hf, "call", fake_call)
    with get_sessionmaker().begin() as s:
        png = funding.generate_on_plan(
            s, uid, prompt="p", ratio="4:5", image_urls=["https://cdn.example/photo.jpg"]
        )
    assert png.startswith(b"\x89PNG")
    assert [c[0] for c in calls] == ["media_import_url", "generate_image", "jobs_wait", "jobs_wait"]
    assert calls[0][1] == {"url": "https://cdn.example/photo.jpg", "type": "image"}
    assert calls[1][1]["params"]["medias"] == [{"value": media, "role": "image_references"}]
    assert calls[2][1]["jobs"] == [{"index": 0, "job_id": job}]
