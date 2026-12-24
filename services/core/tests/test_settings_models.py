"""Model choice per task type (ADR-0053)."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from athena.api.app import create_app
from athena.config import get_settings
from athena.db.engine import get_engine
from athena.llm.routing import RoutingError, get_routing, models_file
from athena.secrets import providers as creds
from tests.conftest import ADMIN, PASSWORD


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    for p in creds.provider_catalogue().values():
        if p.env:
            monkeypatch.delenv(p.env, raising=False)
    get_settings.cache_clear()
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "DELETE FROM model_routing_version; DELETE FROM provider_credential; DELETE FROM audit_event;"
            )
        )
    c = TestClient(create_app())
    c.post("/api/auth/login", json={"username": ADMIN, "password": PASSWORD})
    yield c
    get_settings.cache_clear()


def _keys(monkeypatch: pytest.MonkeyPatch, *providers: str) -> None:
    for p in providers:
        env = creds.provider_catalogue()[p].env
        assert env
        monkeypatch.setenv(env, f"{p}-test-key-0000")


def test_defaults_are_shown_with_availability(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _keys(monkeypatch, "anthropic")
    body = client.get("/api/settings/models").json()
    tasks = {t["task"]: t for t in body["tasks"]}
    assert set(tasks) == {"T1", "T2", "T3", "CHAT", "CHAT_FAST", "V", "IMAGE", "VIDEO"}
    assert tasks["T2"]["primary"] == "anthropic/claude-sonnet-5-5" and tasks["T2"]["source"] == "default"
    available = {o["ref"]: o["available"] for o in body["catalogue"]}
    assert available["anthropic/claude-sonnet-5-5"] is True and available["openai/gpt-6.1-sol"] is False
    assert body["current"] is None and body["evaluated"] is False


def test_saving_needs_a_key_for_the_chosen_provider(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = client.put("/api/settings/models", json={"routes": {"T2": {"primary": "openai/gpt-6.1-sol"}}})
    assert r.status_code == 422 and "needs a openai key" in r.json()["detail"]
    _keys(monkeypatch, "openai")
    body = client.put(
        "/api/settings/models", json={"routes": {"T2": {"primary": "openai/gpt-6.1-sol"}}, "note": "try GPT"}
    ).json()
    tasks = {t["task"]: t for t in body["tasks"]}
    assert tasks["T2"]["primary"] == "openai/gpt-6.1-sol" and tasks["T2"]["source"] == "saved"
    assert body["current"]["saved_by"] == "ada@agency.example (Ada)" and body["current"]["note"] == "try GPT"
    assert get_routing().route("copy.write", "T2").primary.model_id == "gpt-6.1-sol"  # the gateway follows it
    assert (
        get_routing().route("plan.concepts", "T1").primary.model_id == "claude-opus-5-5"
    )  # others keep defaults


def test_the_chatgpt_plan_counts_only_while_its_login_works(client: TestClient) -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "INSERT INTO provider_credential"
                " (id, tenant_id, provider, kind, sealed, suffix, set_by, last_checked_ok) VALUES"
                " (gen_random_uuid(), :t, 'openai_codex', 'oauth', '\\x00', '', 'test', true)"
            ),
            {"t": get_settings().tenant_id},
        )
    ok = client.put("/api/settings/models", json={"routes": {"T1": {"primary": "openai_codex/gpt-6-astra"}}})
    assert ok.status_code == 200
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE provider_credential SET last_checked_ok = false"))
    bad = client.put("/api/settings/models", json={"routes": {"T3": {"primary": "openai_codex/gpt-6-luna"}}})
    assert bad.status_code == 422


@pytest.mark.parametrize(
    "routes, message",
    [
        ({"T2": {"primary": "google_ai/gemini-3-pro-image"}}, "cannot do"),
        ({"IMAGE": {"primary": "anthropic/claude-sonnet-5-5"}}, "cannot do"),
        ({"V": {"primary": "google_ai/gemini-4-argon"}}, "same family"),
        (
            {"T1": {"primary": "anthropic/claude-opus-5-5", "fallbacks": ["anthropic/claude-opus-5-5"]}},
            "repeats",
        ),
        ({"T1": {"primary": "anthropic/claude-nonexistent"}}, "not in the model catalogue"),
    ],
)
def test_invalid_choices_are_refused(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, routes: dict[str, object], message: str
) -> None:
    _keys(monkeypatch, "anthropic", "openai", "google_ai")
    r = client.put("/api/settings/models", json={"routes": routes})
    assert r.status_code == 422 and message in r.json()["detail"]


def test_restoring_an_old_version_adds_a_new_one(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _keys(monkeypatch, "anthropic", "openai", "google_ai")
    first = client.put(
        "/api/settings/models", json={"routes": {"T3": {"primary": "anthropic/claude-haiku-5-5"}}}
    ).json()
    client.put("/api/settings/models", json={"routes": {"T3": {"primary": "openai/gpt-6-luna"}}})
    restored = client.post(f"/api/settings/models/restore/{first['current']['id']}").json()
    tasks = {t["task"]: t for t in restored["tasks"]}
    assert tasks["T3"]["primary"] == "anthropic/claude-haiku-5-5"
    assert (
        len(restored["history"]) == 3
        and restored["current"]["note"] == f"Restored version {first['current']['id']}"
    )


def test_versions_cannot_be_edited(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _keys(monkeypatch, "anthropic")
    client.put("/api/settings/models", json={"routes": {"T3": {"primary": "anthropic/claude-haiku-5-5"}}})
    with pytest.raises(DBAPIError, match="immutable"), get_engine().begin() as conn:
        conn.execute(text("UPDATE model_routing_version SET saved_by = 'someone else'"))


def test_a_renamed_or_retired_model_strands_only_its_own_task(client: TestClient) -> None:
    # A version saved before the catalogue renamed the image model, plus one naming a model since dropped.
    with get_engine().begin() as conn:
        conn.execute(
            text("INSERT INTO model_routing_version (routes, saved_by) VALUES (CAST(:r AS jsonb), 'test')"),
            {
                "r": (
                    '{"IMAGE": {"primary": "google_ai/gemini-3-pro-image-preview", '
                    '"fallbacks": ["openai/gpt-image-2.5-flare"]}, '
                    '"V": {"primary": "openai/gpt-retired", "fallbacks": []}}'
                )
            },
        )
    routing = get_routing()
    assert routing.route("image.generate", "IMAGE").primary.model_id == "gemini-3-pro-image"
    assert routing.route("assistant.turn", "T1").primary.model_id == "claude-opus-5-5"
    with pytest.raises(RoutingError, match="openai/gpt-retired is not in the model catalogue"):
        routing.route("qa.critic", "V")
    tasks = {t["task"]: t for t in client.get("/api/settings/models").json()["tasks"]}
    assert tasks["IMAGE"]["primary"] == "google_ai/gemini-3-pro-image"
    with get_engine().begin() as conn:  # versions are immutable, but deletable; don't leak into later tests
        conn.execute(text("DELETE FROM model_routing_version"))


def test_renamed_models_point_into_the_catalogue() -> None:
    mf = models_file()
    for old, new in mf.renamed.items():
        assert old not in mf.by_ref() and new in mf.by_ref(), (old, new)


def test_the_assistant_rows_save_a_reasoning_level(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _keys(monkeypatch, "anthropic", "openai", "google_ai")
    body = client.get("/api/settings/models").json()
    tasks = {t["task"]: t for t in body["tasks"]}
    assert tasks["CHAT"]["primary"] == "openai/gpt-6.1-sol" and tasks["CHAT"]["reasoning"] == "high"
    assert tasks["CHAT_FAST"]["primary"] == "openai/gpt-6-luna" and tasks["CHAT_FAST"]["reasoning"] == "low"
    levels = {o["ref"]: o["reasoning"] for o in body["catalogue"]}
    assert levels["anthropic/claude-opus-5-5"] == ["low", "medium", "high"]
    assert levels["google_ai/gemini-3-pro-image"] == []

    choice = {"primary": "anthropic/claude-opus-5-5", "fallbacks": [], "reasoning": "medium"}
    saved = client.put("/api/settings/models", json={"routes": {"CHAT": choice}}).json()
    chat = {t["task"]: t for t in saved["tasks"]}["CHAT"]
    assert (chat["primary"], chat["reasoning"], chat["source"]) == (
        "anthropic/claude-opus-5-5",
        "medium",
        "saved",
    )
    route = get_routing().route("assistant.turn", "CHAT")
    assert route.reasoning_for(route.primary) == "medium"

    image = {"primary": "google_ai/gemini-3-pro-image", "fallbacks": [], "reasoning": "high"}
    r = client.put("/api/settings/models", json={"routes": {"IMAGE": image}})
    assert r.status_code == 422 and "does not take a reasoning level" in r.json()["detail"]
