"""Each person's own Higgsfield account through Higgsfield's MCP server (ADR-0074).

Athena acts as the signed-in person's own agent: they connect their Higgsfield account once with
OAuth, and the assistant can then use their Higgsfield tools, spending their plan credits, with every
spending call confirmed by them (ADR-0035).

Connect: the server's protected-resource metadata names the authorization server; its metadata gives
the authorize, token and registration endpoints. Athena registers itself as a public client (dynamic
client registration), sends the person to authorize with PKCE (S256), and exchanges the code at the
callback. The refresh token keeps the connection without asking again. Tokens are sealed at rest
(ADR-0028), never logged, never returned and never put in a model's context.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
import yaml
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from athena.config import find_upwards
from athena.db.tables import UserConnection
from athena.secrets.crypto import seal, unseal
from athena.secrets.providers import master_key
from athena.tools.mcp_client import MCPClient, MCPError, MCPTool, MCPUnauthorized

PROVIDER = "higgsfield"
transport: httpx.BaseTransport | None = None  # a seam for tests: every HTTP call here uses it


class PlanGeneration(BaseModel):
    """Campaign production on a person's own plan (ADR-0047, ADR-0074): off until the owner names the tool."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    enabled: bool = False
    image_tool: str = ""
    arguments: dict[str, str] = {"prompt": "prompt", "ratio": "aspect_ratio", "images": "images"}
    max_calls_per_run: int = 40
    # The tool's arguments may sit under one key (Higgsfield's generate_image takes ``params``), with
    # fixed values such as the model. Reference pictures may have to be imported first, each becoming
    # {value: <media id>, role: image_role}; and a job may finish later, read with ``wait_tool``.
    wrap: str = ""
    fixed: dict[str, str] = {}
    import_tool: str = ""
    image_role: str = ""
    wait_tool: str = ""


class HiggsfieldConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    server_url: str
    protocol_version: str
    scopes: str
    client_name: str
    checked: str
    plan_generation: PlanGeneration = PlanGeneration()


@lru_cache
def config() -> HiggsfieldConfig:
    path = find_upwards("config/higgsfield_mcp.yaml")
    return HiggsfieldConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


class ConnectError(Exception):
    """Connecting or using the account failed; the message says what to do."""


def _aad(user_id: uuid.UUID, what: str) -> bytes:
    return f"athena:user_connection:{user_id}:{PROVIDER}:{what}".encode()


def _http() -> httpx.Client:
    return httpx.Client(transport=transport, timeout=30.0)


def _get_json(url: str) -> dict[str, Any]:
    try:
        with _http() as h:
            r = h.get(url)
    except httpx.HTTPError as exc:
        raise ConnectError(f"Higgsfield could not be reached ({type(exc).__name__}). Try again.") from exc
    if r.status_code >= 400:
        raise ConnectError(
            f"Higgsfield's sign-in details could not be read ({r.status_code}). Try again later."
        )
    data = r.json()
    return data if isinstance(data, dict) else {}  # pyright: ignore[reportUnknownVariableType]


@dataclass(frozen=True)
class AuthServer:
    authorize: str
    token: str
    register: str


def discover() -> AuthServer:
    """The authorization server named by the MCP server's protected-resource metadata."""
    server = config().server_url
    parts = urlsplit(server)
    origin = f"{parts.scheme}://{parts.netloc}"
    resource = _get_json(f"{origin}/.well-known/oauth-protected-resource{parts.path}")
    servers = resource.get("authorization_servers") or [origin]
    issuer = str(servers[0]).rstrip("/")
    meta = _get_json(f"{issuer}/.well-known/oauth-authorization-server")
    try:
        found = AuthServer(
            str(meta["authorization_endpoint"]),
            str(meta["token_endpoint"]),
            str(meta["registration_endpoint"]),
        )
    except KeyError as exc:
        raise ConnectError(f"Higgsfield's sign-in server does not offer {exc.args[0]}.") from exc
    if "S256" not in (meta.get("code_challenge_methods_supported") or ["S256"]):
        raise ConnectError("Higgsfield's sign-in server does not offer PKCE (S256).")
    return found


def _register(endpoint: str, redirect_uri: str) -> str:
    body = {
        "client_name": config().client_name,
        "redirect_uris": [redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "scope": config().scopes,
    }
    try:
        with _http() as h:
            r = h.post(endpoint, json=body)
    except httpx.HTTPError as exc:
        raise ConnectError(f"Higgsfield could not be reached ({type(exc).__name__}). Try again.") from exc
    if r.status_code >= 400:
        raise ConnectError(f"Higgsfield did not accept Athena as an app ({r.status_code}). Try again later.")
    client_id = r.json().get("client_id")
    if not client_id:
        raise ConnectError("Higgsfield did not return an app id. Try again later.")
    return str(client_id)


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def start(db: Session, user_id: uuid.UUID, redirect_uri: str) -> str:
    """Begin connecting: register, keep the PKCE verifier, and return the URL to send the person to."""
    auth = discover()
    client_id = _register(auth.register, redirect_uri)
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(32)
    row = db.get(UserConnection, (user_id, PROVIDER))
    if row is None:
        row = UserConnection(
            user_id=user_id, provider=PROVIDER, status="pending", client_id=client_id, token_endpoint=""
        )
        db.add(row)
    if row.status != "connected":
        row.status = "pending"
    row.state, row.client_id, row.token_endpoint = state, client_id, auth.token
    row.verifier_sealed = seal(master_key(), verifier, _aad(user_id, "verifier"))
    row.updated_at = datetime.now(UTC)
    db.flush()
    query = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": config().scopes,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "resource": config().server_url,
    }
    return f"{auth.authorize}?{urlencode(query)}"


def _label(tokens: dict[str, Any]) -> str | None:
    """The account's email from the ID token, for display only (no trust is placed in it)."""
    token = tokens.get("id_token")
    if not isinstance(token, str) or token.count(".") != 2:
        return None
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (ValueError, json.JSONDecodeError):
        return None
    found = claims.get("email") or claims.get("preferred_username")
    return str(found)[:200] if found else None


def _store(row: UserConnection, tokens: dict[str, Any]) -> None:
    access = tokens.get("access_token")
    if not access:
        raise ConnectError("Higgsfield did not return a token. Connect again.")
    master = master_key()
    row.access_sealed = seal(master, str(access), _aad(row.user_id, "access"))
    if tokens.get("refresh_token"):
        row.refresh_sealed = seal(master, str(tokens["refresh_token"]), _aad(row.user_id, "refresh"))
    seconds = tokens.get("expires_in")
    row.expires_at = (
        datetime.now(UTC) + timedelta(seconds=int(seconds)) if isinstance(seconds, int | float) else None
    )
    row.account_label = _label(tokens) or row.account_label
    row.status, row.state, row.verifier_sealed = "connected", None, None
    row.updated_at = datetime.now(UTC)


def _token_call(endpoint: str, form: dict[str, str]) -> dict[str, Any]:
    try:
        with _http() as h:
            r = h.post(endpoint, data=form, headers={"Accept": "application/json"})
    except httpx.HTTPError as exc:
        raise ConnectError(f"Higgsfield could not be reached ({type(exc).__name__}). Try again.") from exc
    if r.status_code >= 400:
        raise ConnectError("Higgsfield did not accept the sign-in. Connect your Higgsfield account again.")
    data = r.json()
    return data if isinstance(data, dict) else {}  # pyright: ignore[reportUnknownVariableType]


def finish(db: Session, state: str, code: str, redirect_uri: str) -> UserConnection:
    """The callback: match the state, exchange the code with the PKCE verifier, keep the tokens."""
    row = (
        db.query(UserConnection)
        .filter(UserConnection.state == state, UserConnection.provider == PROVIDER)
        .one_or_none()
    )
    if row is None or row.verifier_sealed is None:
        raise ConnectError("This sign-in link has expired or was already used. Connect again from Settings.")
    if row.updated_at < datetime.now(UTC) - timedelta(minutes=15):
        raise ConnectError("The sign-in took longer than 15 minutes. Connect again from Settings.")
    verifier = unseal(master_key(), row.verifier_sealed, _aad(row.user_id, "verifier"))
    tokens = _token_call(
        row.token_endpoint,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": row.client_id,
            "code_verifier": verifier,
            "resource": config().server_url,
        },
    )
    _store(row, tokens)
    db.flush()
    return row


def _access(db: Session, row: UserConnection, *, force_refresh: bool = False) -> str:
    master = master_key()
    soon = datetime.now(UTC) + timedelta(seconds=60)
    if (force_refresh or (row.expires_at and row.expires_at < soon)) and row.refresh_sealed:
        refresh = unseal(master, row.refresh_sealed, _aad(row.user_id, "refresh"))
        tokens = _token_call(
            row.token_endpoint,
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh,
                "client_id": row.client_id,
                "resource": config().server_url,
            },
        )
        _store(row, tokens)
        db.flush()
    if row.access_sealed is None:
        raise ConnectError("Your Higgsfield account is not connected. Connect it in Settings.")
    return unseal(master, row.access_sealed, _aad(row.user_id, "access"))


def connection(db: Session, user_id: uuid.UUID) -> UserConnection | None:
    row = db.get(UserConnection, (user_id, PROVIDER))
    return row if row is not None and row.status == "connected" else None


client_factory: Callable[[str], MCPClient] = lambda token: MCPClient(  # noqa: E731 - a seam for tests
    config().server_url, token, protocol_version=config().protocol_version, transport=transport
)


def _with_client[T](db: Session, user_id: uuid.UUID, use: Callable[[MCPClient], T]) -> T:
    row = connection(db, user_id)
    if row is None:
        raise ConnectError("Your Higgsfield account is not connected. Connect it in Settings, Higgsfield.")
    for attempt in (0, 1):
        client = client_factory(_access(db, row, force_refresh=attempt == 1))
        try:
            client.initialize()
            return use(client)
        except MCPUnauthorized:
            if attempt == 1 or row.refresh_sealed is None:
                raise ConnectError(
                    "Higgsfield refused your connection. Connect your Higgsfield account again in Settings."
                ) from None
        except MCPError as exc:
            raise ConnectError(str(exc)) from exc
    raise ConnectError("Higgsfield refused your connection.")  # unreachable


def tools(db: Session, user_id: uuid.UUID) -> list[MCPTool]:
    return _with_client(db, user_id, lambda c: c.list_tools())


URL = re.compile(r"https://[^\s\"'<>)\]]+")


@dataclass(frozen=True)
class ToolResult:
    text: str
    links: list[str]
    is_error: bool


def call(
    db: Session, user_id: uuid.UUID, name: str, arguments: dict[str, Any], *, read_only: bool
) -> ToolResult:
    """Run one of the person's Higgsfield tools. ``read_only`` calls are refused for tools that the
    server does not mark read-only, so the assistant cannot spend credits without a confirmation."""

    def run(c: MCPClient) -> ToolResult:
        if read_only:
            listed = {t.name: t for t in c.list_tools()}
            if name not in listed:
                raise ConnectError(f"Your Higgsfield account has no tool named {name}.")
            if not listed[name].read_only:
                raise ConnectError(f"{name} can spend credits, so it needs your confirmation first.")
        result = c.call(name, arguments)
        texts: list[str] = []
        links: list[str] = []
        for item in result.get("content") or []:
            if not isinstance(item, dict):
                continue
            kind = item.get("type")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
            if kind == "text":
                texts.append(str(item.get("text") or ""))  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
            elif kind in ("resource_link", "resource") and item.get("uri"):  # pyright: ignore[reportUnknownMemberType]
                links.append(str(item["uri"]))  # pyright: ignore[reportUnknownArgumentType]
        if isinstance(result.get("structuredContent"), dict):
            texts.append(json.dumps(result["structuredContent"])[:4000])
        text = "\n".join(t for t in texts if t)[:8000]
        links += [u for u in URL.findall(text) if u not in links]
        return ToolResult(text=text, links=links[:20], is_error=bool(result.get("isError")))

    return _with_client(db, user_id, run)
