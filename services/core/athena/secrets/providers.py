"""Provider credentials: where each comes from, and checking a key before it is stored (ADR-0053)."""

from __future__ import annotations

import base64
import os
import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import httpx
import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.config import find_upwards, get_settings
from athena.db.tables import ProviderCredential
from athena.secrets.crypto import SecretCorrupt, SecretsUnavailable, parse_master_key, seal, unseal


class Verify(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    url: str
    header: str
    prefix: str = ""
    extra: dict[str, str] = {}
    method: Literal["GET", "POST"] = "GET"
    json_body: dict[str, Any] | None = Field(default=None, alias="json")
    ok: list[int] = []  # statuses that mean "accepted"; empty means any 2xx
    cost: str | None = None  # what one check costs, when it is not free
    basic: bool = False  # HTTP Basic: the value is LOGIN:PASSWORD and is sent base64-encoded


class Price(BaseModel):
    """What one unit costs, from the provider's pricing page on the date checked (CLAUDE.md rule 10)."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    unit: str
    usd: float
    checked: str


class ProviderInfo(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    label: str
    used_for: str
    kind: Literal["api_key", "oauth"] = "api_key"
    env: str | None = None  # the App Platform variable for this key (ADR-0053)
    # For a login and password (HTTP Basic): the login's variable; ``env`` then holds the password,
    # and the key is read as LOGIN:PASSWORD, the form staff paste in Settings.
    login_env: str | None = None
    endpoints: dict[str, str] = {}  # named endpoints, so their paths live in config (CLAUDE.md rule 10)
    verify: Verify | None = None
    keyless: str | None = None  # a free endpoint that works without any key, if the provider has one
    price: Price | None = None  # for tools metered per unit (crawl credits and the like)
    # ADR-0059: a free-tier account, which routing may try without a saved key. Whether a provider
    # trains on what it is sent is recorded in the comments and docs/compliance only (ADR-0077).
    free_tier: bool = False
    terms_checked: str | None = None  # when the provider's data terms were last read (CLAUDE.md rule 10)


@lru_cache
def provider_catalogue() -> dict[str, ProviderInfo]:
    path = Path(os.environ.get("ATHENA_PROVIDERS_CONFIG") or find_upwards("config/providers.yaml"))
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {k: ProviderInfo.model_validate(v) for k, v in (raw.get("providers") or {}).items()}


def master_key() -> bytes:
    encoded = get_settings().secrets_key
    if not encoded:
        raise SecretsUnavailable("ATHENA_SECRETS_KEY is not set")
    return parse_master_key(encoded)


def _aad(tenant_id: uuid.UUID, provider: str) -> bytes:
    return f"athena:provider_credential:{tenant_id}:{provider}".encode()


def mask(value: str) -> str:
    return value[-4:] if len(value) >= 12 else ""


@dataclass(frozen=True)
class Resolved:
    source: Literal["env", "console"]
    value: SecretStr


def env_value(provider: str) -> str:
    info = provider_catalogue()[provider]
    value = os.environ.get(info.env, "").strip() if info.env else ""
    if info.login_env:
        login = os.environ.get(info.login_env, "").strip()
        return f"{login}:{value}" if login and value else ""
    return value


def stored_row(session: Session, provider: str) -> ProviderCredential | None:
    tenant = uuid.UUID(get_settings().tenant_id)
    return session.scalars(
        select(ProviderCredential).where(
            ProviderCredential.tenant_id == tenant, ProviderCredential.provider == provider
        )
    ).first()


def read_stored(row: ProviderCredential) -> str | None:
    """The stored value, or None if it cannot be read (no master key, or the key changed)."""
    try:
        return unseal(master_key(), row.sealed, _aad(row.tenant_id, row.provider))
    except (SecretsUnavailable, SecretCorrupt):
        return None


def resolve(
    session: Session, provider: str, which: Literal["env", "console"] | None = None
) -> Resolved | None:
    """The key to use for a provider (ADR-0053, amended): the key stored in Athena when staff chose
    it or DigitalOcean has none, otherwise DigitalOcean's. ``which`` forces one of the two.

    Call only from inside a provider client, at call time. Never log the value or put it in a prompt.
    """
    env = env_value(provider)
    row = stored_row(session, provider)
    stored = read_stored(row) if row is not None else None
    if which == "env":
        return Resolved("env", SecretStr(env)) if env else None
    if which == "console":
        return Resolved("console", SecretStr(stored)) if stored else None
    if stored and row is not None and (row.use_over_env or not env):
        return Resolved("console", SecretStr(stored))
    if env:
        return Resolved("env", SecretStr(env))
    return None


def store(
    session: Session, provider: str, value: str, *, set_by: str, verified: bool, note: str | None
) -> None:
    tenant = uuid.UUID(get_settings().tenant_id)
    sealed = seal(master_key(), value, _aad(tenant, provider))
    row = session.scalars(
        select(ProviderCredential)
        .where(ProviderCredential.tenant_id == tenant, ProviderCredential.provider == provider)
        .with_for_update()
    ).first()
    if row is None:
        row = ProviderCredential(tenant_id=tenant, provider=provider, kind="api_key")
        session.add(row)
    row.sealed, row.suffix, row.set_by = sealed, mask(value), set_by
    row.use_over_env = True  # adding a key here means "use this one"; staff can switch back
    row.last_checked_ok, row.last_check_note = (True if verified else None), note
    session.flush()


@dataclass(frozen=True)
class Check:
    ok: bool | None  # True works, False rejected by the provider, None could not tell
    note: str


def check_key(provider: str, value: str, transport: httpx.BaseTransport | None = None) -> Check:
    info = provider_catalogue()[provider]
    if info.verify is None:
        return Check(None, f"Saved. {info.label} has no way to check a key, so it was not tested.")
    v = info.verify
    sent = base64.b64encode(value.encode()).decode() if v.basic else value
    headers = {v.header: v.prefix + sent, **v.extra}
    try:
        with httpx.Client(transport=transport, timeout=20.0) as client:
            status = client.request(v.method, v.url, headers=headers, json=v.json_body).status_code
    except httpx.HTTPError:
        return Check(None, f"Could not reach {info.label} to check the key. Try again in a minute.")
    cost = f" (The check was {v.cost}.)" if v.cost else ""
    if status in (401, 403):
        return Check(False, f"{info.label} rejected this key.{cost}")
    if status in v.ok if v.ok else 200 <= status < 300:
        return Check(True, f"{info.label} accepted the key.{cost}")
    if status == 429:
        return Check(None, f"{info.label} is rate-limiting this key right now; it could not be checked.")
    return Check(None, f"{info.label} answered {status}; the key could not be checked.{cost}")
