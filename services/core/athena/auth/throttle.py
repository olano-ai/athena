"""Login throttling: too many failures for a username or an address in the window locks sign-in."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from athena.config import Settings
from athena.db.tables import LoginAttempt


def is_locked(db: Session, username: str, client_ip: str, settings: Settings) -> bool:
    since = datetime.now(UTC) - timedelta(minutes=settings.login_window_minutes)
    failures = db.scalar(
        select(func.count())
        .select_from(LoginAttempt)
        .where(
            LoginAttempt.at >= since,
            LoginAttempt.succeeded.is_(False),
            or_(LoginAttempt.username == username, LoginAttempt.client_ip == client_ip),
        )
    )
    return (failures or 0) >= settings.login_max_failures


def record_attempt(db: Session, username: str, client_ip: str, succeeded: bool) -> None:
    db.add(LoginAttempt(username=username[:80], client_ip=client_ip[:64], succeeded=succeeded))
    db.flush()
