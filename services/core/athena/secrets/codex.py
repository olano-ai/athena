"""ChatGPT plan through Codex login, by device code (ADR-0053).

Flow (as in openai/codex's device_code_auth.rs, checked 2026-11-07):
  1. POST {issuer}/api/accounts/deviceauth/usercode {client_id} -> device_auth_id, user_code, interval.
     The subscriber opens {issuer}/codex/device and types the code.
  2. Poll POST {issuer}/api/accounts/deviceauth/token {device_auth_id, user_code}; 403/404 = pending,
     200 = authorization_code + PKCE verifier.
  3. Exchange at {issuer}/oauth/token (authorization_code, redirect {issuer}/deviceauth/callback).
  4. Refresh at {issuer}/oauth/token (refresh_token) before the access token expires.
Tokens are stored encrypted in provider_credential (kind oauth) and never leave the server.
"""

from __future__ import annotations

import base64
import json
import time
import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx
import yaml
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.config import find_upwards, get_settings
from athena.db.tables import ProviderCredential
from athena.secrets.crypto import SecretCorrupt, SecretsUnavailable, seal, unseal
from athena.secrets.providers import _aad, master_key  # pyright: ignore[reportPrivateUsage]

PROVIDER = "openai_codex"


class CodexConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    issuer: str
    client_id: str
    responses_url: str
    originator: str


@lru_cache
def codex_config() -> CodexConfig:
    raw = yaml.safe_load(Path(find_upwards("config/providers.yaml")).read_text(encoding="utf-8"))
    return CodexConfig.model_validate(raw["codex"])


class CodexAuthError(Exception):
    """The login failed, expired or was revoked; the subscriber must sign in again."""

    def __init__(self, message: str, *, revoked: bool = False) -> None:
        super().__init__(message)
        self.revoked = revoked


def mark_revoked(session: Session) -> None:
    """Record, in the caller's own transaction, that ChatGPT ended the login, so Settings shows it."""
    tenant = uuid.UUID(get_settings().tenant_id)
    row = session.scalars(
        select(ProviderCredential).where(
            ProviderCredential.tenant_id == tenant, ProviderCredential.provider == PROVIDER
        )
    ).first()
    if row is not None:
        row.last_checked_ok, row.last_check_note = False, "ChatGPT ended the login. Sign in again."


@dataclass(frozen=True)
class DeviceCode:
    verification_url: str
    user_code: str
    device_auth_id: str
    interval: int


def _client(transport: httpx.BaseTransport | None) -> httpx.Client:
    return httpx.Client(transport=transport, timeout=20.0, headers={"User-Agent": "athena/0.1"})


def start_device_login(transport: httpx.BaseTransport | None = None) -> DeviceCode:
    c = codex_config()
    with _client(transport) as http:
        r = http.post(f"{c.issuer}/api/accounts/deviceauth/usercode", json={"client_id": c.client_id})
    if r.status_code != 200:
        raise CodexAuthError(f"ChatGPT did not start a sign-in (status {r.status_code}).")
    body = r.json()
    return DeviceCode(
        verification_url=f"{c.issuer}/codex/device",
        user_code=str(body.get("user_code") or body.get("usercode")),
        device_auth_id=str(body["device_auth_id"]),
        interval=int(body.get("interval", 5)),
    )


def _claims(jwt: str) -> dict[str, Any]:
    """Read a JWT's claims without verifying it: it came straight from OpenAI over TLS, and we use
    it only to label the account and route requests, never to grant access."""
    try:
        payload = jwt.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return {}


def _tokens_from(payload: dict[str, Any], previous: dict[str, Any] | None = None) -> dict[str, Any]:
    prev = previous or {}
    id_token = payload.get("id_token") or prev.get("id_token", "")
    auth = _claims(id_token).get("https://api.openai.com/auth", {}) if id_token else {}
    return {
        "access_token": payload["access_token"],
        "refresh_token": payload.get("refresh_token") or prev.get("refresh_token"),
        "id_token": id_token,
        "expires_at": time.time() + int(payload.get("expires_in", 3600)),
        "account_id": auth.get("chatgpt_account_id") or prev.get("account_id"),
        "plan": auth.get("chatgpt_plan_type") or prev.get("plan"),
        "email": _claims(id_token).get("email") or prev.get("email"),
    }


def poll_device_login(
    device_auth_id: str, user_code: str, transport: httpx.BaseTransport | None = None
) -> dict[str, Any] | None:
    """One poll. None while the subscriber has not approved yet; the tokens once they have."""
    c = codex_config()
    with _client(transport) as http:
        r = http.post(
            f"{c.issuer}/api/accounts/deviceauth/token",
            json={"device_auth_id": device_auth_id, "user_code": user_code},
        )
        if r.status_code in (403, 404):
            return None
        if r.status_code != 200:
            raise CodexAuthError(f"ChatGPT sign-in failed (status {r.status_code}). Start again.")
        code = r.json()
        t = http.post(
            f"{c.issuer}/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": code["authorization_code"],
                "redirect_uri": f"{c.issuer}/deviceauth/callback",
                "client_id": c.client_id,
                "code_verifier": code["code_verifier"],
            },
        )
    if t.status_code != 200:
        raise CodexAuthError(f"ChatGPT did not issue tokens (status {t.status_code}). Start again.")
    return _tokens_from(t.json())


def account_label(tokens: dict[str, Any]) -> str:
    plan = f" ({tokens['plan']})" if tokens.get("plan") else ""
    return f"{tokens.get('email') or 'ChatGPT account'}{plan}"


def save_tokens(session: Session, tokens: dict[str, Any], *, set_by: str) -> None:
    tenant = uuid.UUID(get_settings().tenant_id)
    row = session.scalars(
        select(ProviderCredential)
        .where(ProviderCredential.tenant_id == tenant, ProviderCredential.provider == PROVIDER)
        .with_for_update()
    ).first()
    if row is None:
        row = ProviderCredential(tenant_id=tenant, provider=PROVIDER, kind="oauth", set_by=set_by)
        session.add(row)
    row.sealed = seal(master_key(), json.dumps(tokens), _aad(tenant, PROVIDER))
    row.suffix, row.account_label = "", account_label(tokens)
    row.last_checked_ok, row.last_check_note = True, "Connected."
    if set_by:
        row.set_by = set_by
    session.flush()


def _load(session: Session, *, lock: bool) -> tuple[ProviderCredential, dict[str, Any]] | None:
    tenant = uuid.UUID(get_settings().tenant_id)
    q = select(ProviderCredential).where(
        ProviderCredential.tenant_id == tenant, ProviderCredential.provider == PROVIDER
    )
    row = session.scalars(q.with_for_update() if lock else q).first()
    if row is None:
        return None
    try:
        return row, json.loads(unseal(master_key(), row.sealed, _aad(tenant, PROVIDER)))
    except (SecretCorrupt, SecretsUnavailable):
        raise CodexAuthError("The saved ChatGPT login can no longer be read. Sign in again.") from None


def refresh(session: Session, transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    found = _load(session, lock=True)
    if found is None:
        raise CodexAuthError("The ChatGPT plan is not connected.")
    row, tokens = found
    c = codex_config()
    with _client(transport) as http:
        r = http.post(
            f"{c.issuer}/oauth/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": tokens["refresh_token"],
                "client_id": c.client_id,
                "scope": "openid profile email offline_access",
            },
        )
    if r.status_code != 200:
        mark_revoked(session)
        session.flush()
        raise CodexAuthError("ChatGPT ended the login. Sign in again from Settings.", revoked=True)
    fresh = _tokens_from(r.json(), tokens)
    save_tokens(session, fresh, set_by="")
    return fresh


def access(session: Session, transport: httpx.BaseTransport | None = None) -> tuple[str, str | None]:
    """A valid access token and the ChatGPT account id, refreshing if it expires within 5 minutes."""
    found = _load(session, lock=False)
    if found is None:
        raise CodexAuthError("The ChatGPT plan is not connected.")
    _row, tokens = found
    if tokens.get("expires_at", 0) - time.time() < 300:
        tokens = refresh(session, transport)
    return tokens["access_token"], tokens.get("account_id")
