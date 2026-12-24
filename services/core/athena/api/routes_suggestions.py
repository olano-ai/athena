"""Next steps for a client, and what each person told the companion about them (ADR-0073)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from athena.api.deps import DbSession, SignedIn
from athena.api.routes_clients import find_client
from athena.db.tables import AssistantPreference
from athena.suggestions import NextStep, for_person

router = APIRouter(prefix="/api", tags=["assistant"])
LATER = timedelta(hours=24)


@router.get("/suggestions", response_model=list[NextStep])
def suggestions(client_id: str, db: DbSession, who: SignedIn) -> list[NextStep]:
    """The open next steps for this client that this person has not put off or turned off."""
    user, _session = who
    return for_person(db, find_client(db, client_id), user.id)


class DismissIn(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    client_id: str | None = None
    mode: Literal["later", "never"] = "later"


@router.post("/suggestions/dismiss", status_code=status.HTTP_204_NO_CONTENT)
def dismiss(body: DismissIn, db: DbSession, who: SignedIn) -> None:
    """ "Not now" hides a step for a day for this client; "Don't ask again" turns that kind of step off."""
    user, _session = who
    ws = find_client(db, body.client_id) if body.client_id else None
    existing = db.scalars(
        select(AssistantPreference).where(
            AssistantPreference.user_id == user.id,
            AssistantPreference.key == body.key,
            AssistantPreference.client_id == (ws.id if ws and body.mode == "later" else None)
            if body.mode == "later"
            else AssistantPreference.never.is_(True),
        )
    ).first()
    row = existing or AssistantPreference(id=uuid.uuid4(), user_id=user.id, key=body.key)
    if body.mode == "never":
        row.never, row.client_id = True, None
    else:
        row.client_id = ws.id if ws else None
        row.snooze_until = datetime.now(UTC) + LATER
    db.add(row)
