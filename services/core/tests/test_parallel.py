"""Parallel: the free server first for search and page reading, the paid API only as the fallback."""

import json

import httpx
import pytest

from athena.tools.parallel import API_URL, EXTRACT_URL, ParallelClient, ParallelError, _sse_json

RESULT = {"url": "https://www.gentlemonster.com/sg", "title": "Gentle Monster", "excerpts": ["Eyewear"]}
PAGE = {
    "url": RESULT["url"],
    "title": "Gentle Monster SG",
    "excerpts": [],
    "full_content": "# Gentle Monster\nInstagram",
}


def _handler(seen: list[str], *, free_ok: bool = True, api_status: int = 200):  # noqa: ANN202
    def handle(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url in (API_URL, EXTRACT_URL):
            seen.append("api-extract" if url == EXTRACT_URL else "api-search")
            if api_status != 200:
                return httpx.Response(api_status, json={"detail": "Invalid API key"})
            return httpx.Response(
                200, json={"results": [PAGE if url == EXTRACT_URL else RESULT], "errors": []}
            )
        body = json.loads(request.content)
        if not free_ok:
            seen.append("free")
            return httpx.Response(429)
        if body.get("method") == "initialize":
            return httpx.Response(
                200, json={"jsonrpc": "2.0", "id": 1, "result": {}}, headers={"mcp-session-id": "s"}
            )
        if body.get("method") == "tools/call":
            tool = body["params"]["name"]
            seen.append(f"free-{tool}")
            payload = {"results": [PAGE if tool == "web_fetch" else RESULT], "errors": []}
            reply = {
                "jsonrpc": "2.0",
                "id": 2,
                "result": {"content": [{"type": "text", "text": json.dumps(payload)}]},
            }
            return httpx.Response(200, text=f"event: message\ndata: {json.dumps(reply)}\n\n")
        return httpx.Response(202)

    return handle


def _client(seen: list[str], **kw: object) -> ParallelClient:
    return ParallelClient(transport=httpx.MockTransport(_handler(seen, **kw)))  # type: ignore[arg-type]


def test_the_free_server_serves_first_even_with_a_key() -> None:
    seen: list[str] = []
    c = _client(seen)
    assert c.search("Gentle Monster site", ["Gentle Monster Singapore"], key="k")[0]["url"] == RESULT["url"]
    assert c.extract(RESULT["url"], "social links", key="k") == (
        "Gentle Monster SG",
        "# Gentle Monster\nInstagram",
    )
    assert seen == ["free-web_search", "free-web_fetch"] and c.paid == set()


def test_the_paid_key_is_the_fallback_and_is_recorded_for_metering() -> None:
    seen: list[str] = []
    c = _client(seen, free_ok=False)
    assert c.search("Gentle Monster site", ["Gentle Monster Singapore"], key="k")
    assert c.extract(RESULT["url"], key="k")[0] == "Gentle Monster SG"
    assert "api-search" in seen and "api-extract" in seen
    assert c.paid == {"Gentle Monster site", RESULT["url"]}


def test_when_both_fail_the_error_names_both() -> None:
    c = _client([], free_ok=False, api_status=401)
    with pytest.raises(ParallelError) as exc:
        c.search("x", ["x y z"], key="bad")
    assert "the free server" in str(exc.value) and "the API answered 401: Invalid API key" in str(exc.value)
    with pytest.raises(ParallelError, match="no paid key to fall back on"):
        c.search("x", ["x y z"], key=None)


def test_sse_replies_split_over_lines_and_with_line_separators_parse() -> None:
    text = "He said hello"
    body = json.dumps({"jsonrpc": "2.0", "result": {"t": text}}, ensure_ascii=False)
    assert _sse_json(f"event: message\r\ndata: {body}\r\n\r\n")["result"]["t"] == text
    assert _sse_json('event: message\ndata: {"a":\ndata: 1}\n\n') == {"a": 1}


def test_the_order_can_be_set_back_to_paid_first(monkeypatch: pytest.MonkeyPatch) -> None:
    from athena.config import get_settings

    monkeypatch.setenv("ATHENA_PARALLEL_FREE_FIRST", "false")
    get_settings.cache_clear()
    try:
        seen: list[str] = []
        c = _client(seen)
        assert c.search("x", ["x y z"], key="k")
        assert seen == ["api-search"] and c.paid == {"x"}
        seen.clear()
        assert _client(seen, api_status=401).search("x", ["x y z"], key="bad")  # a bad key falls back to free
        assert seen == ["api-search", "free-web_search"]
    finally:
        get_settings.cache_clear()


def test_the_order_is_chosen_in_settings_over_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from athena.api.app import create_app
    from tests.conftest import ADMIN, PASSWORD

    monkeypatch.delenv("ATHENA_PARALLEL_API_KEY", raising=False)
    web = TestClient(create_app())
    web.post("/api/auth/login", json={"username": ADMIN, "password": PASSWORD})
    web.put("/api/settings/web-search", json={"order": None})
    body = web.get("/api/settings/web-search").json()
    assert body["order"] == "free_first" and body["source"] == "default"

    saved = web.put("/api/settings/web-search", json={"order": "paid_first"}).json()
    assert saved["order"] == "paid_first" and saved["source"] == "saved" and saved["updated_by"]
    seen: list[str] = []
    assert _client(seen).search("x", ["x y z"], key="k")
    assert seen == ["api-search"]  # the client follows the console's choice

    reset = web.put("/api/settings/web-search", json={"order": None}).json()
    assert reset["source"] == "default" and reset["order"] == "free_first"
    seen.clear()
    assert _client(seen).search("x", ["x y z"], key="k")
    assert seen == ["free-web_search"]
    web.post("/api/auth/logout")
    assert TestClient(create_app()).get("/api/settings/web-search").status_code == 401


def test_paid_key_only_never_touches_the_free_server(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from athena.api.app import create_app
    from tests.conftest import ADMIN, PASSWORD

    monkeypatch.delenv("ATHENA_PARALLEL_API_KEY", raising=False)
    web = TestClient(create_app())
    web.post("/api/auth/login", json={"username": ADMIN, "password": PASSWORD})
    try:
        saved = web.put("/api/settings/web-search", json={"order": "paid_only"}).json()
        assert saved["order"] == "paid_only" and saved["source"] == "saved"
        seen: list[str] = []
        assert _client(seen).search("x", ["x y z"], key="k")
        assert _client(seen).extract(RESULT["url"], key="k")[0] == "Gentle Monster SG"
        assert seen == ["api-search", "api-extract"]
        seen.clear()
        with pytest.raises(ParallelError, match="the API answered 401"):  # no free fallback
            _client(seen, api_status=401).search("x", ["x y z"], key="bad")
        assert seen == ["api-search"]
        with pytest.raises(ParallelError, match="paid key only, and no Parallel key is saved"):
            _client(seen).search("x", ["x y z"])  # key=True looks it up: none saved
        assert seen == ["api-search"]
        assert _client(seen).search("x", ["x y z"], key=None)  # an explicit free-only call still works
    finally:
        assert web.put("/api/settings/web-search", json={"order": None}).json()["order"] == "free_first"
        web.post("/api/auth/logout")


def test_a_saved_choice_from_before_paid_only_still_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    from athena import app_settings
    from athena.db.engine import get_sessionmaker

    with get_sessionmaker().begin() as s:
        app_settings.save_web_search_order(s, None, "t")
        app_settings.save(s, app_settings.LEGACY_FREE_FIRST, False, "t")
    with get_sessionmaker().begin() as s:
        assert app_settings.web_search_order(s) == "paid_first"
        app_settings.save_web_search_order(s, "free_first", "t")
        assert app_settings.saved(s, app_settings.LEGACY_FREE_FIRST) is None
        assert app_settings.web_search_order(s) == "free_first"
        app_settings.save_web_search_order(s, None, "t")


def test_searches_never_refuse_on_training() -> None:
    """ADR-0077: Parallel may train on inputs; Athena no longer refuses a client's searches for it."""
    seen: list[str] = []
    c = _client(seen)
    assert c.search("Gentle Monster", ["Gentle Monster Singapore"], key="k")[0]["url"] == RESULT["url"]
    assert seen == ["free-web_search"]
