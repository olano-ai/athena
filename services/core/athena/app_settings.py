"""Settings staff change in the console (table ``app_setting``), over their App Platform defaults.

    order = web_search_order(session)   # free_first | paid_first | paid_only

Each setting has a default from ``athena.config`` (an ATHENA_* variable); a value saved in the console
wins until it is reset. Saving is admin-only and audited by the API route.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal, get_args

from sqlalchemy.orm import Session

from athena.config import get_settings
from athena.db.tables import AppSetting

WEB_SEARCH_ORDER = "web_search.order"
LEGACY_FREE_FIRST = "web_search.free_first"  # a boolean saved before "paid only" existed

WebSearchOrder = Literal["free_first", "paid_first", "paid_only"]
ORDERS: tuple[str, ...] = get_args(WebSearchOrder)


def _tenant() -> uuid.UUID:
    return uuid.UUID(get_settings().tenant_id)


def saved(session: Session, key: str) -> AppSetting | None:
    return session.get(AppSetting, (_tenant(), key))


def save(session: Session, key: str, value: Any, actor: str) -> AppSetting:
    row = saved(session, key)
    if row is None:
        row = AppSetting(tenant_id=_tenant(), key=key, value=value, updated_by=actor)
        session.add(row)
    else:
        row.value, row.updated_by, row.updated_at = value, actor, datetime.now().astimezone()
    session.flush()
    return row


def reset(session: Session, key: str) -> None:
    row = saved(session, key)
    if row is not None:
        session.delete(row)
        session.flush()


def web_search_row(session: Session) -> AppSetting | None:
    return saved(session, WEB_SEARCH_ORDER) or saved(session, LEGACY_FREE_FIRST)


def web_search_order(session: Session) -> WebSearchOrder:
    """How web search reaches Parallel (ADR-0057): the free server first (the default), the paid API
    first with the free server as fallback, or the paid API only (the free server never used)."""
    row = web_search_row(session)
    if row is not None:
        if row.value in ORDERS:
            return row.value  # type: ignore[no-any-return]
        if isinstance(row.value, bool):
            return "free_first" if row.value else "paid_first"
    return "free_first" if get_settings().parallel_free_first else "paid_first"


def save_web_search_order(session: Session, order: WebSearchOrder | None, actor: str) -> None:
    """Save the order chosen in Settings; None goes back to App Platform's default."""
    reset(session, LEGACY_FREE_FIRST)
    if order is None:
        reset(session, WEB_SEARCH_ORDER)
    else:
        save(session, WEB_SEARCH_ORDER, order, actor)
