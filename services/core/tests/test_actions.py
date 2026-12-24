"""ADR-0067: a one-request AI action shows its live steps, and Cancel stops it at the next step."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from athena import actions
from athena.llm.providers import (
    PROVIDERS,
    Completion,
    CompletionRequest,
    FakeProvider,
    ProviderFault,
    register_provider,
)
from tests.test_brief import fake_model  # noqa: F401  (fixture)
from tests.test_clients import _new, client  # noqa: F401  (fixture)

TIDIED = json.dumps({"title": "Mei Ling", "text": "Pineapple tart hamper, $58.", "removed": []})


def test_tidy_steps(client: TestClient, fake_model: FakeProvider) -> None:  # noqa: F811
    k = _new(client, "Steps Bakery")
    fake_model.replies = [ProviderFault("503 after 2 attempts"), TIDIED]
    r = client.post(
        f"/api/clients/{k['id']}/tidy",
        json={"text": "Hi! Pineapple tart hamper, $58."},
        headers={"X-Athena-Action": "tidy-0001-test"},
    )
    assert r.status_code == 200, r.text
    view = client.get("/api/actions/tidy-0001-test").json()
    assert view["done"] and view["ok"] and not view["cancelled"]
    steps = [(s["title"].split(" ")[0], s["status"]) for s in view["steps"]]
    assert steps[0] == ("Get", "succeeded") and view["steps"][0]["title"] == "Get ready to tidy the text"
    assert ("Ask", "failed") in steps and steps[-1] == ("Ask", "succeeded")
    failed = next(s for s in view["steps"] if s["status"] == "failed" and "503" in s["note"])
    assert "503" in failed["note"] and "asking the next model" in failed["note"]
    assert "Answered in" in view["steps"][-1]["note"]


class Cancels:
    """A provider that is slow to answer: the person presses Cancel meanwhile."""

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, request: CompletionRequest) -> Completion:
        self.calls += 1
        a = actions.current()
        assert a is not None
        actions.cancel(a.id)
        raise ProviderFault("timed out")


def test_cancel_stops_before_the_next_model_and_says_nothing_was_saved(client: TestClient) -> None:  # noqa: F811
    saved = dict(PROVIDERS)
    slow = Cancels()
    for name in ("anthropic", "openai", "openai_codex", "google_ai"):
        register_provider(name, slow)
    try:
        k = _new(client, "Cancel Bakery")
        r = client.post(
            f"/api/clients/{k['id']}/tidy",
            json={"text": "Hi! Pineapple tart hamper, $58."},
            headers={"X-Athena-Action": "tidy-0002-test"},
        )
    finally:
        PROVIDERS.clear()
        PROVIDERS.update(saved)
    assert r.status_code == 409 and "Cancelled. Nothing was saved" in r.text
    assert slow.calls == 1  # no other model was asked after Cancel
    view = client.get("/api/actions/tidy-0002-test").json()
    assert view["cancelled"] and view["done"] and view["ok"] is False


def test_unknown_ids_and_untracked_requests(client: TestClient, fake_model: FakeProvider) -> None:  # noqa: F811
    assert client.get("/api/actions/nothing-here-123").status_code == 404
    assert client.post("/api/actions/nothing-here-123/cancel").status_code == 204  # harmless
    k = _new(client, "Plain Bakery")
    fake_model.replies = [TIDIED]
    r = client.post(
        f"/api/clients/{k['id']}/tidy", json={"text": "Hi!"}, headers={"X-Athena-Action": "bad id!"}
    )
    assert r.status_code == 200  # an invalid id is ignored; the work still runs
    assert client.get("/api/actions/bad id!").status_code == 404
