"""The assistant reaches all of Athena's API (ADR-0079): reads as the signed-in person, changes as
proposals, secrets typed on the card and never seen by a model, and nothing new left out unnoticed."""

from __future__ import annotations

import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from athena.api.app import app
from athena.assistant import api_access
from athena.assistant.api_access import ASK
from athena.llm.providers import FakeProvider
from athena.tools import dataforseo
from tests.test_assistant import _reply, _tool, model  # noqa: F401  (fixture)
from tests.test_clients import _new, client  # noqa: F401  (fixture)
from tests.test_dataforseo import _recorded


def _chat(http: TestClient, message: str, autonomy: str = "manual") -> dict:  # type: ignore[type-arg]
    r = http.post(
        "/api/assistant/chat", json={"message": message, "context": {"path": "/"}, "autonomy": autonomy}
    )
    assert r.status_code == 200, r.text
    return r.json()["messages"][-1]


def _proposal(method: str, path: str, body: dict | None = None) -> str:  # type: ignore[type-arg]
    return json.dumps(
        {
            "kind": "proposal",
            "reply": "Shall I?",
            "proposal": {
                "action": "api_call",
                "summary": f"{method} {path}",
                "args": {"method": method, "path": path, "body": body or {}},
            },
        }
    )


def test_api_read_runs_as_the_signed_in_person_and_hides_secrets(
    client: TestClient,  # noqa: F811
    model: FakeProvider,  # noqa: F811
) -> None:
    k = _new(client, "Reader Bakery")
    model.replies = [
        _tool("api_read", path="/api/settings/providers"),
        _tool("api_read", path=f"/api/clients/{k['id']}/layout-kit"),
        _tool("api_read", path="/api/auth/me"),
        _tool("api_read", path="/api/nothing/here"),
        _reply("Done."),
    ]
    a = _chat(client, "What is set up?")
    assert [t["ok"] for t in a["tools"]] == [True, True, False, False]
    providers = model.requests[1].messages[0].content
    assert "<untrusted_data" in providers and '"provider": "dataforseo"' in providers
    assert "not available to the assistant" in a["tools"][2]["summary"]  # signing in is the person's
    assert "There is no GET /api/nothing/here" in a["tools"][3]["summary"]
    # The whole API list reaches the model, generated from the app itself.
    system = model.requests[0].system
    assert "PUT /api/settings/providers/{provider}/key" in system and "/api/auth/" not in system


def test_api_read_keeps_the_persons_permissions(client: TestClient) -> None:  # noqa: F811
    with pytest.raises(api_access.ApiAccessError, match="401"):
        api_access.read("/api/settings/providers", "not-a-session")
    with pytest.raises(api_access.ApiAccessError, match="file"):
        api_access.read("/api/spend/report.csv", "x")


def test_api_call_is_checked_secrets_are_asked_for_on_the_card_and_auto_mode_is_careful(
    client: TestClient,  # noqa: F811
    model: FakeProvider,  # noqa: F811
) -> None:
    model.replies = [
        _proposal("PUT", "/api/settings/providers/dataforseo/key", {"value": "me@x.sg:hunter2"}),
        _proposal("POST", "/api/not/real"),
        _proposal("PUT", "/api/settings/providers/dataforseo/key", {"value": ASK}),
    ]
    a = _chat(client, "Set up DataForSEO", autonomy="auto")
    p = a["proposal"]
    assert p["action"] == "api_call" and p["args"]["ask"] == ["value"] and p["args"]["body"]["value"] == ASK
    assert a["auto_apply"] is False  # keys always wait for Apply
    retries = [r.messages[0].content for r in model.requests[1:]]
    assert "Leave 'value' as" in retries[0] and "There is no POST /api/not/real" in retries[1]
    assert all(
        "hunter2" not in r.messages[0].content for r in model.requests[2:]
    )  # the model's guess is gone

    model.replies = [_proposal("POST", "/api/suggestions/dismiss", {"key": "brand_library"})]
    assert _chat(client, "Hide that suggestion", autonomy="auto")["auto_apply"] is True  # harmless and free
    model.replies = [_proposal("DELETE", "/api/campaigns/123")]
    assert _chat(client, "Delete it", autonomy="auto")["auto_apply"] is False


def test_api_describe_shows_the_body_and_the_secret_fields() -> None:
    d = json.loads(api_access.describe("PUT", "/api/clients/abc/budget"))
    assert d["endpoint"] == "PUT /api/clients/{client_id}/budget" and "month" in d["body"]["properties"]
    key = json.loads(api_access.describe("PUT", "/api/settings/providers/{provider}/key"))
    assert ASK in key["secret_fields"]


def test_scrub_removes_secrets_at_any_depth() -> None:
    out = api_access.scrub({"id": 1, "key": "ak_live", "items": [{"secret": "whsec", "name": "hook"}]})
    assert out == {"id": 1, "items": [{"name": "hook"}]}


def test_every_endpoint_is_reachable_from_the_chat_or_excluded_with_a_reason() -> None:
    """ADR-0079: a new endpoint is in the assistant's list unless EXCLUDED says why it is not."""
    listed = {(e.method, e.path) for e in api_access.catalogue()}
    for path, ops in app.openapi()["paths"].items():
        for method in ops:
            if api_access.excluded(path):
                continue
            assert (method.upper(), path) in listed, f"{method.upper()} {path} is not reachable from the chat"
    for prefix, why in api_access.EXCLUDED.items():
        assert why.strip(), f"{prefix} needs a reason"


def test_every_secret_field_is_known_so_it_never_reaches_a_model() -> None:
    """A request field that looks like a secret must be asked for on the card (SECRET_INPUTS), and a
    response field that returns one must be scrubbed (SECRET_RESPONSES), or this test fails."""
    spec = app.openapi()
    schemas = spec["components"]["schemas"]
    looks = re.compile(r"^(token|password|secret|api_key|value)$")
    known_in = {(m, p): set(f) for (m, p), f in api_access.SECRET_INPUTS.items()}
    for path, ops in spec["paths"].items():
        if api_access.excluded(path):
            continue
        for method, op in ops.items():
            ref = (
                (op.get("requestBody") or {}).get("content", {}).get("application/json", {}).get("schema", {})
            )
            name = str(ref.get("$ref", "")).rsplit("/", 1)[-1]
            for field in schemas.get(name, {}).get("properties") or {}:
                if looks.match(field) and name not in {"Fact", "Sourced", "SuggestedField"}:
                    assert field in known_in.get((method.upper(), path), set()), (
                        f"{method.upper()} {path} takes '{field}': add it to SECRET_INPUTS"
                    )
    for (method, path), fields in api_access.SECRET_RESPONSES.items():
        assert api_access.find(method, path.replace("{", "x").replace("}", "")) or (method, path) in {
            (e.method, e.path) for e in api_access.catalogue()
        }, f"{method} {path} is not an endpoint any more"
        assert set(fields) <= api_access.SECRET_OUTPUTS


def test_dataforseo_tools_are_metered_and_say_how_to_set_them_up(
    client: TestClient,  # noqa: F811
    model: FakeProvider,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from athena.db.engine import get_sessionmaker
    from athena.db.tables import UsageEvent

    model.replies = [_tool("google_trends", keywords=["pineapple tarts"]), _reply("Done.")]
    a = _chat(client, "How is interest in pineapple tarts moving?")
    assert a["tools"][0]["ok"] is False and "DataForSEO is not set up" in a["tools"][0]["summary"]

    real = dataforseo.DataForSEOClient

    def fake() -> dataforseo.DataForSEOClient:
        return real(transport=_recorded([]), credentials="a:b")

    monkeypatch.setattr(dataforseo, "DataForSEOClient", fake)
    with get_sessionmaker()() as s:
        before = s.query(UsageEvent).filter(UsageEvent.endpoint == "google_trends").count()
    model.replies = [
        _tool("google_trends", keywords=["pineapple tarts", "pineapple tarts singapore"]),
        _tool("search_demand", seed="pineapple tarts"),
        _tool("google_results", query="pineapple tarts singapore"),
        _reply("Done."),
    ]
    a = _chat(client, "Research pineapple tarts")
    assert all(t["ok"] for t in a["tools"]), a["tools"]
    trends = model.requests[-3].messages[0].content
    assert "<untrusted_data" in trends and "Busiest week starting" in trends
    with get_sessionmaker()() as s:
        assert s.query(UsageEvent).filter(UsageEvent.endpoint == "google_trends").count() == before + 1


def test_the_api_read_transport_is_not_the_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """In-process: api_read never leaves the server (no URL, no network), whatever path it is given."""
    monkeypatch.setattr(httpx, "Client", None)  # any real HTTP client use would fail here
    with pytest.raises(api_access.ApiAccessError):
        api_access.read("https://evil.example/api/x", "x")
