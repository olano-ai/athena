"""Named accounts (ADR-0080): the first admin, and one-time links to set a password.

Every person has their own account. A fresh install has none, and the setup screen makes the first
admin. Admins then add people from the Team page; each new person gets an invite link to choose a
password, and an admin can make a reset link the same way. Only a link's SHA-256 is stored.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, select, text
from sqlalchemy.orm import Session

from athena.config import Settings
from athena.db.tables import AccountLink, AppUser

SET_PASSWORD_PATH = "/set-password/"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalise_email(email: str) -> str:
    return email.strip().lower()


def first_name(user: AppUser) -> str:
    """How audit rows and greetings name the person: "Ada" for "Ada Lovelace"."""
    name = (user.display_name or user.username).strip()
    return (name.split(" ")[0] or user.username)[:80]


def setup_needed(db: Session) -> bool:
    """True while no active admin exists, so the setup screen is offered."""
    return not db.scalar(select(exists().where(AppUser.role == "admin", AppUser.is_active.is_(True))))


def lock_setup(db: Session) -> None:
    """Serialise first-admin creation: two visitors racing the setup screen cannot both win."""
    db.execute(text("SELECT pg_advisory_xact_lock(80080)"))


def make_link(db: Session, user: AppUser, purpose: str, created_by: str, settings: Settings) -> str:
    """A new one-time link for ``user``; earlier unused links for them stop working."""
    now = datetime.now(UTC)
    for old in db.scalars(
        select(AccountLink).where(AccountLink.user_id == user.id, AccountLink.used_at.is_(None))
    ):
        old.used_at = now
    token = secrets.token_urlsafe(32)
    db.add(
        AccountLink(
            token_hash=_hash(token),
            user_id=user.id,
            purpose=purpose,
            created_by=created_by,
            expires_at=now + timedelta(days=settings.account_link_days),
        )
    )
    db.flush()
    return token


def link_url(token: str, settings: Settings) -> str:
    return f"{settings.public_url.rstrip('/')}{SET_PASSWORD_PATH}?token={token}"


def open_link(db: Session, token: str) -> tuple[AccountLink, AppUser] | None:
    """The link and its person when the link is unused, unexpired and the person is active."""
    row = db.execute(
        select(AccountLink, AppUser)
        .join(AppUser, AppUser.id == AccountLink.user_id)
        .where(AccountLink.token_hash == _hash(token))
    ).first()
    if row is None:
        return None
    link, user = row
    if link.used_at is not None or link.expires_at <= datetime.now(UTC) or not user.is_active:
        return None
    return link, user
