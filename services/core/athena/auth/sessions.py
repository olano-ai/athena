"""Server-side sessions: the cookie holds a random token, the database holds its SHA-256."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from athena.config import Settings
from athena.db.tables import AppUser, StaffSession

COOKIE_NAME = "athena_session"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db: Session, user: AppUser, settings: Settings, *, actor_note: str | None = None) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    db.add(
        StaffSession(
            token_hash=_hash(token),
            user_id=user.id,
            actor_note=actor_note,
            created_at=now,
            last_seen_at=now,
            expires_at=now + timedelta(hours=settings.session_absolute_hours),
        )
    )
    db.flush()
    return token


def resolve_session(db: Session, token: str, settings: Settings) -> tuple[AppUser, StaffSession] | None:
    """Return the user and session for a valid token, refreshing its idle timer; None otherwise."""
    row = db.execute(
        select(StaffSession, AppUser)
        .join(AppUser, AppUser.id == StaffSession.user_id)
        .where(StaffSession.token_hash == _hash(token))
    ).first()
    if row is None:
        return None
    session, user = row
    now = datetime.now(UTC)
    idle_limit = session.last_seen_at + timedelta(hours=settings.session_idle_hours)
    if now >= session.expires_at or now >= idle_limit or not user.is_active:
        db.delete(session)
        return None
    session.last_seen_at = now
    return user, session


def end_session(db: Session, token: str) -> None:
    db.execute(delete(StaffSession).where(StaffSession.token_hash == _hash(token)))
