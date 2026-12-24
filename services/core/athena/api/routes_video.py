"""Short clips from finished pictures (ADR-0008), through the Higgsfield API.

Available only when a Higgsfield key is saved. A clip is a new work item in the same run, so it
goes through the run engine, the budget checks and metering like every other paid step.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena import consent
from athena.api.deps import DbSession, SignedIn, actor_label
from athena.artifacts import NewArtifact, write_artifact
from athena.db.tables import Artifact, AuditEvent, Campaign, WorkItem
from athena.orchestration import engine
from athena.schemas.api import VideoClip
from athena.schemas.production import VideoRequest
from athena.secrets import providers as creds
from athena.storage import get_store
from athena.storage.blobs import blob_key
from athena.tools.video_gen import video_config

router = APIRouter(prefix="/api", tags=["video"])


def _enqueue(ids: Iterable[uuid.UUID]) -> None:
    from athena.orchestration.queue import enqueue_step

    enqueue_step(ids)


enqueue: Callable[[Iterable[uuid.UUID]], None] = _enqueue  # tests replace this


class VideoModelInfo(BaseModel):
    label: str
    durations: list[int]
    sound: bool = False
    purpose: Literal["draft", "final", "other"] = "other"  # which use the config routes to it


class VideoInfo(BaseModel):
    available: bool
    note: str
    models: list[VideoModelInfo] = Field(default_factory=list[VideoModelInfo])
    pricing: str = "Higgsfield prices each clip when it is asked for (model, length and sound)."


class VideoIn(BaseModel):
    motion: str = Field(min_length=3, max_length=600)
    duration: int = Field(default=5, ge=3, le=15)
    purpose: Literal["draft", "final"] = "draft"  # the cheaper model unless a person asks for final
    sound: bool = False


class VideoPriceIn(BaseModel):
    motion: str = Field(default="A slow push in", min_length=3, max_length=600)
    duration: int = Field(default=5, ge=3, le=15)
    purpose: Literal["draft", "final"] = "draft"
    sound: bool = False


class VideoPrice(BaseModel):
    """Higgsfield's own price for this clip (ADR-0064); nothing was spent asking."""

    label: str
    duration: int
    sound: bool
    usd: float
    priced_by: Literal["Higgsfield"] = "Higgsfield"


def video_available(db: Session) -> bool:
    return creds.resolve(db, "higgsfield") is not None


@router.get("/video", response_model=VideoInfo)
def video_info(db: DbSession, _: SignedIn) -> VideoInfo:
    cfg = video_config()
    ok = video_available(db)
    return VideoInfo(
        available=ok,
        note="Short clips from a finished picture, through Higgsfield."
        if ok
        else "Video needs a Higgsfield key: an admin adds it under Settings, Providers.",
        models=[
            VideoModelInfo(
                label=m.label,
                durations=m.durations,
                sound=m.sound,
                purpose="draft" if m.ref == cfg.draft else "final" if m.ref == cfg.final else "other",
            )
            for m in cfg.models
        ],
    )


def clips_for(db: Session, run_id: uuid.UUID, tenant_id: uuid.UUID) -> dict[str, list[VideoClip]]:
    """The clips made from each picture of a run, newest last."""
    out: dict[str, list[VideoClip]] = {}
    for a in db.scalars(
        select(Artifact)
        .where(Artifact.run_id == run_id, Artifact.kind == "VideoRequest")
        .order_by(Artifact.created_at)
    ):
        req = VideoRequest.model_validate(a.body)
        if req.reel_id is not None:
            continue  # a shot of a reel belongs to the reel (ADR-0038), not to its picture
        wi = db.get(WorkItem, uuid.UUID(req.work_item_id))
        clip = VideoClip(id=req.work_item_id, state=wi.state if wi else "missing", duration=req.duration)
        from athena.impact import latest_for_item

        asset = latest_for_item(db, uuid.UUID(req.work_item_id), "VideoAsset")
        if asset is not None:
            clip.url = get_store().signed_url(
                blob_key(tenant_id, str(asset.body["blob_sha256"])), seconds=900
            )
            clip.cost_usd = float(asset.body.get("cost_usd", 0))
            clip.model = str(asset.body.get("model", ""))
            clip.duration = int(asset.body.get("duration", req.duration))
        if wi is not None and wi.state == "needs_attention":
            clip.error = why_stopped(db, wi.id)
        out.setdefault(req.source_item_id, []).append(clip)
    return out


@router.post("/items/{work_item_id}/video/price", response_model=VideoPrice)
def price_video(work_item_id: str, body: VideoPriceIn, db: DbSession, _: SignedIn) -> VideoPrice:
    """Ask Higgsfield what this clip will cost, with the same request the step will send."""
    from athena.api.routes_assets import _item, _latest  # pyright: ignore[reportPrivateUsage]
    from athena.llm.providers import ProviderFault
    from athena.scheduling import image_url
    from athena.tools import video_gen

    if not video_available(db):
        raise HTTPException(status.HTTP_409_CONFLICT, "Video needs a Higgsfield key (Settings, Providers).")
    wi, _run, ws, req = _item(db, work_item_id)
    asset = _latest(db, wi.id, "Asset")
    if asset is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This picture has no image yet.")
    cfg = video_config()
    model = cfg.model(cfg.final if body.purpose == "final" else cfg.draft)
    sent = video_gen.render_higgsfield(
        model,
        prompt=body.motion,
        image_url=image_url(ws.tenant_id, str(asset.body["blob_sha256"])),
        duration=body.duration,
        ratio=req.ratio,
        sound=body.sound,
    )
    try:
        usd = video_gen.VIDEO_PROVIDERS["higgsfield"].estimate(model.endpoint, dict(sent))
    except ProviderFault as exc:
        raise HTTPException(
            status.HTTP_424_FAILED_DEPENDENCY, f"Higgsfield could not price this clip: {exc}"
        ) from exc
    return VideoPrice(
        label=model.label, duration=int(sent["duration"]), sound=body.sound, usd=round(usd / 1e6, 4)
    )


@router.post("/items/{work_item_id}/video", response_model=VideoClip, status_code=status.HTTP_202_ACCEPTED)
def make_video(work_item_id: str, body: VideoIn, db: DbSession, who: SignedIn) -> VideoClip:
    """Bring a finished picture to life as a short clip. Metered and budget-checked in the step."""
    from athena.api.routes_assets import _item, _latest  # pyright: ignore[reportPrivateUsage]

    if not video_available(db):
        raise HTTPException(status.HTTP_409_CONFLICT, "Video needs a Higgsfield key (Settings, Providers).")
    wi, run, ws, req = _item(db, work_item_id)
    if wi.state != "ready":
        raise HTTPException(status.HTTP_409_CONFLICT, "Make a video from a finished picture.")
    asset = _latest(db, wi.id, "Asset")
    if asset is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This picture has no image yet.")
    spec = _latest(db, wi.id, "PromptSpec")
    refs = [str(r.get("blob_sha256")) for r in (spec.body.get("references", []) if spec is not None else [])]
    names = consent.photos_without_consent(db, ws.id, refs)
    if names:  # ADR-0024: no animation of people in a client photo without their consent
        raise HTTPException(status.HTTP_409_CONFLICT, consent.message(names, "a video"))
    item_id, applied = engine.create_work_item(db, run.id, "work_item.video")
    actor = actor_label(who)
    video = VideoRequest(
        work_item_id=str(item_id),
        source_item_id=str(wi.id),
        keyframe_sha256=str(asset.body["blob_sha256"]),  # the finished post: text and logo included
        ratio=req.ratio,
        motion=body.motion.strip(),
        duration=body.duration,
        purpose=body.purpose,
        sound=body.sound,
        funding_source="agency",  # video runs on Higgsfield's API and the agency's balance (ADR-0047)
        concept_id=req.concept_id,
    )
    write_artifact(
        db,
        NewArtifact(kind="VideoRequest", body=video.model_dump(mode="json")),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
        run_id=run.id,
    )
    camp = db.scalars(select(Campaign).where(Campaign.run_id == run.id)).first()
    db.add(
        AuditEvent(
            actor=actor,
            action="video.make",
            target=str(wi.id),
            detail={
                "clip": str(item_id),
                "duration": body.duration,
                "campaign": str(camp.id) if camp else None,
            },
        )
    )
    db.commit()
    enqueue(applied.all_step_run_ids())
    db.expire_all()
    clip = clips_for(db, run.id, ws.tenant_id).get(str(wi.id), [])
    return next(
        (c for c in clip if c.id == str(item_id)),
        VideoClip(id=str(item_id), state="animating", duration=body.duration),
    )


def why_stopped(db: Session, item_id: uuid.UUID) -> str:
    """The reason a clip needs attention: the provider's, or the step's error."""
    from athena.db.tables import RunEvent, StepRun

    wi = db.get(WorkItem, item_id)
    if wi is None:
        return "The clip was not found."
    ev = db.scalars(
        select(RunEvent)
        .where(RunEvent.run_id == wi.run_id, RunEvent.event == "item.video_failed")
        .order_by(RunEvent.id.desc())
    ).all()
    for e in ev:
        if (e.data or {}).get("work_item_id") == str(wi.id):
            return str((e.data or {}).get("reason") or "")
    sr = db.scalars(
        select(StepRun)
        .where(StepRun.work_item_id == wi.id, StepRun.status == "failed")
        .order_by(StepRun.finished_at.desc())
    ).first()
    return (
        str((sr.error or {}).get("message", "")) if sr is not None and sr.error else "Something went wrong."
    )
