"""Multi-shot reels (ADR-0038): the shots are ordinary clips (ADR-0008), then ``reel.assemble`` joins them.

A reel is a work item that waits, holding no worker, until every one of its shots has settled (the
release hook below, in the same transaction as the last shot settling). It then reads each shot's
stored clip and joins them with ffmpeg (``athena.reels``). A shot that stopped stops the reel with
the shot's number and reason; nothing more is spent. Making that one shot again (``routes_reels``) writes a
new clip and a new version of the request, and the reel waits again. The result is an immutable ReelAsset
(ADR-0005).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.artifacts import NewArtifact
from athena.db.tables import Artifact, WorkItem
from athena.impact import latest_for_item
from athena.orchestration import engine
from athena.orchestration.definitions import WORK_ITEM_SETTLED
from athena.orchestration.steps import StepContext, StepOutput, step
from athena.reels import ReelError, assemble
from athena.schemas.production import ReelAsset, ReelRequest, VideoAsset
from athena.storage import get_store, put_blob
from athena.storage.blobs import BlobMissing, blob_key


def newest_requests(rows: Iterable[Artifact]) -> list[ReelRequest]:
    """The current version of each reel's request: a shot made again writes a newer one (ADR-0005)."""
    best: dict[str, ReelRequest] = {}
    for art in rows:
        req = ReelRequest.model_validate(art.body)
        if req.work_item_id not in best or req.version > best[req.work_item_id].version:
            best[req.work_item_id] = req
    return list(best.values())


def release_reels(session: Session, item: WorkItem) -> list[uuid.UUID]:
    """When a shot settles, a waiting reel whose shots have all settled starts assembling."""
    if item.kind != "work_item.video":
        return []
    out: list[uuid.UUID] = []
    rows = session.scalars(
        select(Artifact).where(Artifact.run_id == item.run_id, Artifact.kind == "ReelRequest")
    )
    for reel in newest_requests(rows):
        if str(item.id) not in {s.video_item_id for s in reel.shots}:
            continue
        reel_id = uuid.UUID(reel.work_item_id)
        if session.scalar(select(WorkItem.state).where(WorkItem.id == reel_id)) != "waiting":
            continue
        states = [
            session.scalar(select(WorkItem.state).where(WorkItem.id == uuid.UUID(s.video_item_id)))
            for s in reel.shots
        ]
        if all(st in WORK_ITEM_SETTLED for st in states):
            out.append(reel_id)
    return out


if release_reels not in engine.RELEASE_HOOKS:
    engine.RELEASE_HOOKS.append(release_reels)


def _request(ctx: StepContext) -> ReelRequest:
    mine = [
        a for a in ctx.run_artifacts("ReelRequest") if a.body.get("work_item_id") == str(ctx.work_item_id)
    ]
    if not mine:
        raise ReelError("The reel's request was not found.")
    return newest_requests(mine)[0]


@step("reel.assemble", on_success="reel_ready", timeout_s=600)
def assemble_step(ctx: StepContext) -> StepOutput:
    from athena.api.routes_video import why_stopped

    req = _request(ctx)
    clips: list[bytes] = []
    cost = 0.0
    problems: list[str] = []
    for shot in sorted(req.shots, key=lambda s: s.index):
        with ctx.sessions() as s:
            vid = uuid.UUID(shot.video_item_id)
            asset = latest_for_item(s, vid, "VideoAsset")
            state = s.scalar(select(WorkItem.state).where(WorkItem.id == vid))
            reason = why_stopped(s, vid) if asset is None or state != "ready" else ""
        if asset is None or state != "ready":
            problems.append(f"shot {shot.index + 1} ({reason or 'it was not made'})")
            continue
        done = VideoAsset.model_validate(asset.body)
        cost += done.cost_usd
        try:
            clips.append(get_store().get(blob_key(ctx.tenant_id, done.blob_sha256)))
        except BlobMissing:
            problems.append(f"shot {shot.index + 1} (its video file is missing from file storage)")
    if problems:
        raise ReelError(
            "The reel was not put together because " + "; ".join(problems) + ". "
            "Try those shots again from the reel; the other shots are kept, and the reel is joined "
            "when they are done."
        )
    card: bytes | None = None
    if req.end_card_sha256:
        try:
            card = get_store().get(blob_key(ctx.tenant_id, req.end_card_sha256))
        except BlobMissing as exc:
            raise ReelError(
                "The end card's picture is missing from file storage. Make the reel again without an end "
                "card, or press Try again on the last frame first and then make the reel again."
            ) from exc
    made = assemble(clips, ratio=req.ratio, transition=req.transition, end_card=card)
    with ctx.sessions.begin() as s:
        blob = put_blob(s, made.data, "video/mp4", tenant_id=ctx.tenant_id)
    reel = ReelAsset(
        blob_sha256=blob.hex,
        duration=round(made.seconds, 2),
        ratio=req.ratio,
        shots=len(req.shots),
        transition=req.transition,
        checks=made.checks,
        cost_usd=round(cost, 4),
        end_card=card is not None,
    )
    return StepOutput([NewArtifact(kind="ReelAsset", body=reel.model_dump(mode="json"))])
