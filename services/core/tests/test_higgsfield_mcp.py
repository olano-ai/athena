"""Each person's own Higgsfield account through MCP (ADR-0074): OAuth with PKCE, tools, refresh."""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from athena import higgsfield_mcp as hf
from athena.assistant import loop
from athena.config import get_settings
from athena.db.engine import get_sessionmaker
from athena.db.tables import AppUser, UserConnection
from athena.secrets.crypto import new_master_key
from tests.test_clients import client  # noqa: F401  (fixture)

MCP = "https://mcp.higgsfield.ai/mcp"
AUTH = "https://clerk.higgsfield.ai"


def _id_token(email: str) -> str:
    body = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).rstrip(b"=").decode()
    return f"e30.{body}.sig"


class FakeHiggsfield:
    """The MCP server and its authorization server, as their published metadata describes them."""

    def __init__(self) -> None:
        self.challenge: str | None = None
        self.registered: list[dict[str, Any]] = []
        self.valid = {"at-1"}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.refreshed = 0

    def __call__(self, r: httpx.Request) -> httpx.Response:
        url = str(r.url).split("?")[0]
        if url == "https://mcp.higgsfield.ai/.well-known/oauth-protected-resource/mcp":
            return httpx.Response(200, json={"resource": MCP, "authorization_servers": [AUTH]})
        if url == f"{AUTH}/.well-known/oauth-authorization-server":
            return httpx.Response(
                200,
                json={
                    "issuer": AUTH,
                    "authorization_endpoint": f"{AUTH}/oauth/authorize",
                    "token_endpoint": f"{AUTH}/oauth/token",
                    "registration_endpoint": f"{AUTH}/oauth/register",
                    "code_challenge_methods_supported": ["S256"],
                },
            )
        if url == f"{AUTH}/oauth/register":
            self.registered.append(json.loads(r.content))
            return httpx.Response(201, json={"client_id": "athena-public-client"})
        if url == f"{AUTH}/oauth/token":
            form = {k: v[0] for k, v in parse_qs(r.content.decode()).items()}
            if form["grant_type"] == "authorization_code":
                verifier = form["code_verifier"].encode()
                ok = base64.urlsafe_b64encode(hashlib.sha256(verifier).digest()).rstrip(b"=").decode()
                if (
                    form["code"] != "good-code"
                    or ok != self.challenge
                    or form["client_id"] != "athena-public-client"
                ):
                    return httpx.Response(400, json={"error": "invalid_grant"})
                return httpx.Response(
                    200,
                    json={
                        "access_token": "at-1",
                        "refresh_token": "rt-1",
                        "expires_in": 3600,
                        "id_token": _id_token("ada@example.com"),
                    },
                )
            if form["grant_type"] == "refresh_token" and form["refresh_token"] == "rt-1":
                self.refreshed += 1
                self.valid = {"at-2"}
                return httpx.Response(200, json={"access_token": "at-2", "expires_in": 3600})
            return httpx.Response(400, json={"error": "invalid_grant"})
        if url == MCP:
            if r.headers.get("authorization", "").removeprefix("Bearer ") not in self.valid:
                return httpx.Response(401, headers={"www-authenticate": "Bearer"})
            msg = json.loads(r.content)
            if "id" not in msg:  # a notification
                return httpx.Response(202)
            method = msg["method"]
            if method == "initialize":
                result: dict[str, Any] = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}}
                return httpx.Response(
                    200,
                    json={"jsonrpc": "2.0", "id": msg["id"], "result": result},
                    headers={"mcp-session-id": "s1"},
                )
            assert r.headers.get("mcp-session-id") == "s1"
            if method == "tools/list":
                tools = [
                    {
                        "name": "get_balance",
                        "description": "Credit balance",
                        "inputSchema": {"type": "object", "properties": {}},
                        "annotations": {"readOnlyHint": True},
                    },
                    {
                        "name": "generate_image",
                        "description": "Generate an image",
                        "inputSchema": {
                            "type": "object",
                            "properties": {"prompt": {"type": "string"}, "model": {"type": "string"}},
                            "required": ["prompt"],
                        },
                    },
                ]
                return httpx.Response(
                    200, json={"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": tools}}
                )
            if method == "tools/call":
                name, args = msg["params"]["name"], msg["params"]["arguments"]
                self.calls.append((name, args))
                if name == "get_balance":
                    content = [{"type": "text", "text": "You have 120 credits."}]
                else:
                    content = [
                        {"type": "text", "text": "Done: https://cdn.higgsfield.ai/out/1.png"},
                        {"type": "resource_link", "uri": "https://higgsfield.ai/asset/1"},
                    ]
                body = json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {"content": content}})
                return httpx.Response(
                    200,
                    text=f"event: message\ndata: {body}\n\n",
                    headers={"content-type": "text/event-stream"},
                )
        return httpx.Response(404)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeHiggsfield:
    f = FakeHiggsfield()
    monkeypatch.setattr(hf, "transport", httpx.MockTransport(f))
    monkeypatch.setenv("ATHENA_SECRETS_KEY", new_master_key())
    monkeypatch.setenv("ATHENA_PUBLIC_URL", "https://athena.example")
    get_settings.cache_clear()
    return f


def test_a_person_connects_their_higgsfield_and_uses_it_through_the_assistant(
    client: TestClient,  # noqa: F811
    fake: FakeHiggsfield,
) -> None:
    url = "/api/me/higgsfield"
    assert client.get(url).json()["connected"] is False
    started = client.post(f"{url}/connect")
    assert started.status_code == 200, started.text
    auth = urlsplit(started.json()["authorize_url"])
    q = {k: v[0] for k, v in parse_qs(auth.query).items()}
    assert f"{auth.scheme}://{auth.netloc}{auth.path}" == f"{AUTH}/oauth/authorize"
    assert q["client_id"] == "athena-public-client" and q["code_challenge_method"] == "S256"
    assert q["redirect_uri"] == "https://athena.example/api/me/higgsfield/callback" and q["resource"] == MCP
    assert fake.registered[0]["token_endpoint_auth_method"] == "none"  # a public client, no secret
    fake.challenge = q["code_challenge"]

    wrong = client.get(
        f"{url}/callback", params={"state": "not-ours", "code": "good-code"}, follow_redirects=False
    )
    assert wrong.status_code == 303 and "higgsfield_error" in wrong.headers["location"]
    done = client.get(
        f"{url}/callback", params={"state": q["state"], "code": "good-code"}, follow_redirects=False
    )
    assert done.status_code == 303 and done.headers["location"].endswith(
        "/settings/?higgsfield=connected#higgsfield"
    )
    again = client.get(
        f"{url}/callback", params={"state": q["state"], "code": "good-code"}, follow_redirects=False
    )
    assert "higgsfield_error" in again.headers["location"]  # a sign-in link works once

    status = client.get(url).json()
    assert status["connected"] and status["account"] == "ada@example.com"
    tools = {t["name"]: t for t in client.get(f"{url}/tools").json()}
    assert tools["get_balance"]["read_only"] and not tools["generate_image"]["read_only"]
    assert tools["generate_image"]["arguments"] == ["model", "prompt"]
    with get_sessionmaker()() as s:
        row = s.scalars(select(UserConnection)).one()
        assert b"at-1" not in (row.access_sealed or b"") and b"rt-1" not in (
            row.refresh_sealed or b""
        )  # sealed

    # The assistant reads freely, but cannot spend credits without the person's confirmation.
    with get_sessionmaker().begin() as s:
        user = s.get(AppUser, row.user_id)
        out = loop.run_tool(s, "higgsfield_read", {"tool": "get_balance", "arguments": {}}, row.user_id, user)
        assert "120 credits" in out and "<untrusted_data" in out
        with pytest.raises(loop.ToolError, match="needs your confirmation"):
            loop.run_tool(
                s,
                "higgsfield_read",
                {"tool": "generate_image", "arguments": {"prompt": "x"}},
                row.user_id,
                user,
            )
    assert [c[0] for c in fake.calls] == ["get_balance"]

    body = {"tool": "generate_image", "arguments": {"prompt": "Pineapple tarts on a cream plate"}}
    assert client.post(f"{url}/call", json={**body, "confirm": False}).status_code == 422
    fake.valid = set()  # the access token expired: Athena refreshes it once and carries on
    r = client.post(f"{url}/call", json={**body, "confirm": True})
    assert r.status_code == 200, r.text
    assert fake.refreshed == 1 and fake.calls[-1] == ("generate_image", body["arguments"])
    assert r.json()["links"] == ["https://higgsfield.ai/asset/1", "https://cdn.higgsfield.ai/out/1.png"]

    assert client.delete(url).status_code == 204
    assert client.get(url).json()["connected"] is False
    gone = client.get(f"{url}/tools")
    assert gone.status_code == 424 and "Connect it in Settings" in gone.json()["detail"]
