"""API keys for the read-only public API (ADR-0018, ADR-0019).

A key is 32 random bytes shown once and kept as a SHA-256 hash with a short prefix to recognise it by.
It can be limited to one client, carries scopes, can be rotated (a new secret under the same name,
the old one stops working at once) or revoked, and records when it was last used. Each key has a
requests-per-minute limit, counted in this process: with several API containers each counts its own,
so the limit is a ceiling per container.

The public API is switched off until the owner turns it on (ADR-0032 deferred it).
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from athena import app_settings, rate_limit
from athena.config import get_settings
from athena.db.tables import ApiKey

ENABLED_KEY = "public_api.enabled"
PREFIX: Final = "ath_"
SCOPES: Final = {
    "runs:read": "Read the state of runs.",
    "artifacts:read": "List and read artifacts (concepts, assets, QA reports).",
}
TOUCH_EVERY = timedelta(minutes=1)  # last_used_at is written at most this often per key


def enabled(db: Session) -> bool:
    row = app_settings.saved(db, ENABLED_KEY)
    return bool(row.value) if row is not None else get_settings().public_api_enabled


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_key() -> tuple[str, str, str]:
    """(the key, its prefix, its hash). The key is never stored."""
    key = PREFIX + secrets.token_urlsafe(32)
    return key, key[:12], hash_key(key)


def create(
    db: Session,
    *,
    name: str,
    scopes: list[str],
    workspace_id: uuid.UUID | None,
    rate_limit_per_min: int,
    created_by: str,
) -> tuple[ApiKey, str]:
    key, prefix, digest = new_key()
    row = ApiKey(
        tenant_id=uuid.UUID(get_settings().tenant_id),
        workspace_id=workspace_id,
        name=name,
        prefix=prefix,
        key_hash=digest,
        scopes=sorted(set(scopes)),
        rate_limit_per_min=rate_limit_per_min,
        created_by=created_by,
    )
    db.add(row)
    db.flush()
    return row, key


def rotate(db: Session, row: ApiKey) -> str:
    """A new secret for the same key. The old one stops working at once. A revoked key stays revoked."""
    if row.revoked_at is not None:
        raise ValueError("A revoked key cannot be rotated; create a new one.")
    key, prefix, digest = new_key()
    row.prefix, row.key_hash, row.last_used_at = prefix, digest, None
    db.flush()
    return key


def authenticate(db: Session, presented: str, *, now: datetime | None = None) -> ApiKey | None:
    """The live key behind what a caller sent, or None. Compares hashes, so timing says nothing."""
    if not presented.startswith(PREFIX):
        return None
    row = db.scalars(select(ApiKey).where(ApiKey.key_hash == hash_key(presented))).first()
    if row is None or row.revoked_at is not None:
        return None
    now = now or datetime.now(UTC)
    if row.last_used_at is None or now - row.last_used_at >= TOUCH_EVERY:
        row.last_used_at = now
        db.flush()
    return row


# --- rate limit ---------------------------------------------------------------------------------


def hit(key_id: uuid.UUID, limit: int, *, now: datetime | None = None) -> int:
    """Count one request for a key, shared by every container. Returns 0 when allowed, else the
    seconds until the next one would be."""
    return rate_limit.hit(f"key:{key_id}", limit, now=now)


def reset_limits() -> None:
    rate_limit.reset_limits()
