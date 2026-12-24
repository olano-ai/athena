"""How a clip that is rendering at Higgsfield is brought home (ADR-0008, ADR-0047).

Two things can notice that a clip is done: Higgsfield's webhook (``athena.api.routes_video_hooks``)
and, every minute, the reconciler here. Both call :func:`settle`, which asks the provider for the
request's status and never trusts what a message said. A clip that is done moves to ``storing``
(``video.store`` downloads and stores it); one that failed, or has been rendering longer than
``max_minutes``, needs attention with the reason. Settling is idempotent: a duplicate webhook, or
the reconciler arriving just after it, finds the clip already moved and does nothing.

Nothing here spends: the spend was checked when the clip was submitted and is metered when it is
stored. The event records how the news arrived (``via``), so the console can show how much the
reconciler has to rescue (ADR-0008: alert when it completes more than a fifth of the jobs).
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.db.tables import RunEvent, WorkItem
from athena.llm.adapters import ProviderError
from athena.llm.providers import ProviderFault
from athena.orchestration import engine
from athena.orchestration.definitions import IllegalTransition
from athena.schemas.production import VideoJob
from athena.tools import video_gen

log = logging.getLogger(__name__)
MAX_MINUTES = 30
RECONCILER_ALERT_SHARE = 0.2  # ADR-0008

Via = Literal["webhook", "reconciler"]


def settle(
    session: Session,
    item_id: uuid.UUID,
    *,
    via: Via,
    now: datetime | None = None,
    max_minutes: int = MAX_MINUTES,
) -> list[uuid.UUID]:
    """Look once at one rendering clip. Returns the step runs to enqueue. Does not commit."""
    from athena.impact import latest_for_item

    now = now or datetime.now(UTC)
    item = session.get(WorkItem, item_id)
    if item is None or item.kind != "work_item.video" or item.state != "rendering":
        return []  # a duplicate or late message: the clip has already moved on
    art = latest_for_item(session, item_id, "VideoJob")
    if art is None:
        return []
    job = VideoJob.model_validate(art.body)
    provider = video_gen.VIDEO_PROVIDERS["higgsfield"]
    try:
        status = provider.check(job.status_url, download=False)
    except (ProviderError, ProviderFault) as exc:  # unreachable now; the reconciler looks again
        log.warning("video %s: status check failed: %s", item_id, exc)
        return []
    try:
        if status.state == "completed":
            applied = engine.apply_item_event(session, item_id, "video_completed", data={"via": via})
            return applied.all_step_run_ids()
        if status.state == "failed" or now - job.submitted_at > timedelta(minutes=max_minutes):
            reason = status.reason or f"Higgsfield took longer than {max_minutes} minutes"
            applied = engine.apply_item_event(
                session, item_id, "video_failed", data={"reason": reason, "via": via}
            )
            # A waiting reel whose last shot just stopped starts joining now (ADR-0038).
            return applied.all_step_run_ids()
    except IllegalTransition:  # the other path won the race for this clip
        session.rollback()
    return []


def reconcile(
    session: Session, *, now: datetime | None = None, max_minutes: int = MAX_MINUTES
) -> list[uuid.UUID]:
    """Look once at every rendering clip: the fallback for a lost webhook. Commits per clip."""
    out: list[uuid.UUID] = []
    items = session.scalars(
        select(WorkItem.id).where(WorkItem.kind == "work_item.video", WorkItem.state == "rendering")
    ).all()
    for item_id in items:
        out += settle(session, item_id, via="reconciler", now=now, max_minutes=max_minutes)
        session.commit()
    return out


class DeliveryStats:
    """How finished clips were noticed: by Higgsfield's webhook or by the reconciler."""

    def __init__(self, webhook: int, reconciler: int) -> None:
        self.webhook = webhook
        self.reconciler = reconciler

    @property
    def total(self) -> int:
        return self.webhook + self.reconciler

    @property
    def reconciler_share(self) -> float:
        return self.reconciler / self.total if self.total else 0.0

    @property
    def alert(self) -> bool:
        """The webhook is not doing its job: the reconciler completed more than a fifth (ADR-0008)."""
        return self.total >= 5 and self.reconciler_share > RECONCILER_ALERT_SHARE


def delivery_stats(session: Session, *, since: datetime | None = None) -> DeliveryStats:
    q = select(RunEvent.data).where(RunEvent.event == "item.video_completed")
    if since is not None:
        q = q.where(RunEvent.at >= since)
    vias = [(d or {}).get("via") for d in session.scalars(q)]
    return DeliveryStats(vias.count("webhook"), vias.count("reconciler"))
