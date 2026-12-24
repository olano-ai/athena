"""Settings for webhooks and API keys (ADR-0018). Admin only. Responses never contain a stored secret:
a signing secret or an API key is returned once, when it is made or rotated."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena import api_keys, app_settings, webhooks
from athena.api.deps import Admin, DbSession, actor_label
from athena.config import get_settings
from athena.db.tables import ApiKey, AuditEvent, WebhookDelivery, WebhookEndpoint, Workspace
from athena.schemas.integrations import (
    ApiKeyCreated,
    ApiKeyIn,
    ApiKeyOut,
    EventInfo,
    IntegrationsIn,
    IntegrationsStatus,
    ScopeInfo,
    WebhookAttempt,
    WebhookDeliveryOut,
    WebhookEndpointCreated,
    WebhookEndpointIn,
    WebhookEndpointOut,
    WebhookEndpointPatch,
)
from athena.secrets.crypto import SecretsUnavailable
from athena.secrets.providers import master_key
from athena.tools.fetch import FetchBlocked, FetchFailed, Resolver, SafeFetcher, check_url, system_resolver

router = APIRouter(prefix="/api/settings", tags=["integrations"])


def resolver() -> Resolver:
    """Overridden in tests; the real name lookup otherwise."""
    return system_resolver


def fetcher() -> SafeFetcher:
    """Overridden in tests with a fake transport."""
    return SafeFetcher(timeout_s=webhooks.TIMEOUT_S, max_bytes=webhooks.MAX_BODY)


Lookup = Annotated[Resolver, Depends(resolver)]
Poster = Annotated[SafeFetcher, Depends(fetcher)]


def _can_store() -> bool:
    try:
        master_key()
    except SecretsUnavailable:
        return False
    return True


def _need_store() -> None:
    if not _can_store():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Athena cannot keep a signing secret yet: the server's encryption key "
            "(ATHENA_SECRETS_KEY) is not set.",
        )


# --- the switches -------------------------------------------------------------------------------


def _status(db: Session) -> IntegrationsStatus:
    row = app_settings.saved(db, webhooks.ENABLED_KEY) or app_settings.saved(db, api_keys.ENABLED_KEY)
    return IntegrationsStatus(
        webhooks_enabled=webhooks.enabled(db),
        public_api_enabled=api_keys.enabled(db),
        can_store_secrets=_can_store(),
        events=[EventInfo(name=n, help=webhooks.EVENT_HELP[n]) for n in webhooks.EVENTS],
        scopes=[ScopeInfo(name=n, help=h) for n, h in api_keys.SCOPES.items()],
        updated_by=row.updated_by if row else None,
    )


@router.get("/integrations", response_model=IntegrationsStatus)
def get_integrations(db: DbSession, _admin: Admin) -> IntegrationsStatus:
    return _status(db)


@router.put("/integrations", response_model=IntegrationsStatus)
def set_integrations(body: IntegrationsIn, db: DbSession, admin: Admin) -> IntegrationsStatus:
    """Switch webhooks and the public API on or off. Both start off until the owner decides."""
    actor = actor_label(admin)
    for key, value in (
        (webhooks.ENABLED_KEY, body.webhooks_enabled),
        (api_keys.ENABLED_KEY, body.public_api_enabled),
    ):
        if value is None:
            continue
        app_settings.save(db, key, value, actor)
        db.add(AuditEvent(actor=actor, action="settings.integrations", target=key, detail={"enabled": value}))
    db.flush()
    return _status(db)


# --- webhook endpoints --------------------------------------------------------------------------


def _endpoint_out(db: Session, ep: WebhookEndpoint) -> WebhookEndpointOut:
    ws = db.get(Workspace, ep.workspace_id)
    last = db.scalars(
        select(WebhookDelivery)
        .where(WebhookDelivery.endpoint_id == ep.id)
        .order_by(WebhookDelivery.created_at.desc())
        .limit(1)
    ).first()
    return WebhookEndpointOut(
        id=ep.id,
        workspace_id=ep.workspace_id,
        workspace_name=ws.name if ws else "",
        url=ep.url,
        label=ep.label,
        events=list(ep.events),
        active=ep.active,
        secret_suffix=ep.secret_suffix,
        created_by=ep.created_by,
        created_at=ep.created_at,
        last_delivery_status=last.status if last else None,  # type: ignore[arg-type]
        last_delivery_at=last.created_at if last else None,
    )


def _checked_events(events: list[str]) -> list[str]:
    bad = [e for e in events if e not in webhooks.EVENTS]
    if bad:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{bad[0]!r} is not an event Athena sends. The events are: {', '.join(webhooks.EVENTS)}.",
        )
    return sorted(set(events))


def _checked_url(url: str, lookup: Resolver) -> str:
    url = url.strip()
    try:
        check_url(url, lookup)
    except FetchBlocked as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Athena will not post to that address: {exc}. Use the public https address of your receiver.",
        ) from exc
    except FetchFailed as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"That address cannot be reached: {exc}."
        ) from exc
    return url


def _endpoint(db: Session, endpoint_id: uuid.UUID) -> WebhookEndpoint:
    ep = db.get(WebhookEndpoint, endpoint_id)
    if ep is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That webhook endpoint no longer exists.")
    return ep


@router.get("/webhooks", response_model=list[WebhookEndpointOut])
def list_endpoints(
    db: DbSession, _admin: Admin, workspace_id: uuid.UUID | None = None
) -> list[WebhookEndpointOut]:
    q = select(WebhookEndpoint).order_by(WebhookEndpoint.created_at)
    if workspace_id:
        q = q.where(WebhookEndpoint.workspace_id == workspace_id)
    return [_endpoint_out(db, ep) for ep in db.scalars(q)]


@router.post("/webhooks", response_model=WebhookEndpointCreated, status_code=status.HTTP_201_CREATED)
def create_endpoint(
    body: WebhookEndpointIn, db: DbSession, admin: Admin, lookup: Lookup
) -> WebhookEndpointCreated:
    _need_store()
    ws = db.get(Workspace, body.workspace_id)
    if ws is None or ws.archived:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Choose one of the agency's clients.")
    url = _checked_url(body.url, lookup)
    events = _checked_events(body.events)
    actor = actor_label(admin)
    secret = webhooks.new_secret()
    endpoint_id = uuid.uuid4()
    tenant = uuid.UUID(get_settings().tenant_id)
    ep = WebhookEndpoint(
        id=endpoint_id,
        tenant_id=tenant,
        workspace_id=ws.id,
        url=url,
        label=body.label.strip() or ws.name,
        events=events,
        secret_sealed=webhooks.seal_secret(tenant, endpoint_id, secret),
        secret_suffix=secret[-4:],
        created_by=actor,
    )
    db.add(ep)
    db.add(AuditEvent(actor=actor, action="webhook.create", target=str(endpoint_id), detail={"url": url}))
    db.flush()
    return WebhookEndpointCreated(**_endpoint_out(db, ep).model_dump(), secret=secret)


@router.patch("/webhooks/{endpoint_id}", response_model=WebhookEndpointOut)
def update_endpoint(
    endpoint_id: uuid.UUID, body: WebhookEndpointPatch, db: DbSession, admin: Admin, lookup: Lookup
) -> WebhookEndpointOut:
    ep = _endpoint(db, endpoint_id)
    if body.url is not None:
        ep.url = _checked_url(body.url, lookup)
    if body.label is not None:
        ep.label = body.label.strip() or ep.label
    if body.events is not None:
        ep.events = _checked_events(body.events)
    if body.active is not None:
        ep.active = body.active
    db.add(AuditEvent(actor=actor_label(admin), action="webhook.update", target=str(ep.id), detail=None))
    db.flush()
    return _endpoint_out(db, ep)


@router.delete("/webhooks/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_endpoint(endpoint_id: uuid.UUID, db: DbSession, admin: Admin) -> None:
    ep = _endpoint(db, endpoint_id)
    db.add(AuditEvent(actor=actor_label(admin), action="webhook.delete", target=str(ep.id), detail=None))
    db.delete(ep)
    db.flush()


@router.post("/webhooks/{endpoint_id}/rotate-secret", response_model=WebhookEndpointCreated)
def rotate_secret(endpoint_id: uuid.UUID, db: DbSession, admin: Admin) -> WebhookEndpointCreated:
    """A new signing secret; the old one stops signing at once. Shown once."""
    _need_store()
    ep = _endpoint(db, endpoint_id)
    secret = webhooks.new_secret()
    ep.secret_sealed = webhooks.seal_secret(ep.tenant_id, ep.id, secret)
    ep.secret_suffix = secret[-4:]
    db.add(AuditEvent(actor=actor_label(admin), action="webhook.rotate", target=str(ep.id), detail=None))
    db.flush()
    return WebhookEndpointCreated(**_endpoint_out(db, ep).model_dump(), secret=secret)


@router.post("/webhooks/{endpoint_id}/test", response_model=WebhookDeliveryOut)
def test_endpoint(endpoint_id: uuid.UUID, db: DbSession, _admin: Admin, post: Poster) -> WebhookDeliveryOut:
    """Send one test event now and say what happened. Not retried."""
    ep = _endpoint(db, endpoint_id)
    _need_store()
    # A test is a real outbound request, so it obeys the same switches as every other delivery.
    if not webhooks.enabled(db):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Webhooks are switched off, so nothing is sent. Switch them on in Settings, then try again.",
        )
    if not ep.active:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "That endpoint is switched off. Switch it on before sending a test."
        )
    return _delivery_out(webhooks.send_test(db, ep, post))


# --- the delivery log ---------------------------------------------------------------------------


def _delivery_out(d: WebhookDelivery) -> WebhookDeliveryOut:
    return WebhookDeliveryOut(
        id=d.id,
        endpoint_id=d.endpoint_id,
        event_id=d.event_id,
        event=d.event,
        status=d.status,  # type: ignore[arg-type]
        attempts=d.attempts,
        next_attempt_at=d.next_attempt_at,
        last_status=d.last_status,
        last_error=d.last_error,
        created_at=d.created_at,
        delivered_at=d.delivered_at,
        replay_of=d.replay_of,
        payload=d.payload,
        attempt_log=[WebhookAttempt.model_validate(a) for a in d.attempt_log],
    )


@router.get("/webhook-deliveries", response_model=list[WebhookDeliveryOut])
def delivery_log(
    db: DbSession,
    _admin: Admin,
    endpoint_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[WebhookDeliveryOut]:
    q = select(WebhookDelivery).order_by(WebhookDelivery.created_at.desc()).limit(limit)
    if endpoint_id:
        q = q.where(WebhookDelivery.endpoint_id == endpoint_id)
    return [_delivery_out(d) for d in db.scalars(q)]


@router.post("/webhook-deliveries/{delivery_id}/replay", response_model=WebhookDeliveryOut)
def replay_delivery(delivery_id: uuid.UUID, db: DbSession, admin: Admin) -> WebhookDeliveryOut:
    """Send the same event again, signed afresh. The worker posts it within the minute."""
    d = db.get(WebhookDelivery, delivery_id)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That delivery no longer exists.")
    ep = db.get(WebhookEndpoint, d.endpoint_id)
    if ep is None or not ep.active:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "That endpoint is switched off. Switch it on before replaying."
        )
    copy = webhooks.replay(db, d)
    db.add(AuditEvent(actor=actor_label(admin), action="webhook.replay", target=str(d.id), detail=None))
    return _delivery_out(copy)


# --- API keys -----------------------------------------------------------------------------------


def _key_out(db: Session, k: ApiKey) -> ApiKeyOut:
    ws = db.get(Workspace, k.workspace_id) if k.workspace_id else None
    return ApiKeyOut(
        id=k.id,
        name=k.name,
        prefix=k.prefix,
        workspace_id=k.workspace_id,
        workspace_name=ws.name if ws else None,
        scopes=list(k.scopes),
        rate_limit_per_min=k.rate_limit_per_min,
        created_by=k.created_by,
        created_at=k.created_at,
        last_used_at=k.last_used_at,
        revoked_at=k.revoked_at,
    )


def _key(db: Session, key_id: uuid.UUID) -> ApiKey:
    k = db.get(ApiKey, key_id)
    if k is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That API key no longer exists.")
    return k


@router.get("/api-keys", response_model=list[ApiKeyOut])
def list_keys(db: DbSession, _admin: Admin) -> list[ApiKeyOut]:
    return [_key_out(db, k) for k in db.scalars(select(ApiKey).order_by(ApiKey.created_at))]


@router.post("/api-keys", response_model=ApiKeyCreated, status_code=status.HTTP_201_CREATED)
def create_key(body: ApiKeyIn, db: DbSession, admin: Admin) -> ApiKeyCreated:
    bad = [s for s in body.scopes if s not in api_keys.SCOPES]
    if bad:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{bad[0]!r} is not a scope. The scopes are: {', '.join(api_keys.SCOPES)}.",
        )
    if body.workspace_id is not None:
        ws = db.get(Workspace, body.workspace_id)
        if ws is None or ws.archived:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, "Choose one of the agency's clients, or every client."
            )
    actor = actor_label(admin)
    row, key = api_keys.create(
        db,
        name=body.name.strip(),
        scopes=body.scopes,
        workspace_id=body.workspace_id,
        rate_limit_per_min=body.rate_limit_per_min,
        created_by=actor,
    )
    db.add(AuditEvent(actor=actor, action="api_key.create", target=str(row.id), detail={"name": row.name}))
    return ApiKeyCreated(**_key_out(db, row).model_dump(), key=key)


@router.post("/api-keys/{key_id}/rotate", response_model=ApiKeyCreated)
def rotate_key(key_id: uuid.UUID, db: DbSession, admin: Admin) -> ApiKeyCreated:
    """A new secret under the same name and scopes. The old secret stops working at once."""
    row = _key(db, key_id)
    if row.revoked_at is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "That key was revoked and stays revoked. Create a new key instead of rotating this one.",
        )
    key = api_keys.rotate(db, row)
    db.add(AuditEvent(actor=actor_label(admin), action="api_key.rotate", target=str(row.id), detail=None))
    return ApiKeyCreated(**_key_out(db, row).model_dump(), key=key)


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_key(key_id: uuid.UUID, db: DbSession, admin: Admin) -> None:
    from datetime import UTC, datetime

    row = _key(db, key_id)
    row.revoked_at = row.revoked_at or datetime.now(UTC)
    db.add(AuditEvent(actor=actor_label(admin), action="api_key.revoke", target=str(row.id), detail=None))
    db.flush()
