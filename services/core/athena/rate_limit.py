"""Request limits shared by every container (ADR-0018).

Each bucket (an API key, a client link, a visitor's address) keeps one row per allowed request in
Postgres, and a request is allowed while fewer than ``limit`` rows are younger than a minute: the
same sliding minute as before, now holding however many backend containers serve the requests. A
per-bucket advisory lock makes the count and the insert one step, so two containers cannot both take
the last place. A refused request is not recorded, so waiting the given time always helps. Counts
are written on their own short connection, so a request that fails later still counts.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from athena.db.engine import get_engine

WINDOW = timedelta(minutes=1)

_LOCK = text("SELECT pg_advisory_xact_lock(hashtext('rate:' || :bucket))")
_OLDEST = text("SELECT count(*), min(at) FROM rate_hit WHERE bucket = :bucket AND at > :since AND at <= :now")
_ADD = text("INSERT INTO rate_hit (bucket, at) VALUES (:bucket, :now)")
# Rows older than the window are never read again; each call clears its own bucket's, and now and
# then everyone's, so buckets nobody uses any more do not pile up.
_FORGET_MINE = text("DELETE FROM rate_hit WHERE bucket = :bucket AND at <= :since")
_FORGET_ALL = text("DELETE FROM rate_hit WHERE at <= :since")


def hit(bucket: str, limit: int, *, now: datetime | None = None) -> int:
    """Count one request in a bucket. Returns 0 when allowed, else the seconds to wait."""
    now = now or datetime.now(UTC)
    since = now - WINDOW
    key = {"bucket": bucket[:200]}
    with get_engine().begin() as c:
        c.execute(_LOCK, key)
        c.execute(_FORGET_MINE, key | {"since": since})
        count, oldest = c.execute(_OLDEST, key | {"since": since, "now": now}).one()
        if count >= limit:
            return max(1, int((oldest + WINDOW - now).total_seconds()) + 1)
        c.execute(_ADD, key | {"now": now})
        if now.second == 0:  # about once a minute per busy bucket
            c.execute(_FORGET_ALL, {"since": since})
    return 0


def reset_limits() -> None:
    """Tests only: forget every count."""
    with get_engine().begin() as c:
        c.execute(text("DELETE FROM rate_hit"))
