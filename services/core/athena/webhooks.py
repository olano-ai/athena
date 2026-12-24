"""Outbound webhooks (ADR-0018): per-client endpoints, signed thin payloads, retries, a delivery log.

Events are written to ``webhook_delivery`` in the same transaction as the change that caused them (a
transactional outbox), so an event is never lost and never sent for a change that rolled back. A
worker sweep posts due deliveries; a failed one is tried again with growing waits for up to 24 hours,
and every attempt is kept on the delivery. A person can replay any delivery from Settings.

Payloads are thin: ids and state only, never content. Fetch the details through the API.

Signing. Each endpoint has a secret (``whsec_…``), shown once. A request carries

    Athena-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<raw body>" under the secret>

To verify, in Python:

    import hashlib, hmac, time
    def verify(secret: str, header: str, body: bytes, tolerance: int = 300) -> bool:
        parts = dict(p.split("=", 1) for p in header.split(","))
        t, v1 = parts["t"], parts["v1"]
        if abs(time.time() - int(t)) > tolerance:
            return False
        expected = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, v1)

Webhooks are switched off until the owner turns them on (ADR-0032 deferred them): while off, no event
is recorded or sent.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from athena import app_settings
from athena.config import get_settings
from athena.db.tables import (
    AuditEvent,
    Budget,
    Campaign,
    PipelineRun,
    WebhookDelivery,
    WebhookEndpoint,
    Workspace,
)
from athena.metering.ledger import check_campaign, check_workspace_month, month_key
from athena.secrets.crypto import seal, unseal
from athena.secrets.providers import master_key
from athena.tools.fetch import FetchBlocked, FetchFailed, SafeFetcher

log = logging.getLogger(__name__)

ENABLED_KEY = "webhooks.enabled"
EVENTS: Final = (
    "run.state_changed",
    "gate.awaiting_decision",
    "asset.ready",
    "asset.needs_attention",
    "export.ready",
    "budget.low",  # ADR-0018 says credits.low; there are no credits (ADR-0032), the word is budget
)
EVENT_HELP: Final = {
    "run.state_changed": "A campaign or post set moved to a new state.",
    "gate.awaiting_decision": "Something is waiting for a person's decision.",
    "asset.ready": "A picture or clip passed its checks.",
    "asset.needs_attention": "A picture or clip could not be made right and needs a person.",
    "export.ready": "A package of approved posts is ready to download.",
    "budget.low": "Spend passed a client or campaign budget's alert share.",
}
GATE_STATES: Final = frozenset(
    {
        "awaiting_alignment",
        "awaiting_strategy_pick",
        "awaiting_gate_1",
        "awaiting_gate_2",
        "review",
        "awaiting_review",
    }
)
BACKOFF_S: Final = (60, 300, 900, 3600, 7200, 14400, 28800, 28800)  # waits after attempts 1 to 8
LIFETIME = timedelta(hours=24)
TIMEOUT_S = 10.0
MAX_BODY = 64 * 1024
LOG_KEEP = 20
TOLERANCE_S = 300


# --- switch ---------------------------------------------------------------------------------


def enabled(db: Session) -> bool:
    row = app_settings.saved(db, ENABLED_KEY)
    return bool(row.value) if row is not None else get_settings().webhooks_enabled


# --- signing --------------------------------------------------------------------------------


def new_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(32)


def sign(secret: str, body: bytes, at: int) -> str:
    mac = hmac.new(secret.encode(), f"{at}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={at},v1={mac}"


def verify(
    secret: str, header: str, body: bytes, *, now: int | None = None, tolerance: int = TOLERANCE_S
) -> bool:
    """What a receiver does. Used by the tests as the reference implementation."""
    try:
        parts = dict(p.split("=", 1) for p in header.split(","))
        at = int(parts["t"])
        given = parts["v1"]
    except (KeyError, ValueError):
        return False
    if abs((now if now is not None else int(time.time())) - at) > tolerance:
        return False
    return hmac.compare_digest(sign(secret, body, at).split("v1=", 1)[1], given)


def _aad(tenant_id: uuid.UUID, endpoint_id: uuid.UUID) -> bytes:
    return f"athena:webhook_endpoint:{tenant_id}:{endpoint_id}".encode()


def seal_secret(tenant_id: uuid.UUID, endpoint_id: uuid.UUID, value: str) -> bytes:
    return seal(master_key(), value, _aad(tenant_id, endpoint_id))


def read_secret(endpoint: WebhookEndpoint) -> str:
    return unseal(master_key(), endpoint.secret_sealed, _aad(endpoint.tenant_id, endpoint.id))


# --- recording events -----------------------------------------------------------------------


def body_of(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def emit(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID,
    event: str,
    data: dict[str, Any],
    now: datetime | None = None,
) -> int:
    """Owe ``event`` to every active endpoint of the client that wants it. Returns how many."""
    if event not in EVENTS or not enabled(db):
        return 0
    now = now or datetime.now(UTC)
    endpoints = db.scalars(
        select(WebhookEndpoint).where(WebhookEndpoint.workspace_id == workspace_id, WebhookEndpoint.active)
    ).all()
    event_id = uuid.uuid4()
    payload = {
        "id": str(event_id),
        "type": event,
        "created_at": now.isoformat(),
        "workspace_id": str(workspace_id),
        "data": data,
    }
    count = 0
    for ep in endpoints:
        if ep.events and event not in ep.events:
            continue
        db.add(
            WebhookDelivery(
                endpoint_id=ep.id,
                tenant_id=tenant_id,
                workspace_id=workspace_id,
                event_id=event_id,
                event=event,
                payload=payload,
                status="pending",
                next_attempt_at=now,
                expires_at=now + LIFETIME,
            )
        )
        count += 1
    if count:
        db.flush()
    return count


def on_transition(
    db: Session, run_id: uuid.UUID, event: str, frm: str, to: str, data: dict[str, Any] | None
) -> None:
    """Called by the run engine for every transition, inside its transaction. Never raises: a webhook
    problem must not stop a run, so it runs in a savepoint and any failure is logged and dropped."""
    try:
        if not enabled(db):  # the usual case: one cheap read, no savepoint
            return
        with db.begin_nested():
            run = db.get(PipelineRun, run_id)
            if run is None or run.workspace_id is None:
                return
            tenant, workspace = run.tenant_id, run.workspace_id
            if event.startswith("item."):
                item = {"run_id": str(run_id), "work_item_id": (data or {}).get("work_item_id"), "state": to}
                if to == "ready":
                    emit(db, tenant_id=tenant, workspace_id=workspace, event="asset.ready", data=item)
                elif to in ("needs_attention", "blocked"):
                    emit(
                        db, tenant_id=tenant, workspace_id=workspace, event="asset.needs_attention", data=item
                    )
                return
            emit(
                db,
                tenant_id=tenant,
                workspace_id=workspace,
                event="run.state_changed",
                data={"run_id": str(run_id), "kind": run.kind, "from_state": frm, "to_state": to},
            )
            if to in GATE_STATES:
                gate = {"run_id": str(run_id), "gate": to}
                emit(db, tenant_id=tenant, workspace_id=workspace, event="gate.awaiting_decision", data=gate)
            if event == "export_ready":
                emit(
                    db,
                    tenant_id=tenant,
                    workspace_id=workspace,
                    event="export.ready",
                    data={"run_id": str(run_id)},
                )
    except Exception:  # noqa: BLE001 - see the docstring
        log.warning("webhook events for run %s were not recorded", run_id, exc_info=True)


BUDGET_ALERT = "webhook.budget_low"


def budget_events(db: Session, now: datetime | None = None) -> int:
    """``budget.low`` once per budget and amount when spend passes its alert share."""
    if not enabled(db):
        return 0
    now = now or datetime.now(UTC)
    month = month_key(now)
    sent = 0
    for b in db.scalars(select(Budget).where(Budget.scope.in_(("workspace_month", "campaign")))):
        ws = db.get(Workspace, b.workspace_id)
        if ws is None or ws.archived:
            continue
        if b.scope == "workspace_month":
            if b.period != month:
                continue
            check = check_workspace_month(db, ws.id, month, 0)
            scope_data = {"scope": "client_month", "period": month}
        else:
            try:
                camp = db.get(Campaign, uuid.UUID(b.period))
            except ValueError:
                camp = None
            if camp is None or camp.deleted_at is not None:
                continue
            check = check_campaign(db, ws.id, camp.id, camp.run_id, 0)
            scope_data = {"scope": "campaign", "campaign_id": str(camp.id)}
        if not check.soft_alert or check.budget_usd_micros is None:
            continue
        key = f"{b.id}:{b.amount_usd_micros}:{b.soft_alert_pct}"
        if db.scalars(
            select(AuditEvent).where(AuditEvent.action == BUDGET_ALERT, AuditEvent.target == key)
        ).first():
            continue
        data = {**scope_data, "alert_pct": b.soft_alert_pct}
        sent += emit(db, tenant_id=ws.tenant_id, workspace_id=ws.id, event="budget.low", data=data, now=now)
        db.add(AuditEvent(actor="athena", action=BUDGET_ALERT, target=key, detail=data))
    db.flush()
    return sent


# --- delivering -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Attempt:
    ok: bool
    status: int | None
    error: str | None
    permanent: bool = False


def _post(fetcher: SafeFetcher, endpoint: WebhookEndpoint, delivery: WebhookDelivery, at: int) -> Attempt:
    body = body_of(delivery.payload)
    headers = {
        "Content-Type": "application/json",
        "Athena-Signature": sign(read_secret(endpoint), body, at),
        "Athena-Event": delivery.event,
        "Athena-Event-Id": str(delivery.event_id),
        "Athena-Delivery": str(delivery.id),
    }
    try:
        r = fetcher.post(endpoint.url, body, headers)
    except FetchBlocked as exc:  # an address we never send to: retrying cannot fix it
        return Attempt(False, None, f"Not sent: {exc}", permanent=True)
    except FetchFailed as exc:
        return Attempt(False, None, f"No answer: {exc}")
    if 200 <= r.status < 300:
        return Attempt(True, r.status, None)
    return Attempt(False, r.status, f"The endpoint answered {r.status}")


def attempt_delivery(
    db: Session,
    delivery: WebhookDelivery,
    fetcher: SafeFetcher,
    *,
    now: datetime | None = None,
    retry: bool = True,
) -> WebhookDelivery:
    """One attempt, recorded on the delivery: done, due again after a wait, or failed for good."""
    now = now or datetime.now(UTC)
    endpoint = db.get(WebhookEndpoint, delivery.endpoint_id)
    started = time.monotonic()
    if endpoint is None or not endpoint.active:
        result = Attempt(False, None, "The endpoint is switched off or deleted", permanent=True)
    else:
        try:
            # Signed with the clock at the moment of sending, not the sweep's start: a slow batch
            # must not carry timestamps a receiver's replay tolerance would reject.
            result = _post(fetcher, endpoint, delivery, int(datetime.now(UTC).timestamp()))
        except Exception as exc:  # noqa: BLE001 - e.g. the secret no longer reads; say so, do not loop
            result = Attempt(
                False, None, f"Could not sign the request ({type(exc).__name__})", permanent=True
            )
    delivery.attempts += 1
    delivery.last_status, delivery.last_error = result.status, result.error
    entry = {
        "at": now.isoformat(),
        "status": result.status,
        "error": result.error,
        "ms": round((time.monotonic() - started) * 1000),
    }
    delivery.attempt_log = [*delivery.attempt_log, entry][-LOG_KEEP:]
    if result.ok:
        delivery.status, delivery.delivered_at, delivery.next_attempt_at = "succeeded", now, None
    else:
        wait = BACKOFF_S[delivery.attempts - 1] if delivery.attempts <= len(BACKOFF_S) else None
        due = now + timedelta(seconds=wait) if wait is not None else None
        if result.permanent or not retry or due is None or due > delivery.expires_at:
            delivery.status, delivery.next_attempt_at = "failed", None
        else:
            delivery.status, delivery.next_attempt_at = "pending", due
    db.flush()
    return delivery


def _send_if_due(db: Session, d: WebhookDelivery, fetcher: SafeFetcher, now: datetime) -> None:
    if d.expires_at < now:
        d.status, d.next_attempt_at, d.last_error = "failed", None, "Not delivered within 24 hours"
        return
    attempt_delivery(db, d, fetcher, now=now)


def process_due(
    db: Session, fetcher: SafeFetcher | None = None, *, now: datetime | None = None, limit: int = 50
) -> int:
    """Post every delivery that is due, in the caller's transaction. Rows are locked with SKIP LOCKED so
    two workers never send twice. The worker uses ``sweep`` instead, which commits after each one."""
    if not enabled(db):
        return 0
    now = now or datetime.now(UTC)
    fetcher = fetcher or SafeFetcher(timeout_s=TIMEOUT_S, max_bytes=MAX_BODY)
    due = db.scalars(
        select(WebhookDelivery)
        .where(WebhookDelivery.status == "pending", WebhookDelivery.next_attempt_at <= now)
        .order_by(WebhookDelivery.next_attempt_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    for d in due:
        _send_if_due(db, d, fetcher, now)
    db.flush()
    return len(due)


def sweep(
    factory: sessionmaker[Session],
    fetcher: SafeFetcher | None = None,
    *,
    now: datetime | None = None,
    limit: int = 50,
) -> tuple[int, int]:
    """The worker's minute: budget alerts, then each due delivery in its own short transaction.

    A delivery's result is committed as soon as it is posted, so a crash or a failure part-way never
    makes the next minute re-post what already went out, and no row stays locked while others are sent.
    """
    now = now or datetime.now(UTC)
    with factory.begin() as db:
        alerts = budget_events(db, now)
        if not enabled(db):
            return alerts, 0
        ids = db.scalars(
            select(WebhookDelivery.id)
            .where(WebhookDelivery.status == "pending", WebhookDelivery.next_attempt_at <= now)
            .order_by(WebhookDelivery.next_attempt_at)
            .limit(limit)
        ).all()
    fetcher = fetcher or SafeFetcher(timeout_s=TIMEOUT_S, max_bytes=MAX_BODY)
    sent = 0
    for delivery_id in ids:
        try:
            with factory.begin() as db:
                d = db.scalars(
                    select(WebhookDelivery)
                    .where(
                        WebhookDelivery.id == delivery_id,
                        WebhookDelivery.status == "pending",
                        WebhookDelivery.next_attempt_at <= now,
                    )
                    .with_for_update(skip_locked=True)
                ).first()
                if d is None:  # another worker has it, or it is already done
                    continue
                _send_if_due(db, d, fetcher, now)
                sent += 1
        except Exception:  # noqa: BLE001 - one bad delivery must not stop the rest
            log.exception("webhook delivery %s could not be recorded", delivery_id)
    return alerts, sent


def replay(db: Session, delivery: WebhookDelivery, *, now: datetime | None = None) -> WebhookDelivery:
    """A fresh delivery of the same event (same event id, new signature), for a person who asked."""
    now = now or datetime.now(UTC)
    copy = WebhookDelivery(
        endpoint_id=delivery.endpoint_id,
        tenant_id=delivery.tenant_id,
        workspace_id=delivery.workspace_id,
        event_id=delivery.event_id,
        event=delivery.event,
        payload=delivery.payload,
        status="pending",
        next_attempt_at=now,
        expires_at=now + LIFETIME,
        replay_of=delivery.id,
    )
    db.add(copy)
    db.flush()
    return copy


def send_test(
    db: Session, endpoint: WebhookEndpoint, fetcher: SafeFetcher | None = None, *, now: datetime | None = None
) -> WebhookDelivery:
    """One test event, sent now and not retried, so a person sees at once whether the endpoint works."""
    now = now or datetime.now(UTC)
    event_id = uuid.uuid4()
    delivery = WebhookDelivery(
        endpoint_id=endpoint.id,
        tenant_id=endpoint.tenant_id,
        workspace_id=endpoint.workspace_id,
        event_id=event_id,
        event="webhook.test",
        payload={
            "id": str(event_id),
            "type": "webhook.test",
            "created_at": now.isoformat(),
            "workspace_id": str(endpoint.workspace_id),
            "data": {"message": "This is a test from Athena."},
        },
        status="pending",
        next_attempt_at=now,
        expires_at=now + LIFETIME,
    )
    db.add(delivery)
    db.flush()
    return attempt_delivery(
        db, delivery, fetcher or SafeFetcher(timeout_s=TIMEOUT_S, max_bytes=MAX_BODY), now=now, retry=False
    )
