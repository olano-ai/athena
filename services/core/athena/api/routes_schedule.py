"""The schedule (ADR-0043): every exported post with its time and state, across clients.

A person moves each post on by hand ("scheduled elsewhere", "published" with its link, "failed",
"cancelled") until ``meta_graph`` publishes directly; each change is a new version of the post and an
audit event. Scheduler import files are generated fresh on download, so their picture links are new.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from athena import scheduling
from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.routes_clients import find_client, tenant_uuid
from athena.artifacts import NewArtifact, write_artifact
from athena.db.tables import Artifact, AuditEvent, Campaign, Workspace
from athena.publishers.scheduler_csv import csv_formats, hootsuite_takes, render
from athena.schemas.api import PostStateIn, ScheduledPostView, ScheduleView
from athena.schemas.publishing import ScheduledPost
from athena.storage import get_store
from athena.storage.blobs import blob_key

router = APIRouter(prefix="/api", tags=["schedule"])
NAGGED = ("ready", "needs_republish", "scheduled")  # past their time, a person should say what happened


def _view(db: Session, a: Artifact, names: dict[uuid.UUID, str], camps: dict[str, str]) -> ScheduledPostView:
    sp = ScheduledPost.model_validate(a.body)
    first = min(sp.images, key=lambda i: i.frame_index) if sp.images else None
    thumb_sha = first.blob_sha256 if first else (sp.video.keyframe_sha256 if sp.video else "")
    return ScheduledPostView(
        id=str(a.lineage_id),
        version=a.version,
        client_id=str(a.workspace_id),
        client_name=names.get(a.workspace_id, "") if a.workspace_id else "",
        campaign_id=sp.campaign_id,
        campaign_name=camps.get(sp.campaign_id, ""),
        placement=sp.placement,
        channel=sp.channel,
        scheduled_at=sp.scheduled_at,
        format=sp.format,
        hook=sp.hook,
        caption=sp.caption,
        hashtags=sp.hashtags,
        alt_text=sp.alt_text,
        state=sp.state,
        external_ref=sp.external_ref,
        note=sp.note,
        publisher=sp.publisher,
        thumb_url=get_store().signed_url(blob_key(a.tenant_id, thumb_sha), seconds=900)
        if thumb_sha
        else None,
        frames=len(sp.images),
        has_video=sp.video is not None,
        video_seconds=sp.video.duration if sp.video else None,
        overdue=sp.state in NAGGED and sp.scheduled_at < scheduling.now_local(),
        updated_by=sp.by,
        updated_at=a.created_at,
    )


def _names(db: Session, rows: list[Artifact]) -> tuple[dict[uuid.UUID, str], dict[str, str]]:
    ws_ids = {a.workspace_id for a in rows if a.workspace_id}
    names = {w: (db.get(Workspace, w) or Workspace(name="")).name for w in ws_ids}
    camps: dict[str, str] = {}
    for a in rows:
        cid = str(a.body.get("campaign_id", ""))
        if cid and cid not in camps:
            try:
                c = db.get(Campaign, uuid.UUID(cid))
            except ValueError:
                c = None
            camps[cid] = c.name if c else ""
    return names, camps


@router.get("/schedule", response_model=ScheduleView)
def schedule(
    db: DbSession,
    _: SignedIn,
    client_id: str | None = None,
    start: date | None = None,
    end: date | None = None,
) -> ScheduleView:
    today = scheduling.now_local().date()
    start = start or today - timedelta(days=7)
    end = end or today + timedelta(days=60)
    if end < start or (end - start).days > 400:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose a range of up to 400 days.")
    ws = find_client(db, client_id) if client_id else None
    rows = scheduling.current(db, tenant_uuid(), ws.id if ws else None)
    names, camps = _names(db, rows)
    views = [_view(db, a, names, camps) for a in rows]
    tz = scheduling.scheduling_config().tz
    views = [v for v in views if start <= v.scheduled_at.astimezone(tz).date() <= end or v.overdue]
    # Posts at the same time come back in a fixed order (Postgres keeps no row order).
    views.sort(key=lambda v: (v.scheduled_at, v.campaign_id, v.placement, v.id))
    return ScheduleView(
        today=today,
        posts=views,
        publishing_today=[
            v.id
            for v in views
            if v.scheduled_at.astimezone(tz).date() == today
            and v.state in ("ready", "needs_republish", "scheduled")
        ],
        overdue=sum(1 for v in views if v.overdue),
    )


def _lineage(db: Session, post_id: str) -> Artifact:
    try:
        lineage = uuid.UUID(post_id)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such post.") from None
    rows = [a for a in scheduling.current(db, tenant_uuid()) if a.lineage_id == lineage]
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such post.")
    return rows[0]


LABEL = {
    "ready": "back to ready",
    "scheduled": "scheduled",
    "published": "published",
    "failed": "failed",
    "cancelled": "cancelled",
}


@router.post("/scheduled-posts/{post_id}/state", response_model=ScheduledPostView)
def set_state(post_id: str, body: PostStateIn, db: DbSession, who: SignedIn) -> ScheduledPostView:
    a = _lineage(db, post_id)
    sp = ScheduledPost.model_validate(a.body)
    if not scheduling.can_move(sp.state, body.state):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"A post that is {sp.state.replace('_', ' ')} cannot be marked {LABEL[body.state]}.",
        )
    if body.external_ref and not body.external_ref.startswith("https://"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Paste the post's https link.")
    actor = actor_label(who)
    new = sp.model_copy(
        update={
            "state": body.state,
            "external_ref": body.external_ref or sp.external_ref,
            "scheduled_at": body.scheduled_at or sp.scheduled_at,
            "note": body.note.strip(),
            "by": actor,
            # Marked "scheduled elsewhere" by hand: never meta_graph, which the due sweep would send.
            "publisher": "scheduler_csv"
            if body.state == "scheduled" and sp.publisher in ("manual_export", "meta_graph")
            else sp.publisher,
        }
    )
    if new.scheduled_at.tzinfo is None:
        new.scheduled_at = new.scheduled_at.replace(tzinfo=scheduling.scheduling_config().tz)
    write_artifact(
        db,
        NewArtifact(kind="ScheduledPost", body=new.model_dump(mode="json"), lineage_id=a.lineage_id),
        tenant_id=a.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=a.workspace_id,
        run_id=a.run_id,
    )
    db.add(
        AuditEvent(
            actor=actor,
            action="schedule.state",
            target=str(a.lineage_id),
            detail={"from": sp.state, "to": body.state, "ref": body.external_ref},
        )
    )
    db.commit()
    fresh = _lineage(db, post_id)
    names, camps = _names(db, [fresh])
    return _view(db, fresh, names, camps)


@router.get("/campaigns/{campaign_id}/schedule.csv")
def schedule_csv(
    campaign_id: str,
    db: DbSession,
    _: SignedIn,
    format: Literal["buffer", "metricool", "hootsuite"] = Query(default="metricool"),  # noqa: A002
    channel: str | None = None,
) -> Response:
    try:
        camp = db.get(Campaign, uuid.UUID(campaign_id))
    except ValueError:
        camp = None
    ws = db.get(Workspace, camp.workspace_id) if camp else None
    if camp is None or ws is None or ws.tenant_id != tenant_uuid():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such campaign.")
    posts = [
        ScheduledPost.model_validate(a.body)
        for a in scheduling.current(db, ws.tenant_id, ws.id)
        if a.body.get("campaign_id") == campaign_id
    ]
    posts = [p for p in posts if p.state in ("ready", "needs_republish")]
    if format in ("buffer", "hootsuite"):
        channels = sorted({p.channel for p in posts})
        if channel is None and len(channels) > 1:
            label = csv_formats().formats[format].label
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"{label} takes one file per network: choose one."
            )
        if channel is not None:
            posts = [p for p in posts if p.channel == channel]
    if not posts:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Nothing left to schedule: export the approved posts first."
        )
    if format == "hootsuite" and not any(hootsuite_takes(p) for p in posts):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Hootsuite's bulk upload cannot take these posts (stories, or a network it does not post to): "
            "use the Metricool file, or post them by hand from the export ZIP.",
        )
    posts.sort(key=lambda p: (p.scheduled_at, p.concept_id, p.placement))
    text = render(format, posts, lambda sha: scheduling.image_url(ws.tenant_id, sha))
    stamp = datetime.now(scheduling.scheduling_config().tz).strftime("%Y%m%d")
    name = f"{format}{'-' + channel if channel else ''}-{stamp}.csv"
    fmt = csv_formats().formats[format]
    return Response(
        content=text,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Format-Checked": fmt.checked,
        },
    )
