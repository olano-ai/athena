"""Live steps and Cancel for a request a person is waiting on (ADR-0067). See athena/actions.py."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from athena import actions
from athena.api.deps import SignedIn

router = APIRouter(prefix="/api", tags=["actions"])
HEADER = "x-athena-action"


class ActionStep(BaseModel):
    title: str
    status: str  # running | succeeded | failed | skipped | cancelled
    note: str = ""
    started_at: datetime
    finished_at: datetime | None = None


class ActionView(BaseModel):
    id: str
    started_at: datetime
    done: bool
    ok: bool | None = None
    cancelled: bool = False
    steps: list[ActionStep] = Field(default_factory=list[ActionStep])


async def track_actions(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """Middleware: a request carrying X-Athena-Action is tracked while it runs."""
    aid = request.headers.get(HEADER)
    a = actions.begin(aid, f"{request.method} {request.url.path}") if aid else None
    ok = False
    try:
        response = await call_next(request)
        ok = response.status_code < 400
        return response
    finally:
        if a is not None:
            actions.end(a, ok)


async def cancelled_handler(_request: Request, _exc: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "detail": "Cancelled. Nothing was saved. A call the AI model had already started may still be "
            "charged (usually a few cents)."
        },
    )


@router.get("/actions/{action_id}", response_model=ActionView)
def action_view(action_id: str, _: SignedIn) -> ActionView:
    a = actions.get(action_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nothing is running with that id.")
    return ActionView(
        id=a.id,
        started_at=a.started_at,
        done=a.done,
        ok=a.ok,
        cancelled=a.cancelled,
        steps=[
            ActionStep(
                title=s.title,
                status=s.status,
                note=s.note,
                started_at=s.started_at,
                finished_at=s.finished_at,
            )
            for s in list(a.steps)
        ],
    )


@router.post("/actions/{action_id}/cancel", status_code=status.HTTP_204_NO_CONTENT)
def cancel_action(action_id: str, _: SignedIn) -> Response:
    """Stop the work at its next step; nothing is saved. Already finished work is not undone."""
    actions.cancel(action_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
