"""Live steps for a request a person is waiting on (ADR-0067: show what is running).

A button that makes one AI call (Tidy with AI, Suggest answers, Read the feedback, and so on)
waits on a single request. The page tags that request with an action id (`X-Athena-Action`);
while it runs, the gateway and the provider adapters report what they are doing (which model
they are asking, a retry, a fallback, fixing the answer's format). The page polls
`GET /api/actions/{id}` to show those steps, and `POST /api/actions/{id}/cancel` stops the work
at the next step boundary. A call already sent to a provider finishes on its own, so it may
still be charged.

State is in memory in the web process: an action lives only as long as its request, plus a few
minutes so the page can read how it ended. The development layout runs one web instance
(ADR-0052); if that changes, this moves to Postgres.
"""

from __future__ import annotations

import contextlib
import re
import threading
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

Status = Literal["running", "succeeded", "failed", "skipped", "cancelled"]
KEEP_S = 600  # how long a finished action can still be read
ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")

_current: ContextVar[Action | None] = ContextVar("athena_action", default=None)
_lock = threading.Lock()
_actions: dict[str, Action] = {}


class ActionCancelled(Exception):
    """The person pressed Cancel; the work stops here."""


@dataclass
class Step:
    title: str
    status: Status = "running"
    note: str = ""
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None


@dataclass
class Action:
    id: str
    what: str
    steps: list[Step] = field(default_factory=list[Step])
    cancelled: bool = False
    done: bool = False
    ok: bool | None = None
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    touched: float = field(default_factory=time.monotonic)
    # A person is waiting on the request (a button), or the work runs in the background (a step).
    interactive: bool = True
    # Background steps save their sub-steps and log on the step run (see attach()).
    on_change: Callable[[Action], None] | None = None


def _changed(a: Action | None) -> None:
    if a is not None and a.on_change is not None:
        with contextlib.suppress(Exception):  # reporting must never stop the work
            a.on_change(a)


def attach(key: str, what: str, on_change: Callable[[Action], None]) -> tuple[Action, object]:
    """Track a background step (not registered for polling): its sub-steps go to `on_change`.
    Returns the action and a token for detach()."""
    a = Action(key, what, interactive=False, on_change=on_change)
    return a, _current.set(a)


def detach(a: Action, token: object, ok: bool) -> None:
    end(a, ok)
    _changed(a)
    _current.reset(token)  # type: ignore[arg-type]


def _prune() -> None:
    now = time.monotonic()
    for k in [k for k, a in _actions.items() if a.done and now - a.touched > KEEP_S]:
        _actions.pop(k, None)


def begin(action_id: str, what: str) -> Action | None:
    """Start tracking a request; None when the id is not a valid one (the request runs untracked)."""
    if not ID.match(action_id):
        return None
    with _lock:
        _prune()
        a = _actions.get(action_id) or Action(action_id, what)
        a.done, a.touched = False, time.monotonic()
        _actions[action_id] = a
    _current.set(a)
    return a


def end(a: Action, ok: bool) -> None:
    with _lock:
        for s in a.steps:
            if s.status == "running":
                s.status = "succeeded" if ok else ("cancelled" if a.cancelled else "failed")
                s.finished_at = datetime.now(UTC)
        a.done, a.ok, a.touched = True, ok, time.monotonic()


def current() -> Action | None:
    return _current.get()


def get(action_id: str) -> Action | None:
    with _lock:
        return _actions.get(action_id)


def cancel(action_id: str) -> bool:
    with _lock:
        a = _actions.get(action_id)
        if a is None or a.done:
            return False
        a.cancelled = True
        return True


def check() -> None:
    """Raise if the person cancelled. Called between steps and before retries."""
    a = _current.get()
    if a is not None and a.cancelled:
        raise ActionCancelled


def step(title: str, note: str = "") -> Step | None:
    """A new step, now running; the previous running step (if any) is marked done."""
    a = _current.get()
    if a is None:
        return None
    with _lock:
        for s in a.steps:
            if s.status == "running":
                s.status, s.finished_at = "succeeded", datetime.now(UTC)
        s = Step(title, note=note)
        a.steps.append(s)
        a.touched = time.monotonic()
    _changed(a)
    return s


def finish(s: Step | None, status: Status, note: str = "") -> None:
    if s is None:
        return
    with _lock:
        s.status, s.finished_at = status, datetime.now(UTC)
        if note:
            s.note = note
    _changed(_current.get())


def note(text: str) -> None:
    """What the running step is doing now (e.g. a retry)."""
    a = _current.get()
    if a is None:
        return
    with _lock:
        running = [s for s in a.steps if s.status == "running"]
        if running:
            running[-1].note = text
    _changed(a)
