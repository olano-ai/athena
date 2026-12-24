"""Higgsfield's webhook for finished clips (ADR-0008, ADR-0047).

Higgsfield calls this when a request ends (``completed``, ``failed`` or ``nsfw``). The message is a
hint only: Athena asks Higgsfield for the request's status and moves the clip on if it really is
done. It must answer within ten seconds, so the status check does not download the clip; the
``video.store`` step does that. A bad signature, an unknown clip or a repeated message all get a
quiet answer and change nothing. The per-minute reconciler stays as the fallback for a lost message
(deliveries are not retried once Higgsfield's copy of the request has expired).

No sign-in: Higgsfield is not a person. The signature in the address is the only way in.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel

from athena import video_hooks
from athena.api.deps import DbSession
from athena.video_jobs import settle

router = APIRouter(tags=["video"])


def _enqueue(ids: Iterable[uuid.UUID]) -> None:
    from athena.orchestration.queue import enqueue_step

    enqueue_step(ids)


enqueue: Callable[[Iterable[uuid.UUID]], None] = _enqueue  # tests replace this


class HookAnswer(BaseModel):
    received: bool = True
    moved: bool = False


@router.post(video_hooks.HOOK_PATH, response_model=HookAnswer)
def higgsfield_hook(
    db: DbSession,
    item: Annotated[str, Query(max_length=40)],
    sig: Annotated[str, Query(max_length=128)],
) -> HookAnswer:
    if not video_hooks.valid(item, sig):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not recognised.")
    try:
        item_id = uuid.UUID(item)
    except ValueError:
        return HookAnswer()
    steps = settle(db, item_id, via="webhook")
    db.commit()
    enqueue(steps)
    return HookAnswer(moved=bool(steps))
