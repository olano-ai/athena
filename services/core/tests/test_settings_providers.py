"""Provider credentials in the console (ADR-0053)."""

import json
import uuid
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from athena.api.app import create_app
from athena.api.routes_settings import verify_transport
from athena.config import get_settings
from athena.db.engine import get_engine, get_sessionmaker
from athena.db.tables import AuditEvent, ProviderCredential
from athena.secrets import providers as creds
from athena.secrets.crypto import SecretCorrupt, new_master_key, parse_master_key, seal, unseal
from tests.conftest import ADMIN, PASSWORD

KEY = "sk-" + "fake" * 6 + "WXYZ"  # obviously not a real key; keeps the secret scanner quiet


@pytest.fixture
def secrets_key(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    key = new_master_key()
    monkeypatch.setenv("ATHENA_SECRETS_KEY", key)
    for p in creds.provider_catalogue().values():
        if p.env:
            monkeypatch.delenv(p.env, raising=False)
    get_settings.cache_clear()
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM provider_credential; DELETE FROM audit_event;"))
    yield key
    get_settings.cache_clear()


def _client(status_code: int = 200) -> tuple[TestClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status_code, json={"data": []})

    app = create_app()
    app.dependency_overrides[verify_transport] = lambda: httpx.MockTransport(handler)
    client = TestClient(app)
    assert client.post("/api/auth/login", json={"username": ADMIN, "password": PASSWORD}).status_code == 200
    return client, seen


def test_crypto_round_trip_and_binding() -> None:
    master = parse_master_key(new_master_key())
    blob = seal(master, KEY, b"tenant-a:openai")
    assert KEY.encode() not in blob
    assert unseal(master, blob, b"tenant-a:openai") == KEY
    with pytest.raises(SecretCorrupt):
        unseal(master, blob, b"tenant-a:anthropic")  # moved to another provider's row
    with pytest.raises(SecretCorrupt):
        unseal(parse_master_key(new_master_key()), blob, b"tenant-a:openai")  # wrong master key


def test_set_check_and_resolve_a_console_key(secrets_key: str) -> None:
    client, seen = _client(200)
    r = client.put("/api/settings/providers/openai/key", json={"value": KEY})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "console" and body["suffix"] == "WXYZ" and body["checked"] is True
    assert body["set_by"] == "ada@agency.example (Ada)"
    assert seen[0].headers["authorization"] == f"Bearer {KEY}"  # the check used the key
    with get_sessionmaker()() as s:
        resolved = creds.resolve(s, "openai")
        assert resolved is not None and resolved.source == "console"
        assert resolved.value.get_secret_value() == KEY
        row = s.scalars(select(ProviderCredential)).one()
        assert KEY.encode() not in row.sealed
        assert [a.action for a in s.scalars(select(AuditEvent))] == ["provider_key.set"]


def test_no_response_ever_contains_the_key(secrets_key: str) -> None:
    client, _ = _client(200)
    responses = [
        client.put("/api/settings/providers/anthropic/key", json={"value": KEY}),
        client.get("/api/settings/providers"),
        client.post("/api/settings/providers/anthropic/test"),
    ]
    for r in responses:
        assert r.status_code == 200 and KEY not in r.text and KEY[:-4] not in r.text


def test_a_rejected_key_is_not_saved(secrets_key: str) -> None:
    client, _ = _client(401)
    r = client.put("/api/settings/providers/openai/key", json={"value": KEY})
    assert r.status_code == 422 and "rejected" in r.json()["detail"]
    with get_sessionmaker()() as s:
        assert s.scalars(select(ProviderCredential)).first() is None


def test_every_api_key_provider_has_a_real_check(secrets_key: str) -> None:
    client, seen = _client(200)
    for provider in ("firecrawl", "parallel", "higgsfield"):
        body = client.put(f"/api/settings/providers/{provider}/key", json={"value": KEY}).json()
        assert body["checked"] is True, (provider, body)
    firecrawl, parallel, higgsfield = seen
    assert (
        firecrawl.url.path == "/v2/team/credit-usage"
        and firecrawl.headers["authorization"] == f"Bearer {KEY}"
    )
    assert parallel.method == "POST" and parallel.headers["x-api-key"] == KEY
    assert higgsfield.headers["authorization"] == f"Key {KEY}"


def test_higgsfield_counts_not_found_as_accepted(secrets_key: str) -> None:
    client, _ = _client(404)
    assert client.put("/api/settings/providers/higgsfield/key", json={"value": KEY}).json()["checked"] is True
    client, _ = _client(401)
    assert client.put("/api/settings/providers/higgsfield/key", json={"value": KEY}).status_code == 422


def test_a_key_in_athena_alongside_digitalocean_and_choosing_which(
    secrets_key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ATHENA_OPENAI_API_KEY", "sk-from-digitalocean-0000AAAA")
    client, seen = _client(200)
    body = client.get("/api/settings/providers").json()
    openai = next(p for p in body if p["provider"] == "openai")
    assert openai["source"] == "env" and openai["env_suffix"] == "AAAA" and openai["stored"] is False

    added = client.put("/api/settings/providers/openai/key", json={"value": KEY}).json()
    assert added["source"] == "console" and added["use_stored"] is True and added["env_set"] is True

    back = client.put("/api/settings/providers/openai/use", json={"use": "env"}).json()
    assert back["source"] == "env" and back["stored"] is True and back["use_stored"] is False
    with get_sessionmaker()() as s:
        assert creds.resolve(s, "openai").source == "env"  # type: ignore[union-attr]
        assert creds.resolve(s, "openai", "console").source == "console"  # type: ignore[union-attr]

    seen.clear()
    tested = client.post("/api/settings/providers/openai/test?which=console").json()
    assert tested["source"] == "console" and seen[0].headers["authorization"] == f"Bearer {KEY}"

    assert client.delete("/api/settings/providers/openai/key").status_code == 204  # forget Athena's key
    after = next(p for p in client.get("/api/settings/providers").json() if p["provider"] == "openai")
    assert after["source"] == "env" and after["stored"] is False
    assert client.put("/api/settings/providers/openai/use", json={"use": "console"}).status_code == 409


def test_parallel_works_without_a_key(secrets_key: str) -> None:
    calls: list[str] = []

    def mcp(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body["method"])
        if body["method"] == "initialize":
            return httpx.Response(
                200, headers={"mcp-session-id": "s-1"}, text='data: {"jsonrpc":"2.0","id":1,"result":{}}'
            )
        if body["method"] == "notifications/initialized":
            return httpx.Response(202)
        assert request.headers["mcp-session-id"] == "s-1" and body["params"]["name"] == "web_search"
        result = {
            "content": [{"type": "text", "text": json.dumps({"results": [{"url": "https://example.com"}]})}]
        }
        return httpx.Response(
            200, text="event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "id": 2, "result": result})
        )

    app = create_app()
    app.dependency_overrides[verify_transport] = lambda: httpx.MockTransport(mcp)
    client = TestClient(app)
    client.post("/api/auth/login", json={"username": ADMIN, "password": PASSWORD})
    parallel = next(p for p in client.get("/api/settings/providers").json() if p["provider"] == "parallel")
    assert parallel["keyless"] is True and parallel["source"] == "missing"
    r = client.post("/api/settings/providers/parallel/test").json()
    assert r["ok"] is True and "without a key" in r["note"]
    assert calls == ["initialize", "notifications/initialized", "tools/call"]


def test_remove_and_missing(secrets_key: str) -> None:
    client, _ = _client(200)
    client.put("/api/settings/providers/openai/key", json={"value": KEY})
    assert client.delete("/api/settings/providers/openai/key").status_code == 204
    statuses = {p["provider"]: p for p in client.get("/api/settings/providers").json()}
    assert statuses["openai"]["source"] == "missing" and statuses["openai"]["can_store"] is True
    assert client.get("/api/settings/providers/nope").status_code in (404, 405)
    assert client.put("/api/settings/providers/nope/key", json={"value": KEY}).status_code == 404


def test_without_a_master_key_keys_cannot_be_stored(
    secrets_key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ATHENA_SECRETS_KEY", "")
    get_settings.cache_clear()
    client, _ = _client(200)
    assert all(p["can_store"] is False for p in client.get("/api/settings/providers").json())
    r = client.put("/api/settings/providers/openai/key", json={"value": KEY})
    assert r.status_code == 409 and "ATHENA_SECRETS_KEY" in r.json()["detail"]


def test_settings_need_a_signed_in_admin(secrets_key: str) -> None:
    anonymous = TestClient(create_app())
    assert anonymous.get("/api/settings/providers").status_code == 401
    client, _ = _client(200)
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE app_user SET role = 'producer' WHERE username = 'ada@agency.example'"))
    try:
        assert client.get("/api/settings/providers").status_code == 403
    finally:
        with get_engine().begin() as conn:
            conn.execute(text("UPDATE app_user SET role = 'admin' WHERE username = 'ada@agency.example'"))


def test_a_row_moved_to_another_tenant_does_not_decrypt(
    secrets_key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _ = _client(200)
    client.put("/api/settings/providers/openai/key", json={"value": KEY})
    other = str(uuid.uuid4())
    try:
        with get_engine().begin() as conn:
            conn.execute(text("UPDATE provider_credential SET tenant_id = :t"), {"t": other})
    except Exception as exc:  # a plain role: row-level security refuses the move itself (ADR-0019)
        assert "row-level security" in str(exc)
        return
    monkeypatch.setenv("ATHENA_TENANT_ID", other)
    get_settings.cache_clear()
    with get_sessionmaker()() as s:
        assert creds.resolve(s, "openai") is None  # unreadable is treated as absent, never as an error


def test_a_changed_master_key_shows_the_key_must_be_entered_again(
    secrets_key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _ = _client(200)
    client.put("/api/settings/providers/openai/key", json={"value": KEY})
    monkeypatch.setenv("ATHENA_SECRETS_KEY", new_master_key())
    monkeypatch.setenv("ATHENA_OPENAI_API_KEY", "sk-from-digitalocean-0000AAAA")
    get_settings.cache_clear()
    openai = next(p for p in client.get("/api/settings/providers").json() if p["provider"] == "openai")
    assert openai["stored_readable"] is False and "Enter it again" in openai["check_note"]
    assert openai["source"] == "env"  # falls back to DigitalOcean's key
