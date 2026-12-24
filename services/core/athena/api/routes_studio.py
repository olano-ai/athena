"""Pictures and videos outside a post, for the agency or attributed to a client or campaign (ADR-0058)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.orm import Session

from athena import studio
from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.routes_clients import find_client, tenant_uuid
from athena.api.routes_models import available_providers
from athena.db.tables import AssistantAttachment, AuditEvent, Campaign, StudioJob, Workspace
from athena.metering.ledger import agency_cap, month_key, tenant_month_spend
from athena.renderers.image_prompts import Unrenderable, render_studio
from athena.schemas.api import (
    StudioImageIn,
    StudioInfo,
    StudioJobView,
    StudioMedia,
    StudioModel,
    StudioSpendIn,
    StudioVideoIn,
    StudioVideoPrice,
)
from athena.storage.blobs import blob_key, get_store
from athena.tools import video_gen

router = APIRouter(prefix="/api/studio", tags=["studio"])


def _usd(micros: int | None) -> float:
    return round((micros or 0) / 1e6, 4)


def attribution(db: Session, body: StudioSpendIn) -> studio.Attribution:
    ws = find_client(db, body.client_id) if body.client_id else None
    camp = None
    if body.campaign_id:
        try:
            camp = db.get(Campaign, uuid.UUID(body.campaign_id))
        except ValueError:
            camp = None
        if camp is None or camp.deleted_at is not None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such campaign.")
        if ws is None:
            ws = find_client(db, str(camp.workspace_id))
        elif camp.workspace_id != ws.id:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "That campaign belongs to another client."
            )
    return studio.Attribution(ws, camp)


def view(db: Session, job: StudioJob) -> StudioJobView:
    result = None
    if job.result_id:
        att = db.get_one(AssistantAttachment, job.result_id)
        result = StudioMedia(
            id=str(att.id),
            filename=att.filename,
            kind="video" if att.kind == "video" else "image",
            mime=att.mime,
            size=att.size,
            url=get_store().signed_url(
                blob_key(tenant_uuid(), att.blob_sha256.hex()), seconds=3600, filename=att.filename
            ),
        )
    ws = db.get(Workspace, job.workspace_id) if job.workspace_id else None
    camp = db.get(Campaign, job.campaign_id) if job.campaign_id else None
    return StudioJobView(
        id=str(job.id),
        kind="video" if job.kind == "video" else "image",
        status=job.status,  # type: ignore[arg-type]
        prompt=job.prompt,
        model=job.model_ref,
        estimate_usd=_usd(job.estimate_usd_micros),
        cost_usd=_usd(job.cost_usd_micros),
        client_id=str(ws.id) if ws else None,
        campaign_id=str(camp.id) if camp else None,
        attributed_to=studio.Attribution(ws, camp).label,
        error=job.error,
        result=result,
        poll_seconds=studio.wait_seconds() if job.status == "running" else None,
        created_at=job.created_at,
    )


def _fail(exc: studio.StudioError) -> HTTPException:
    return HTTPException(exc.status, str(exc))


@router.get("", response_model=StudioInfo)
def studio_info(db: DbSession, _: SignedIn) -> StudioInfo:
    available = available_providers(db)
    images: list[StudioModel] = []
    for m in studio.image_models(db):
        prices: dict[str, float | None] = {}
        for purpose in ("draft", "final"):
            try:
                prices[purpose] = _usd(
                    render_studio("x", m, ratio="4:5", purpose=purpose).estimate_usd_micros(m)
                )
            except Unrenderable:
                prices[purpose] = None
        images.append(
            StudioModel(
                ref=m.ref,
                label=m.label or m.model_id,
                available=m.provider in available,
                draft_usd=prices["draft"],
                final_usd=prices["final"],
            )
        )
    cfg = video_gen.video_config()
    videos = [
        StudioModel(
            ref=v.ref,
            label=v.label,
            available="higgsfield" in available,
            durations=v.durations,
            sound=v.sound,
        )
        for v in cfg.models
    ]
    cap = agency_cap(db)
    return StudioInfo(
        image_models=images,
        video_models=videos,
        agency_cap_usd=_usd(cap) if cap is not None else None,
        agency_spent_usd=_usd(tenant_month_spend(db, tenant_uuid(), month_key(datetime.now(UTC)))),
    )


@router.post("/images", response_model=StudioJobView, status_code=status.HTTP_201_CREATED)
def make_image(body: StudioImageIn, db: DbSession, who: SignedIn) -> StudioJobView:
    """Make one picture now (10 to 60 seconds). Spend is the agency's unless a client is given."""
    user, _session = who
    spend = attribution(db, body)
    try:
        job = studio.make_image(
            db,
            user,
            actor_label(who),
            prompt=body.prompt,
            ratio=body.ratio,
            purpose=body.quality,
            spend=spend,
            reference_ids=body.reference_ids,
            model_ref=body.model,
        )
    except studio.StudioError as exc:
        db.commit()  # keep the failed job's record
        raise _fail(exc) from exc
    db.add(
        AuditEvent(
            actor=actor_label(who),
            action="studio.image",
            target=str(job.id),
            detail={"attributed_to": spend.label, "cost_usd": _usd(job.cost_usd_micros)},
        )
    )
    return view(db, job)


@router.post("/videos", response_model=StudioJobView, status_code=status.HTTP_202_ACCEPTED)
def make_video(body: StudioVideoIn, db: DbSession, who: SignedIn) -> StudioJobView:
    """Start a clip from one of your pictures; look at GET /api/studio/jobs/{id} until it is done."""
    user, _session = who
    spend = attribution(db, body)
    try:
        job = studio.start_video(
            db,
            user,
            actor_label(who),
            image_id=body.image_id,
            prompt=body.prompt,
            duration=body.duration,
            purpose=body.quality,
            spend=spend,
            sound=body.sound,
            model_ref=body.model,
        )
    except studio.StudioError as exc:
        db.commit()
        raise _fail(exc) from exc
    db.add(
        AuditEvent(
            actor=actor_label(who),
            action="studio.video",
            target=str(job.id),
            detail={"attributed_to": spend.label, "estimate_usd": _usd(job.estimate_usd_micros)},
        )
    )
    return view(db, job)


@router.post("/videos/price", response_model=StudioVideoPrice)
def price_video(body: StudioVideoIn, db: DbSession, who: SignedIn) -> StudioVideoPrice:
    """What Higgsfield will charge for this clip, asked of Higgsfield. Starts and spends nothing."""
    user, _session = who
    try:
        plan = studio.plan_video(
            db,
            user,
            image_id=body.image_id,
            prompt=body.prompt,
            duration=body.duration,
            purpose=body.quality,
            sound=body.sound,
            model_ref=body.model,
        )
    except studio.StudioError as exc:
        raise _fail(exc) from exc
    return StudioVideoPrice(
        model=plan.model.ref,
        label=plan.model.label,
        duration=plan.seconds,
        sound=body.sound,
        usd=_usd(plan.usd_micros),
    )


@router.get("/jobs/{job_id}", response_model=StudioJobView)
def get_job(job_id: str, db: DbSession, who: SignedIn) -> StudioJobView:
    """A job's state; a running video is checked with Higgsfield once per call."""
    user, _session = who
    try:
        job = db.get(StudioJob, uuid.UUID(job_id))
    except ValueError:
        job = None
    if job is None or job.tenant_id != tenant_uuid() or job.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such picture or video.")
    return view(db, studio.refresh_video(db, job))
