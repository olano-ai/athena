"""Settings: provider credentials (ADR-0053). Admin only. Responses never contain a key."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete
from sqlalchemy.orm import Session

from athena import app_settings
from athena.api.deps import Admin, DbSession, actor_label
from athena.config import get_settings
from athena.db.tables import AuditEvent, ProviderCredential
from athena.schemas.api import (
    DeviceLogin,
    DeviceLoginPoll,
    DeviceLoginResult,
    KeyCheck,
    ProviderStatus,
    SetKeyRequest,
    UseKeyRequest,
    WebSearchSettings,
    WebSearchSettingsIn,
)
from athena.secrets import codex
from athena.secrets import providers as creds
from athena.secrets.crypto import SecretsUnavailable
from athena.tools.parallel import ParallelClient, ParallelError

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _web_search(db: Session) -> WebSearchSettings:
    row = app_settings.web_search_row(db)
    return WebSearchSettings(
        order=app_settings.web_search_order(db),
        source="saved" if row else "default",
        has_key=creds.resolve(db, "parallel") is not None,
        updated_by=row.updated_by if row else None,
        updated_at=row.updated_at if row else None,
    )


@router.get("/web-search", response_model=WebSearchSettings)
def get_web_search(db: DbSession, _admin: Admin) -> WebSearchSettings:
    return _web_search(db)


@router.put("/web-search", response_model=WebSearchSettings)
def set_web_search(body: WebSearchSettingsIn, db: DbSession, admin: Admin) -> WebSearchSettings:
    """Free server first, paid key first, or paid key only; null resets to App Platform's default
    (ADR-0057)."""
    actor = actor_label(admin)
    app_settings.save_web_search_order(db, body.order, actor)
    db.add(
        AuditEvent(actor=actor, action="settings.web_search", target="parallel", detail={"order": body.order})
    )
    db.flush()
    return _web_search(db)


def verify_transport() -> httpx.BaseTransport | None:
    """Overridden in tests; None means the real network."""
    return None


Transport = Annotated[httpx.BaseTransport | None, Depends(verify_transport)]


def _can_store() -> bool:
    try:
        creds.master_key()
    except SecretsUnavailable:
        return False
    return True


def _status(db: Session, provider: str) -> ProviderStatus:
    info = creds.provider_catalogue()[provider]
    env = creds.env_value(provider)
    row = creds.stored_row(db, provider)
    readable = row is not None and creds.read_stored(row) is not None
    if readable and row is not None and (row.use_over_env or not env):
        source = "console"
    elif env:
        source = "env"
    else:
        source = "missing"
    note = row.last_check_note if row is not None else None
    if row is not None and not readable:
        note = "This saved key can no longer be read (the server's encryption key changed). Enter it again."
    return ProviderStatus(
        provider=provider,
        label=info.label,
        used_for=info.used_for,
        kind=info.kind,
        env_var=info.env,
        source=source,
        env_set=bool(env),
        env_suffix=creds.mask(env) or None if env else None,
        stored=row is not None,
        stored_readable=readable if row is not None else True,
        use_stored=bool(row is not None and readable and (row.use_over_env or not env)),
        suffix=(row.suffix or None) if row is not None else None,
        set_by=row.set_by if row is not None else None,
        set_at=row.updated_at if row is not None else None,
        checked=(False if row is not None and not readable else row.last_checked_ok)
        if row is not None
        else None,
        check_note=note,
        account_label=row.account_label if row is not None else None,
        keyless=info.keyless is not None,
        can_store=_can_store(),
    )


def _known(provider: str) -> None:
    if provider not in creds.provider_catalogue():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No provider called {provider!r}.")


@router.get("/providers", response_model=list[ProviderStatus])
def list_providers(db: DbSession, _admin: Admin) -> list[ProviderStatus]:
    return [_status(db, p) for p in creds.provider_catalogue()]


@router.put("/providers/{provider}/key", response_model=ProviderStatus)
def set_key(
    provider: str, body: SetKeyRequest, db: DbSession, admin: Admin, transport: Transport
) -> ProviderStatus:
    _known(provider)
    if creds.provider_catalogue()[provider].kind != "api_key":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "This provider connects by signing in, not with a key."
        )
    if not _can_store():
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This server cannot store keys yet (ATHENA_SECRETS_KEY is not set)."
        )
    value = body.value.strip()
    check = creds.check_key(provider, value, transport)
    if check.ok is False:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, check.note + " Nothing was saved.")
    actor = actor_label(admin)
    creds.store(db, provider, value, set_by=actor, verified=bool(check.ok), note=check.note)
    db.add(AuditEvent(actor=actor, action="provider_key.set", target=provider, detail={"checked": check.ok}))
    db.flush()
    return _status(db, provider)


@router.post("/providers/{provider}/test", response_model=KeyCheck)
def test_key(
    provider: str,
    db: DbSession,
    admin: Admin,
    transport: Transport,
    which: Literal["env", "console"] | None = None,
) -> KeyCheck:
    """Check a key with the provider: the one in use, or ``which`` one when both exist."""
    _known(provider)
    if provider == codex.PROVIDER:
        try:
            tokens = codex.refresh(db, transport)
        except codex.CodexAuthError as exc:
            return KeyCheck(ok=False, note=str(exc), source="console")
        db.add(
            AuditEvent(
                actor=actor_label(admin), action="provider_key.test", target=provider, detail={"ok": True}
            )
        )
        return KeyCheck(ok=True, note=f"Signed in as {codex.account_label(tokens)}.", source="console")
    resolved = creds.resolve(db, provider, which)
    if resolved is None and which is None and provider == "parallel":
        try:
            ParallelClient(transport=transport).search("Singapore", ["Singapore"], key=None)
        except ParallelError as exc:
            return KeyCheck(ok=False, note=f"Parallel's free server did not answer: {exc}")
        return KeyCheck(ok=True, note="Parallel's free server answered without a key (lower rate limits).")
    if resolved is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No usable key is set for this provider.")
    check = creds.check_key(provider, resolved.value.get_secret_value(), transport)
    if resolved.source == "console":
        row = creds.stored_row(db, provider)
        if row is not None:
            row.last_checked_ok, row.last_check_note = check.ok, check.note
    db.add(
        AuditEvent(
            actor=actor_label(admin),
            action="provider_key.test",
            target=provider,
            detail={"ok": check.ok, "source": resolved.source},
        )
    )
    return KeyCheck(ok=check.ok, note=check.note, source=resolved.source)


@router.put("/providers/{provider}/use", response_model=ProviderStatus)
def use_key(provider: str, body: UseKeyRequest, db: DbSession, admin: Admin) -> ProviderStatus:
    """Choose between DigitalOcean's key and the one stored in Athena, when both exist."""
    _known(provider)
    row = creds.stored_row(db, provider)
    if body.use == "console" and (row is None or creds.read_stored(row) is None):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "There is no usable key stored in Athena for this provider."
        )
    if body.use == "env" and not creds.env_value(provider):
        raise HTTPException(status.HTTP_409_CONFLICT, "DigitalOcean has no key for this provider.")
    if row is not None:
        row.use_over_env = body.use == "console"
    db.add(
        AuditEvent(
            actor=actor_label(admin), action="provider_key.use", target=provider, detail={"use": body.use}
        )
    )
    db.flush()
    return _status(db, provider)


@router.delete("/providers/{provider}/key", status_code=status.HTTP_204_NO_CONTENT)
def remove_key(provider: str, db: DbSession, admin: Admin) -> None:
    """Forget the key or login stored in Athena. DigitalOcean's key, if any, is used from then on."""
    _known(provider)
    db.execute(
        delete(ProviderCredential).where(
            ProviderCredential.tenant_id == uuid.UUID(get_settings().tenant_id),
            ProviderCredential.provider == provider,
        )
    )
    db.add(AuditEvent(actor=actor_label(admin), action="provider_key.remove", target=provider))


@router.post("/providers/openai_codex/device-login", response_model=DeviceLogin)
def codex_start(_admin: Admin, transport: Transport) -> DeviceLogin:
    if not _can_store():
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This server cannot store logins yet (ATHENA_SECRETS_KEY)."
        )
    try:
        d = codex.start_device_login(transport)
    except codex.CodexAuthError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return DeviceLogin(
        verification_url=d.verification_url,
        user_code=d.user_code,
        device_auth_id=d.device_auth_id,
        interval=d.interval,
    )


@router.post("/providers/openai_codex/device-login/poll", response_model=DeviceLoginResult)
def codex_poll(body: DeviceLoginPoll, db: DbSession, admin: Admin, transport: Transport) -> DeviceLoginResult:
    try:
        tokens = codex.poll_device_login(body.device_auth_id, body.user_code, transport)
    except codex.CodexAuthError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if tokens is None:
        return DeviceLoginResult(status="pending")
    actor = actor_label(admin)
    codex.save_tokens(db, tokens, set_by=actor)
    db.add(
        AuditEvent(
            actor=actor,
            action="provider_login.connect",
            target=codex.PROVIDER,
            detail={"plan": tokens.get("plan")},
        )
    )
    db.flush()
    return DeviceLoginResult(status="connected", provider=_status(db, codex.PROVIDER))
