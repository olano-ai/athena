"""Publishing through the Meta Graph API (ADR-0043): a client's connection, Publish now and Schedule.

A person always presses Publish or Schedule (ADR-0042, ADR-0043); auto mode never does. A post a
person scheduled here is published at its time by ``publish_due``, as that person, unless it changed
since (``needs_republish``) or was cancelled. The Page access token is checked with Meta, sealed
(ADR-0028), shown only by its last four characters and never logged or sent to a model.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from athena import scheduling
from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.routes_clients import find_client, tenant_uuid
from athena.api.routes_schedule import _lineage, _names, _view  # pyright: ignore[reportPrivateUsage]
from athena.artifacts import NewArtifact, write_artifact
from athena.db.tables import Artifact, AssetExternalRef, AuditEvent, ChannelConnection
from athena.publishers import meta_graph
from athena.schemas.api import ScheduledPostView
from athena.schemas.publishing import ScheduledPost
from athena.secrets.crypto import SecretsUnavailable, seal, unseal
from athena.secrets.providers import master_key
from athena.social_sources import connection_aad

router = APIRouter(prefix="/api", tags=["publishing"])
PUBLISHABLE = {"ready", "needs_republish", "failed", "scheduled"}


class MetaConnectionIn(BaseModel):
    page_id: str = Field(pattern=r"^\d{5,30}$")
    ig_user_id: str | None = Field(default=None, pattern=r"^\d{5,30}$")
    token: str = Field(min_length=20, max_length=1000)


class MetaConnection(BaseModel):
    connected: bool
    page_id: str | None = None
    ig_user_id: str | None = None
    label: str | None = None
    token_suffix: str | None = None
    checked_at: datetime | None = None
    api_version: str
    by: str | None = None


class PublishIn(BaseModel):
    confirm: bool = Field(
        description="The person saw the post, the account and the time, and pressed Publish."
    )


class ScheduleIn(BaseModel):
    confirm: bool = Field(
        description="The person saw the post, the account and the time, and pressed Schedule."
    )
    scheduled_at: datetime | None = Field(default=None, description="A new time; the post's own when absent.")


def _aad(workspace_id: uuid.UUID) -> bytes:
    return connection_aad(workspace_id)


def _connection(db: Session, workspace_id: uuid.UUID) -> ChannelConnection | None:
    return db.get(ChannelConnection, (workspace_id, "meta"))


def _out(c: ChannelConnection | None) -> MetaConnection:
    v = meta_graph.graph_config().version
    if c is None:
        return MetaConnection(connected=False, api_version=v)
    return MetaConnection(
        connected=True,
        page_id=c.page_id,
        ig_user_id=c.ig_user_id,
        label=c.label,
        token_suffix=c.token_suffix,
        checked_at=c.checked_at,
        api_version=v,
        by=c.created_by,
    )


def _master() -> bytes:
    try:
        return master_key()
    except SecretsUnavailable as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Connections need the encryption key (ATHENA_SECRETS_KEY)."
        ) from exc


def publisher(token: str) -> meta_graph.MetaGraphPublisher:
    """The transport; tests replace this."""
    return meta_graph.MetaGraphPublisher(token)


@router.get("/clients/{client_id}/meta", response_model=MetaConnection)
def get_meta(client_id: str, db: DbSession, _: SignedIn) -> MetaConnection:
    return _out(_connection(db, find_client(db, client_id).id))


@router.put("/clients/{client_id}/meta", response_model=MetaConnection)
def connect_meta(client_id: str, body: MetaConnectionIn, db: DbSession, who: SignedIn) -> MetaConnection:
    ws = find_client(db, client_id)
    master = _master()
    try:
        name = publisher(body.token).check(body.page_id)
    except meta_graph.PublishError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{exc}. Nothing was saved.") from exc
    c = _connection(db, ws.id) or ChannelConnection(workspace_id=ws.id, provider="meta")
    c.page_id, c.ig_user_id, c.label = body.page_id, body.ig_user_id, name[:200]
    c.token_sealed, c.token_suffix = seal(master, body.token, _aad(ws.id)), body.token[-4:]
    c.created_by, c.checked_at = actor_label(who), datetime.now(UTC)
    db.add(c)
    db.add(
        AuditEvent(
            actor=actor_label(who),
            action="meta.connect",
            target=str(ws.id),
            detail={"page_id": body.page_id, "ig_user_id": body.ig_user_id, "label": c.label},
        )
    )
    db.flush()
    return _out(c)


@router.delete("/clients/{client_id}/meta", status_code=status.HTTP_204_NO_CONTENT)
def disconnect_meta(client_id: str, db: DbSession, who: SignedIn) -> None:
    ws = find_client(db, client_id)
    c = _connection(db, ws.id)
    if c is not None:
        db.delete(c)
        db.add(AuditEvent(actor=actor_label(who), action="meta.disconnect", target=str(ws.id), detail={}))


def _ai_made(
    db: Session, run_id: uuid.UUID | None, shas: list[str], video_sha: str | None = None
) -> tuple[bool, dict[str, uuid.UUID]]:
    """Whether any frame's picture was AI-made (ADR-0024), and each frame's Asset artifact id.

    A video or reel is always AI-made: it is animated from a picture by a video model (ADR-0008,
    ADR-0038), so a post that carries one is flagged. Its VideoAsset or ReelAsset id is included.
    """
    assets = db.scalars(
        select(Artifact).where(
            Artifact.run_id == run_id, Artifact.kind == "Asset", Artifact.body["blob_sha256"].astext.in_(shas)
        )
    ).all()
    ids = {str(a.body["blob_sha256"]): a.artifact_id for a in assets}
    ai = any(a.body.get("plate_source") == "generated" for a in assets)
    if video_sha:
        videos = db.scalars(
            select(Artifact).where(
                Artifact.run_id == run_id,
                Artifact.kind.in_(["VideoAsset", "ReelAsset"]),
                Artifact.body["blob_sha256"].astext == video_sha,
            )
        ).all()
        for v in videos:
            ids[video_sha] = v.artifact_id
        ai = True
    return ai, ids


def _ready_to_publish(
    db: Session, a: Artifact, sp: ScheduledPost
) -> tuple[ChannelConnection, list[str], str | None]:
    """Everything Meta needs is in place, or a 409 that says what to fix."""
    if sp.channel not in ("instagram", "facebook"):
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Athena publishes to Instagram and Facebook, not {sp.channel}."
        )
    assert a.workspace_id is not None
    conn = _connection(db, a.workspace_id)
    if conn is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Connect this client's Facebook Page first (client page)."
        )
    if sp.channel == "instagram" and not conn.ig_user_id:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Add the client's Instagram account id to the connection."
        )
    urls = [scheduling.image_url(a.tenant_id, s) for s in meta_graph.frames(sp)]
    video_url = scheduling.video_url(a.tenant_id, sp.video.blob_sha256) if sp.video else None
    links = [*urls, *([video_url] if video_url else [])]
    if not all(u.startswith("https://") for u in links):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Meta fetches the pictures and videos from a public https link; "
            "set ATHENA_PUBLIC_URL or Spaces first.",
        )
    if problem := meta_graph.video_problem(sp, meta_graph.video_kind(sp)):
        raise HTTPException(status.HTTP_409_CONFLICT, f"{problem}.")
    return conn, urls, video_url


def _lock_latest(db: Session, a: Artifact) -> Artifact:
    """One publisher at a time per post: a person's Publish and the due sweep never both send it."""
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext(str(a.lineage_id)))))
    return db.scalars(
        select(Artifact).where(Artifact.lineage_id == a.lineage_id).order_by(Artifact.version.desc()).limit(1)
    ).one()


def _write(db: Session, a: Artifact, new: ScheduledPost, actor: str) -> None:
    write_artifact(
        db,
        NewArtifact(kind="ScheduledPost", body=new.model_dump(mode="json"), lineage_id=a.lineage_id),
        tenant_id=a.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=a.workspace_id,
        run_id=a.run_id,
    )


def publish_post(db: Session, a: Artifact, actor: str) -> str | None:
    """Send one post to Meta and write the new version; the error in plain words, or None."""
    sp = ScheduledPost.model_validate(a.body)
    conn, urls, video_url = _ready_to_publish(db, a, sp)
    assert a.workspace_id is not None
    token = unseal(_master(), conn.token_sealed, _aad(a.workspace_id))
    shas = meta_graph.frames(sp)
    video_sha = sp.video.blob_sha256 if sp.video else None
    ai_made, asset_ids = _ai_made(db, a.run_id, shas, video_sha)
    try:
        pub = publisher(token)
        if sp.channel == "instagram":
            ids = pub.publish_instagram(str(conn.ig_user_id), sp, urls, ai_made, video_url)
        else:
            ids = pub.publish_facebook(conn.page_id, sp, urls, video_url)
        new = sp.model_copy(
            update={
                "state": "published",
                "publisher": "meta_graph",
                "external_ref": f"meta:{sp.channel}:{','.join(ids)}"[:500],
                "note": "",
                "by": actor,
            }
        )
        if video_sha and video_sha in asset_ids:
            db.add(
                AssetExternalRef(
                    artifact_id=asset_ids[video_sha],
                    platform=f"meta_{sp.channel}",
                    external_id=f"{ids[0]}#video",
                )
            )
        for n, sha in enumerate(shas):
            if sha in asset_ids:
                db.add(
                    AssetExternalRef(
                        artifact_id=asset_ids[sha],
                        platform=f"meta_{sp.channel}",
                        external_id=f"{ids[0]}#{n + 1}",
                    )
                )
        failed = None
    except meta_graph.PublishError as exc:
        new = sp.model_copy(
            update={"state": "failed", "publisher": "meta_graph", "note": str(exc)[:300], "by": actor}
        )
        failed = str(exc)
    _write(db, a, new, actor)
    db.add(
        AuditEvent(
            actor=actor,
            action="schedule.publish",
            target=str(a.lineage_id),
            detail={"channel": sp.channel, "ok": failed is None, "ref": new.external_ref, "error": failed},
        )
    )
    return failed


def _fresh_view(db: Session, a: Artifact) -> ScheduledPostView:
    rows = [r for r in scheduling.current(db, a.tenant_id) if r.lineage_id == a.lineage_id]
    names, camps = _names(db, rows)
    return _view(db, rows[0], names, camps)


@router.post("/scheduled-posts/{post_id}/publish", response_model=ScheduledPostView)
def publish_now(post_id: str, body: PublishIn, db: DbSession, who: SignedIn) -> ScheduledPostView:
    if not body.confirm:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Press Publish to confirm.")
    a = _lock_latest(db, _lineage(db, post_id))
    sp = ScheduledPost.model_validate(a.body)
    if sp.state not in PUBLISHABLE:
        raise HTTPException(status.HTTP_409_CONFLICT, f"This post is {sp.state.replace('_', ' ')}.")
    failed = publish_post(db, a, actor_label(who))
    db.commit()
    if failed:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Not published: {failed}.")
    return _fresh_view(db, a)


@router.post("/scheduled-posts/{post_id}/schedule", response_model=ScheduledPostView)
def schedule_on_meta(post_id: str, body: ScheduleIn, db: DbSession, who: SignedIn) -> ScheduledPostView:
    """Schedule: Athena publishes the post at its time, as the person who pressed this (ADR-0043)."""
    if not body.confirm:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Press Schedule to confirm.")
    a = _lock_latest(db, _lineage(db, post_id))
    sp = ScheduledPost.model_validate(a.body)
    if sp.state not in PUBLISHABLE:
        raise HTTPException(status.HTTP_409_CONFLICT, f"This post is {sp.state.replace('_', ' ')}.")
    _ready_to_publish(db, a, sp)
    at = body.scheduled_at or sp.scheduled_at
    if at.tzinfo is None:
        at = at.replace(tzinfo=scheduling.scheduling_config().tz)
    if at <= datetime.now(UTC) + timedelta(minutes=1):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Pick a time in the future, or press Publish now."
        )
    actor = actor_label(who)
    new = sp.model_copy(
        update={"state": "scheduled", "publisher": "meta_graph", "scheduled_at": at, "note": "", "by": actor}
    )
    _write(db, a, new, actor)
    db.add(
        AuditEvent(
            actor=actor,
            action="schedule.meta",
            target=str(a.lineage_id),
            detail={"channel": sp.channel, "at": at.isoformat(), "from": sp.state},
        )
    )
    db.commit()
    return _fresh_view(db, a)


def publish_due(db: Session, now: datetime | None = None) -> list[str]:
    """Publish every post a person scheduled through Athena whose time has come (the worker, each minute).

    A post that missed its time by more than ``late_minutes`` (the worker was down) is not sent late:
    it is marked failed, saying so, for a person to publish or reschedule.
    """
    now = now or datetime.now(UTC)
    late = timedelta(minutes=scheduling.scheduling_config().late_minutes)
    done: list[str] = []
    for row in scheduling.current(db, tenant_uuid()):
        sp = ScheduledPost.model_validate(row.body)
        if sp.state != "scheduled" or sp.publisher != "meta_graph" or sp.scheduled_at > now:
            continue
        a = _lock_latest(db, row)
        sp = ScheduledPost.model_validate(a.body)
        if sp.state != "scheduled" or sp.publisher != "meta_graph":
            db.commit()
            continue  # someone changed it in the meantime
        actor = f"{sp.by or 'staff'} (scheduled)"
        if now - sp.scheduled_at > late:
            local = sp.scheduled_at.astimezone(scheduling.scheduling_config().tz)
            note = (
                f"Missed its time ({local:%d %b %H:%M}) by more than {int(late.total_seconds() // 60)} "
                "minutes, so it was not sent late. Publish it now or pick a new time."
            )
            _write(db, a, sp.model_copy(update={"state": "failed", "note": note}), actor)
            done.append(f"{a.lineage_id}: late")
        else:
            try:
                failed = publish_post(db, a, actor)
            except HTTPException as exc:  # the connection or links went away after scheduling
                failed = str(exc.detail)
                _write(db, a, sp.model_copy(update={"state": "failed", "note": failed[:300]}), actor)
            done.append(f"{a.lineage_id}: {failed or 'published'}")
        db.commit()
    return done
