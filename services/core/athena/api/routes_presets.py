"""Higgsfield presets and batches as generation routes (ADR-0048).

Never a default: a person asks for a template by name when making a post (``preset_id`` on the post
request), or asks for more options for a finished picture (a batch). Unavailable routes are reported
before anything is queued. Every output is an ordinary plate: composited, QA-checked and
claims-checked, and an AI persona is labelled. Prices are Higgsfield's (ADR-0064).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.routes_assets import EditResult, _item, _new_version  # pyright: ignore[reportPrivateUsage]
from athena.api.routes_video import video_available
from athena.artifacts import NewArtifact, write_artifact
from athena.db.tables import Artifact, AuditEvent, WorkItem
from athena.impact import latest_for_item
from athena.llm.providers import ProviderFault
from athena.orchestration import engine
from athena.preset_routes import (
    RouteUnavailable,
    ads_brief,
    preset_config,
    render_batch,
    resolve,
)
from athena.scheduling import image_url
from athena.schemas.api import BatchCandidate, BatchInfo
from athena.schemas.production import BatchRequest, PresetBatch, PromptSpec
from athena.storage import get_store
from athena.storage.blobs import blob_key
from athena.tools import higgsfield_preset as hp

router = APIRouter(prefix="/api", tags=["presets"])


def _enqueue(ids: Iterable[uuid.UUID]) -> None:
    from athena.orchestration.queue import enqueue_step

    enqueue_step(ids)


enqueue: Callable[[Iterable[uuid.UUID]], None] = _enqueue  # tests replace this


class PresetInfo(BaseModel):
    id: str
    label: str
    uses: list[str]
    ai_persona: bool


class PresetsAvailability(BaseModel):
    enabled: bool
    available: bool
    note: str
    presets: list[PresetInfo] = Field(default_factory=list[PresetInfo])
    batch_uses: list[str] = Field(default_factory=list[str])
    max_concepts: int = 8


class BatchIn(BaseModel):
    count: int = Field(default=4, ge=1, le=8)
    use: str = "more_options"


class BatchPrice(BaseModel):
    usd: float
    count: int
    priced_by: str = "Higgsfield"


class PickIn(BaseModel):
    index: int = Field(ge=0)


def route_check(db: Session, *, preset_id: str | None, use: str) -> None:
    """Raise 409 before anything is queued when the route cannot be taken."""
    try:
        resolve(
            "preset" if preset_id else "batch",
            use,
            preset_id=preset_id,
            key_available=video_available(db),
        )
    except RouteUnavailable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.get("/presets", response_model=PresetsAvailability)
def presets_info(db: DbSession, _: SignedIn) -> PresetsAvailability:
    cfg = preset_config()
    key = video_available(db)
    if not cfg.enabled:
        note = "Templates and batches are switched off until the owner chooses which presets Athena may use."
    elif not key:
        note = "Templates and batches need a Higgsfield key: an admin adds it in Settings, Providers."
    elif not cfg.presets:
        note = "No templates are on the allowed list yet."
    else:
        note = "Pick a template when making a post, or ask for more options on a finished picture."
    return PresetsAvailability(
        enabled=cfg.enabled,
        available=cfg.enabled and key,
        note=note,
        presets=[PresetInfo(**p.model_dump()) for p in cfg.presets] if cfg.enabled else [],
        batch_uses=cfg.batch_uses,
        max_concepts=cfg.families["ads_studio"].max_concepts,
    )


def _body(db: Session, item_id: str, body: BatchIn) -> tuple[WorkItem, dict[str, object], BatchRequest, str]:
    route_check(db, preset_id=None, use=body.use)
    wi, run, ws, req = _item(db, item_id)
    if wi.state != "ready":
        raise HTTPException(status.HTTP_409_CONFLICT, "Ask for more options from a finished picture.")
    spec_art = latest_for_item(db, wi.id, "PromptSpec")
    if spec_art is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This picture has no plan to work from.")
    spec = PromptSpec.model_validate(spec_art.body)
    batch = BatchRequest(
        work_item_id="",
        source_item_id=str(wi.id),
        count=body.count,
        use=body.use,
        ratio=req.ratio,
        brand_name=ws.name,
    )
    brief = ads_brief(
        idea=req.idea or req.text.headline,
        headline=req.text.headline,
        brand=spec.brand,
        brand_name=ws.name,
        audience="",
        offering=req.offering or "",
    )
    refs = [image_url(ws.tenant_id, r.blob_sha256) for r in spec.references if r.role == "product"]
    return (
        wi,
        render_batch(brief, count=body.count, image_urls=refs),
        batch,
        preset_config().families["ads_studio"].endpoint,
    )


@router.post("/items/{work_item_id}/batch/price", response_model=BatchPrice)
def price_batch(work_item_id: str, body: BatchIn, db: DbSession, _: SignedIn) -> BatchPrice:
    _wi, sent, _batch, endpoint = _body(db, work_item_id, body)
    try:
        usd = hp.PRESET_PROVIDERS["higgsfield"].estimate(endpoint, sent)
    except ProviderFault as exc:
        raise HTTPException(
            status.HTTP_424_FAILED_DEPENDENCY, f"Higgsfield could not price this batch: {exc}"
        ) from exc
    return BatchPrice(usd=round(usd / 1e6, 4), count=body.count)


@router.post("/items/{work_item_id}/batch", response_model=BatchInfo, status_code=status.HTTP_202_ACCEPTED)
def make_batch(work_item_id: str, body: BatchIn, db: DbSession, who: SignedIn) -> BatchInfo:
    """Ask Higgsfield's Ads Studio for up to eight candidate plates for a finished picture."""
    wi, _sent, batch, _endpoint = _body(db, work_item_id, body)
    _wi, run, ws, _req = _item(db, work_item_id)
    actor = actor_label(who)
    batch_id, applied = engine.create_work_item(db, run.id, "work_item.batch")
    batch.work_item_id = str(batch_id)
    write_artifact(
        db,
        NewArtifact(kind="BatchRequest", body=batch.model_dump(mode="json")),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
        run_id=run.id,
    )
    db.add(
        AuditEvent(
            actor=actor,
            action="preset.batch",
            target=str(wi.id),
            detail={"batch": str(batch_id), "count": body.count, "use": body.use},
        )
    )
    db.commit()
    enqueue(applied.all_step_run_ids())
    db.expire_all()
    return batches_for(db, wi.id)[-1]


@router.get("/items/{work_item_id}/batches", response_model=list[BatchInfo])
def list_batches(work_item_id: str, db: DbSession, _: SignedIn) -> list[BatchInfo]:
    wi, _run, _ws, _req = _item(db, work_item_id)
    return batches_for(db, wi.id)


@router.post(
    "/items/{work_item_id}/batch/{batch_id}/pick",
    response_model=EditResult,
    status_code=status.HTTP_202_ACCEPTED,
)
def pick(work_item_id: str, batch_id: str, body: PickIn, db: DbSession, who: SignedIn) -> EditResult:
    """Use one candidate as the picture's plate: a new version, composited and checked like any plate."""
    wi, run, ws, req = _item(db, work_item_id)
    art = latest_for_item(db, uuid.UUID(batch_id), "PresetBatch")
    if art is None or PresetBatch.model_validate(art.body).source_item_id != str(wi.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such batch for this picture.")
    found = PresetBatch.model_validate(art.body)
    if body.index >= len(found.candidates):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "There is no such option.")
    new = req.model_copy(
        update={
            "source": "plate",
            "plate_sha256": found.candidates[body.index],
            "version": req.version + 1,
            "supersedes": str(wi.id),
            "preset_id": None,
        }
    )
    return _new_version(db, run, ws, req, wi, new, actor_label(who), f"Option {body.index + 1} of a batch")


def batches_for(db: Session, item_id: uuid.UUID) -> list[BatchInfo]:
    from athena.api.plan_view import item_step_views
    from athena.api.routes_clients import tenant_uuid

    out: list[BatchInfo] = []
    run_id = db.scalar(select(WorkItem.run_id).where(WorkItem.id == item_id))
    if run_id is None:
        return out
    for a in db.scalars(
        select(Artifact)
        .where(Artifact.run_id == run_id, Artifact.kind == "BatchRequest")
        .order_by(Artifact.created_at)
    ):
        req = BatchRequest.model_validate(a.body)
        if req.source_item_id != str(item_id):
            continue
        bid = uuid.UUID(req.work_item_id)
        wi = db.get(WorkItem, bid)
        info = BatchInfo(
            id=req.work_item_id,
            state=wi.state if wi else "missing",
            count=req.count,
            steps=item_step_views(db, bid),
        )
        done = latest_for_item(db, bid, "PresetBatch")
        if done is not None:
            found = PresetBatch.model_validate(done.body)
            info.candidates = [
                BatchCandidate(index=i, url=get_store().signed_url(blob_key(tenant_uuid(), sha), seconds=900))
                for i, sha in enumerate(found.candidates)
            ]
            info.cost_usd = round(found.cost_usd_micros / 1e6, 4)
        if info.state == "needs_attention":
            notes = [s.note for s in info.steps if s.note]
            info.error = notes[-1] if notes else "The batch could not be made."
        out.append(info)
    return out
