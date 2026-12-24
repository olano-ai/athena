"""Request dependencies: database session, settings, signed-in user."""

from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from athena.access import restrict
from athena.auth.sessions import COOKIE_NAME, resolve_session
from athena.config import Settings, get_settings
from athena.db.engine import db_session
from athena.db.tables import AppUser, StaffSession

DbSession = Annotated[Session, Depends(db_session)]
AppSettings = Annotated[Settings, Depends(get_settings)]


def client_ip(request: Request) -> str:
    # App Platform's proxy appends the address it saw, so the LAST entry is the one we can trust; the
    # earlier ones are whatever the caller chose to send.
    forwarded = request.headers.get("x-forwarded-for", "")
    last = forwarded.rsplit(",", 1)[-1].strip()
    if last:
        return last
    return request.client.host if request.client else "unknown"


def current_session(
    db: DbSession,
    settings: AppSettings,
    athena_session: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
) -> tuple[AppUser, StaffSession]:
    if not athena_session:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to continue.")
    found = resolve_session(db, athena_session, settings)
    if found is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Your session has ended. Sign in again.")
    restrict(db, found[0])  # ADR-0032: a non-admin sees only the clients assigned to them
    return found


SignedIn = Annotated[tuple[AppUser, StaffSession], Depends(current_session)]


def admin_session(signed_in: SignedIn) -> tuple[AppUser, StaffSession]:
    user, _ = signed_in
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can change settings.")
    return signed_in


Admin = Annotated[tuple[AppUser, StaffSession], Depends(admin_session)]


def actor_label(signed_in: tuple[AppUser, StaffSession]) -> str:
    """The account, plus who is working on it (ADR-0045), for audit rows."""
    user, session = signed_in
    return f"{user.username} ({session.actor_note})" if session.actor_note else user.username
