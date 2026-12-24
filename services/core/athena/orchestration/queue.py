"""The job queue, rented from Procrastinate behind three functions (ADR-0002).

``enqueue_step``, ``schedule`` and ``cancel`` are the whole interface; nothing else imports
Procrastinate. A job only carries a step-run id: the state lives in our tables, and a duplicate
job is harmless because the runner's claim admits one worker per step run.

Run a worker with: ``procrastinate --app=athena.orchestration.queue.app worker``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import uuid
from collections.abc import Iterable
from datetime import datetime

import procrastinate
from procrastinate import exceptions, jobs

from athena.config import get_settings
from athena.orchestration import runner
from athena.steps import register_all

log = logging.getLogger(__name__)

from athena.tracing import configure_tracing  # noqa: E402

configure_tracing("athena-backend")  # the worker process (ADR-0021); a no-op without an endpoint

STEPS_QUEUE = "steps"


def _conninfo() -> str:
    url = get_settings().database_url
    for prefix in ("postgresql+psycopg://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql://" + url[len(prefix) :]
    return url


register_all()

app = procrastinate.App(
    connector=procrastinate.PsycopgConnector(
        conninfo=_conninfo(), min_size=1, max_size=max(2, get_settings().queue_pool_max)
    )
)


@app.task(name="athena.run_step", queue=STEPS_QUEUE, pass_context=False)
async def run_step(step_run_id: str) -> str:
    outcome = await asyncio.to_thread(runner.execute, uuid.UUID(step_run_id))
    await _defer_async(outcome.enqueue)
    return outcome.status


@app.periodic(cron="* * * * * */15", periodic_id="reaper")
@app.task(name="athena.reap", queue="maintenance", queueing_lock="reaper", pass_context=False)
async def reap_periodic(timestamp: int) -> None:
    reaped = await asyncio.to_thread(runner.reap)
    await _defer_async(reaped.enqueue)
    settings = get_settings()
    for job in await app.job_manager.get_stalled_jobs(
        seconds_since_heartbeat=settings.step_stale_after_seconds
    ):
        # The worker that held it is gone. Our reaper has already requeued the step run itself.
        await app.job_manager.finish_job(job, status=jobs.Status.FAILED, delete_job=False)
    if reaped.requeued or reaped.resent or reaped.failed:
        log.info(
            "reaper: requeued %d, resent %d, failed %d",
            len(reaped.requeued),
            len(reaped.resent),
            len(reaped.failed),
        )


def _auto_sweep() -> list[uuid.UUID]:
    from athena.always_on import start_due
    from athena.automode import sweep
    from athena.db.engine import get_sessionmaker

    with get_sessionmaker()() as db:
        done = sweep(db)
        months, started = start_due(db)  # ADR-0029: next month's plan, ten days ahead
    done.step_runs += months
    done.done += started
    if done.done or done.waiting:
        log.info("auto mode: %s; waiting: %s", "; ".join(done.done) or "-", "; ".join(done.waiting) or "-")
    return done.step_runs


@app.periodic(cron="*/5 * * * *", periodic_id="auto-mode")
@app.task(name="athena.auto", queue="maintenance", queueing_lock="auto-mode", pass_context=False)
async def auto_periodic(timestamp: int) -> None:
    """Auto mode (ADR-0034) every five minutes, for clients where a person switched it on."""
    await _defer_async(await asyncio.to_thread(_auto_sweep))


def _video_sweep() -> list[uuid.UUID]:
    from athena.db.engine import get_sessionmaker
    from athena.video_jobs import reconcile

    with get_sessionmaker()() as db:
        return reconcile(db)


@app.periodic(cron="* * * * *", periodic_id="video-jobs")
@app.task(name="athena.video_jobs", queue="maintenance", queueing_lock="video-jobs", pass_context=False)
async def video_periodic(timestamp: int) -> None:
    """ADR-0008: look at clips still rendering at the provider, once a minute."""
    await _defer_async(await asyncio.to_thread(_video_sweep))


def _publish_sweep() -> None:
    from athena.api.routes_publish import publish_due
    from athena.db.engine import get_sessionmaker

    with get_sessionmaker()() as db:
        done = publish_due(db)
    if done:
        log.info("scheduled publishing: %s", "; ".join(done))


@app.periodic(cron="* * * * *", periodic_id="publish-due")
@app.task(name="athena.publish_due", queue="maintenance", queueing_lock="publish-due", pass_context=False)
async def publish_periodic(timestamp: int) -> None:
    """ADR-0043: posts a person scheduled through Athena go out at their time, checked each minute."""
    await asyncio.to_thread(_publish_sweep)


def _webhook_sweep() -> None:
    from athena import webhooks
    from athena.db.engine import get_sessionmaker

    alerts, sent = webhooks.sweep(get_sessionmaker())
    if alerts or sent:
        log.info("webhooks: %d budget events recorded, %d deliveries attempted", alerts, sent)


@app.periodic(cron="* * * * *", periodic_id="webhook-deliveries")
@app.task(
    name="athena.webhook_deliveries",
    queue="maintenance",
    queueing_lock="webhook-deliveries",
    pass_context=False,
)
async def webhooks_periodic(timestamp: int) -> None:
    """ADR-0018: post due webhook deliveries and retry failed ones, checked each minute. Does nothing
    while webhooks are switched off."""
    await asyncio.to_thread(_webhook_sweep)


def _reminder_sweep() -> None:
    from athena.db.engine import get_sessionmaker
    from athena.reminders import archive_idle, sweep

    with get_sessionmaker()() as db:
        done = sweep(db)
        archived = archive_idle(db)
    if done.sent or done.skipped:
        log.info("gate reminders: sent %s; skipped %s", done.sent or "-", done.skipped or "-")
    if archived:
        log.info("archived after waiting: %s", "; ".join(archived))


def _budget_sweep() -> None:
    from athena.db.engine import get_sessionmaker
    from athena.reminders import budget_alerts

    with get_sessionmaker()() as db:
        done = budget_alerts(db)
    if done.sent or done.skipped:
        log.info("budget alerts: sent %s; skipped %s", done.sent or "-", done.skipped or "-")


@app.periodic(cron="*/15 * * * *", periodic_id="budget-alerts")
@app.task(name="athena.budget_alerts", queue="maintenance", queueing_lock="budget-alerts", pass_context=False)
async def budget_periodic(timestamp: int) -> None:
    """ADR-0044: email once when spend passes a budget's alert share."""
    await asyncio.to_thread(_budget_sweep)


@app.periodic(cron="7 1 * * *", periodic_id="gate-reminders")  # 09:07 in Singapore
@app.task(
    name="athena.gate_reminders", queue="maintenance", queueing_lock="gate-reminders", pass_context=False
)
async def reminders_periodic(timestamp: int) -> None:
    """ADR-0016: email the team about campaigns waiting 2 and 7 days; archive those idle 30 days."""
    await asyncio.to_thread(_reminder_sweep)


async def _defer_async(ids: Iterable[uuid.UUID]) -> None:
    for i in ids:
        with contextlib.suppress(exceptions.AlreadyEnqueued):
            await run_step.configure(queueing_lock=str(i)).defer_async(step_run_id=str(i))


_open_lock = threading.Lock()
_opened = False


def _ensure_open() -> None:
    global _opened
    with _open_lock:
        if not _opened:
            app.open()
            _opened = True


def enqueue_step(ids: Iterable[uuid.UUID]) -> None:
    """Send step runs to the workers. Call after the transaction that created them commits."""
    _ensure_open()
    for i in ids:
        with contextlib.suppress(exceptions.AlreadyEnqueued):  # a job for this step run is already waiting
            run_step.configure(queueing_lock=str(i)).defer(step_run_id=str(i))


def schedule(step_run_id: uuid.UUID, at: datetime) -> None:
    """Send a step run to the workers at a later time (reminders, reconcilers)."""
    _ensure_open()
    with contextlib.suppress(exceptions.AlreadyEnqueued):
        run_step.configure(queueing_lock=str(step_run_id), schedule_at=at).defer(step_run_id=str(step_run_id))


def cancel(step_run_id: uuid.UUID) -> bool:
    """Withdraw a waiting job. The step-run row is the source of truth; this only tidies the queue."""
    _ensure_open()
    cancelled = False
    for job in app.job_manager.list_jobs(queueing_lock=str(step_run_id), status="todo"):
        if job.id is not None:
            cancelled = app.job_manager.cancel_job_by_id(job.id) or cancelled
    return cancelled
