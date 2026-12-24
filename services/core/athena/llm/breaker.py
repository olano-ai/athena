"""A circuit breaker per (provider, model) for LLM calls (ADR-0006, ADR-0044).

After `THRESHOLD` outage faults in a row (timeouts, 5xx or 429 after the adapter's own retries, a
rejected credential), the breaker opens: for `COOL_DOWN` the gateway skips that model and goes
straight to the next one in the route, saving the time and spend of a call that is very likely to
fail. After the cool-down one call is let through ("half open"): a success closes the breaker, a
fault opens it again. The last model in a route is always tried, so an open breaker never turns a
slow answer into no answer. A missing key is our own set-up, not an outage, and does not count.

State lives in Postgres so the web app and the worker share it and the console can show it. Every
read and write is best effort: if the database is unreachable the call goes ahead as if closed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import select

log = logging.getLogger(__name__)

THRESHOLD = 3
COOL_DOWN = timedelta(minutes=5)

State = Literal["closed", "open", "half_open"]


@dataclass(frozen=True)
class Breaker:
    provider: str
    model_id: str
    state: State
    failures: int
    opened_at: datetime | None
    last_error: str | None


def _state(failures: int, opened_at: datetime | None, now: datetime) -> State:
    if opened_at is None or failures < THRESHOLD:
        return "closed"
    return "open" if now - opened_at < COOL_DOWN else "half_open"


def is_open(provider: str, model_id: str, now: datetime | None = None) -> bool:
    """True while the breaker is open (not yet half open): the gateway skips this model."""
    try:
        from athena.db.engine import get_sessionmaker
        from athena.db.tables import ProviderBreaker

        with get_sessionmaker()() as db:
            row = db.get(ProviderBreaker, (provider, model_id))
            if row is None:
                return False
            return _state(row.failures, row.opened_at, now or datetime.now(UTC)) == "open"
    except Exception:  # noqa: BLE001 - the breaker must never stop a call
        log.debug("breaker read failed", exc_info=True)
        return False


def record(provider: str, model_id: str, *, ok: bool, error: str = "", now: datetime | None = None) -> None:
    """A success closes the breaker; an outage fault counts, and the THRESHOLD-th opens it."""
    try:
        from athena.db.engine import get_sessionmaker
        from athena.db.tables import ProviderBreaker

        now = now or datetime.now(UTC)
        with get_sessionmaker().begin() as db:
            row = db.get(ProviderBreaker, (provider, model_id), with_for_update=True)
            if row is None:
                if ok:
                    return  # nothing to close
                row = ProviderBreaker(provider=provider, model_id=model_id, failures=0)
                db.add(row)
            if ok:
                row.failures, row.opened_at = 0, None
            else:
                row.failures += 1
                row.last_error = error[:300]
                if row.failures >= THRESHOLD:
                    row.opened_at = now  # opens, or re-opens after a failed half-open try
            row.updated_at = now
    except Exception:  # noqa: BLE001
        log.debug("breaker write failed", exc_info=True)


def all_breakers(now: datetime | None = None) -> list[Breaker]:
    """Every breaker that has seen a fault, for System health."""
    from athena.db.engine import get_sessionmaker
    from athena.db.tables import ProviderBreaker

    now = now or datetime.now(UTC)
    with get_sessionmaker()() as db:
        rows = db.scalars(select(ProviderBreaker).where(ProviderBreaker.failures > 0))
        return [
            Breaker(
                r.provider,
                r.model_id,
                _state(r.failures, r.opened_at, now),
                r.failures,
                r.opened_at,
                r.last_error,
            )
            for r in rows
        ]
