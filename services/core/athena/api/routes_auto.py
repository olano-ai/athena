"""Auto mode digest (ADR-0034): what auto mode approved, picked and regenerated, per client."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from athena.api.deps import DbSession, SignedIn
from athena.api.routes_clients import find_client
from athena.automode import POLICY
from athena.db.tables import AuditEvent

router = APIRouter(prefix="/api", tags=["auto"])

LABELS = {
    "gate1.approve": "Approved Gate 1",
    "auto.alignment": "Confirmed the alignment",
    "auto.gate2": "Picked posts at Gate 2 for a person to confirm",
    "impact.regenerate": "Regenerated out-of-date pictures",
}


class AutoEvent(BaseModel):
    at: datetime
    what: str
    detail: dict[str, object] = Field(default_factory=dict[str, object])


class AutoDigest(BaseModel):
    client_id: str
    days: int
    events: list[AutoEvent] = Field(default_factory=list[AutoEvent])
    spent_estimate_usd: float = 0.0


@router.get("/clients/{client_id}/auto-digest", response_model=AutoDigest)
def digest(
    client_id: str, db: DbSession, _: SignedIn, days: int = Query(default=7, ge=1, le=90)
) -> AutoDigest:
    ws = find_client(db, client_id)
    since = datetime.now(UTC) - timedelta(days=days)
    rows = db.scalars(
        select(AuditEvent)
        .where(AuditEvent.actor == POLICY, AuditEvent.at >= since)
        .order_by(AuditEvent.at.desc())
        .limit(200)
    )
    events = [
        AutoEvent(at=e.at, what=LABELS.get(e.action, e.action), detail=dict(e.detail or {}))
        for e in rows
        if (e.detail or {}).get("client") == str(ws.id)
    ]
    spent = sum(float(e.detail.get("estimate_usd", e.detail.get("total_usd", 0)) or 0) for e in events)  # type: ignore[arg-type]
    return AutoDigest(client_id=str(ws.id), days=days, events=events, spent_estimate_usd=round(spent, 2))
