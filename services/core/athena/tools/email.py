"""Email through Resend (ADR-0016 reminders): one call, metered, sent at most once per key.

The key resolves at call time (DigitalOcean first, then the console, ADR-0053) and is never logged.
Resend refuses a repeat of the same Idempotency-Key for 24 hours, so a retried sweep cannot send
the same reminder twice.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass

import httpx
from sqlalchemy.orm import Session

from athena.metering.ledger import Usage, capture
from athena.secrets import providers as creds

API = "https://api.resend.com/emails"


class EmailError(Exception):
    pass


@dataclass(frozen=True)
class Email:
    to: list[str]
    subject: str
    text: str
    key: str  # what makes this email unique, e.g. "gate-reminder/<campaign>/<state>/2"


def sender() -> str:
    from athena.config import get_settings

    return get_settings().email_from


def has_key(db: Session) -> bool:
    """Email can be sent: a sender is configured (ATHENA_EMAIL_FROM) and a Resend key is set."""
    return bool(sender()) and creds.resolve(db, "resend") is not None


def send(
    db: Session,
    email: Email,
    *,
    tenant_id: uuid.UUID,
    workspace_id: uuid.UUID | None = None,
    campaign_id: uuid.UUID | None = None,
    transport: httpx.BaseTransport | None = None,
) -> str:
    """Send one email and meter it (ADR-0020); the provider's message id."""
    key = creds.resolve(db, "resend")
    if key is None:
        raise EmailError("No Resend key: add it on Settings, Providers.")
    try:
        with httpx.Client(transport=transport, timeout=20) as http:
            r = http.post(
                API,
                headers={
                    "Authorization": f"Bearer {key.value.get_secret_value()}",
                    "Idempotency-Key": email.key[:256],
                },
                json={"from": sender(), "to": email.to, "subject": email.subject, "text": email.text},
            )
    except httpx.HTTPError as exc:
        raise EmailError(f"Resend could not be reached ({type(exc).__name__}).") from exc
    if r.status_code >= 400:
        try:
            message = str(r.json().get("message") or "")
        except ValueError:
            message = ""
        detail = f": {message[:200]}" if message else ""
        raise EmailError(f"Resend refused the email ({r.status_code}{detail}).")
    price = creds.provider_catalogue()["resend"].price
    capture(
        db,
        Usage(
            idempotency_key=hashlib.sha256(f"email:{email.key}".encode()).hexdigest(),
            tenant_id=tenant_id,
            provider="resend",
            endpoint="emails",
            units=len(email.to),
            unit_type="email",
            cost_usd_micros=round((price.usd if price else 0.0) * 1_000_000 * len(email.to)),
            funding_source="agency",
            workspace_id=workspace_id,
            campaign_id=campaign_id,
        ),
    )
    return str(r.json().get("id") or "")
