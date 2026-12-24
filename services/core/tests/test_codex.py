"""ChatGPT plan through Codex login (ADR-0053), against mocked OpenAI endpoints."""

import base64
import json
import time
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
from athena.llm.adapters import CodexProvider, _Http
from athena.llm.providers import CompletionRequest, Message, ProviderFault
from athena.secrets import codex
from athena.secrets.crypto import new_master_key
from tests.conftest import ADMIN, PASSWORD


def _jwt(claims: dict[str, object]) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa: E731
    return f"{enc({'alg': 'none'})}.{enc(claims)}.sig"


ID_TOKEN = _jwt(
    {
        "email": "ada@example.com",
        "https://api.openai.com/auth": {"chatgpt_account_id": "acct-1", "chatgpt_plan_type": "pro"},
    }
)


class FakeOpenAI:
    """auth.openai.com and chatgpt.com, as far as Codex login and one response go."""

    def __init__(self) -> None:
        self.approved = False
        self.refresh_ok = True
        self.requests: list[httpx.Request] = []

    def __call__(self, r: httpx.Request) -> httpx.Response:
        self.requests.append(r)
        path = r.url.path
        if path == "/api/accounts/deviceauth/usercode":
            assert json.loads(r.content)["client_id"] == codex.codex_config().client_id
            return httpx.Response(
                200, json={"device_auth_id": "dev-1", "user_code": "ABCD-1234", "interval": 5}
            )
        if path == "/api/accounts/deviceauth/token":
            if not self.approved:
                return httpx.Response(403)
            return httpx.Response(
                200, json={"authorization_code": "code-1", "code_verifier": "ver", "code_challenge": "ch"}
            )
        if path == "/oauth/token":
            form = dict(httpx.QueryParams(r.content.decode()))
            if form["grant_type"] == "authorization_code":
                assert (
                    form["redirect_uri"].endswith("/deviceauth/callback") and form["code_verifier"] == "ver"
                )
                return httpx.Response(
                    200,
                    json={
                        "access_token": "at-1",
                        "refresh_token": "rt-1",
                        "id_token": ID_TOKEN,
                        "expires_in": 3600,
                    },
                )
            if not self.refresh_ok:
                return httpx.Response(401)
            return httpx.Response(200, json={"access_token": "at-2", "expires_in": 3600})
        if path == "/backend-api/codex/responses":
            assert (
                r.headers["authorization"].startswith("Bearer at-")
                and r.headers["chatgpt-account-id"] == "acct-1"
            )
            assert r.headers["originator"] == "athena" and json.loads(r.content)["stream"] is True
            sse = "\n".join(
                [
                    'data: {"type":"response.output_text.delta","delta":"{\\"text\\": "}',
                    'data: {"type":"response.output_text.delta","delta":"\\"Hi\\"}"}',
                    'data: {"type":"response.completed",'
                    '"response":{"usage":{"input_tokens":40,"output_tokens":5}}}',
                ]
            )
            return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
        return httpx.Response(404)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeOpenAI]:
    monkeypatch.setenv("ATHENA_SECRETS_KEY", new_master_key())
    get_settings.cache_clear()
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM provider_credential; DELETE FROM audit_event;"))
    yield FakeOpenAI()
    get_settings.cache_clear()


def _client(fake: FakeOpenAI) -> TestClient:
    app = create_app()
    app.dependency_overrides[verify_transport] = lambda: httpx.MockTransport(fake)
    client = TestClient(app)
    client.post("/api/auth/login", json={"username": ADMIN, "password": PASSWORD})
    return client


def test_device_login_connects_the_plan_and_stores_tokens_encrypted(fake: FakeOpenAI) -> None:
    client = _client(fake)
    start = client.post("/api/settings/providers/openai_codex/device-login").json()
    assert (
        start["user_code"] == "ABCD-1234"
        and start["verification_url"] == "https://auth.openai.com/codex/device"
    )
    poll = {"device_auth_id": start["device_auth_id"], "user_code": start["user_code"]}
    assert client.post("/api/settings/providers/openai_codex/device-login/poll", json=poll).json() == {
        "status": "pending",
        "provider": None,
    }
    fake.approved = True
    done = client.post("/api/settings/providers/openai_codex/device-login/poll", json=poll).json()
    assert done["status"] == "connected"
    assert done["provider"]["account_label"] == "ada@example.com (pro)"
    assert done["provider"]["set_by"] == "ada@agency.example (Ada)" and done["provider"]["kind"] == "oauth"
    with get_sessionmaker()() as s:
        row = s.scalars(select(ProviderCredential)).one()
        assert b"rt-1" not in row.sealed and b"at-1" not in row.sealed
        assert [a.action for a in s.scalars(select(AuditEvent))] == ["provider_login.connect"]
    listing = client.get("/api/settings/providers").text
    assert "rt-1" not in listing and "at-1" not in listing


def test_keys_cannot_be_pasted_for_the_plan(fake: FakeOpenAI) -> None:
    r = _client(fake).put("/api/settings/providers/openai_codex/key", json={"value": "something-long"})
    assert r.status_code == 400


def _connect(fake: FakeOpenAI, *, expires_in: int = 3600) -> None:
    fake.approved = True
    tokens = codex.poll_device_login("dev-1", "ABCD-1234", httpx.MockTransport(fake))
    assert tokens is not None
    tokens["expires_at"] = time.time() + expires_in
    with get_sessionmaker().begin() as s:
        codex.save_tokens(s, tokens, set_by="ada@agency.example (Ada)")


def test_the_adapter_streams_a_reply_on_the_plan(fake: FakeOpenAI) -> None:
    _connect(fake)
    transport = httpx.MockTransport(fake)
    provider = CodexProvider(
        http=_Http("ChatGPT plan", transport=transport, sleep=lambda _s: None), auth_transport=transport
    )
    c = provider.complete(
        CompletionRequest("gpt-x", "Be brief.", [Message("user", "Hi")], {"type": "object"}, 100)
    )
    assert json.loads(c.text) == {"text": "Hi"} and (c.input_tokens, c.output_tokens) == (40, 5)


def test_an_expiring_token_is_refreshed_and_a_revoked_login_is_a_fault(fake: FakeOpenAI) -> None:
    _connect(fake, expires_in=60)
    transport = httpx.MockTransport(fake)
    with get_sessionmaker().begin() as s:
        token, account = codex.access(s, transport)
    assert token == "at-2" and account == "acct-1"  # refreshed, and the account id was kept

    _connect(fake, expires_in=60)
    fake.refresh_ok = False
    provider = CodexProvider(
        http=_Http("ChatGPT plan", transport=transport, sleep=lambda _s: None), auth_transport=transport
    )
    with pytest.raises(ProviderFault, match="Sign in again"):
        provider.complete(CompletionRequest("gpt-x", "s", [Message("user", "Hi")], {"type": "object"}, 100))
    with get_sessionmaker()() as s:
        row = s.scalars(select(ProviderCredential)).one()
        assert row.last_checked_ok is False


def test_the_plan_test_button_refreshes(fake: FakeOpenAI) -> None:
    _connect(fake)
    r = _client(fake).post("/api/settings/providers/openai_codex/test").json()
    assert r["ok"] is True and "ada@example.com" in r["note"]
