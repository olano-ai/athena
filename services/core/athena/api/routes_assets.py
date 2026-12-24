"""Edit with AI on one picture (ADR-0054 section 6), for campaign posts and stand-alone posts.

``propose`` turns the person's words into one typed change (text and layout, replace the photo, or edit
the image) with its cost; nothing changes. ``apply`` makes a new version of that frame as a new work
item in the same run, so it goes through the same compositing, checks and critic. Text and photo
changes cost no generation; an image edit is metered and budget-checked like any generation (ADR-0044).
``restore`` brings back an earlier version by re-laying out its picture, free.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.llm_help import with_llm
from athena.api.routes_clients import tenant_uuid
from athena.api.routes_posts import generation_info
from athena.artifacts import NewArtifact, write_artifact
from athena.db.tables import (
    Artifact,
    AuditEvent,
    Campaign,
    PipelineRun,
    Provenance,
    RevisionRound,
    StepRun,
    Upload,
    WorkItem,
    Workspace,
)
from athena.generation import generation_config
from athena.llm import call_structured, quote_untrusted
from athena.metering.ledger import check_campaign, check_workspace_month, month_key
from athena.orchestration import engine
from athena.prompts.registry import get_prompt
from athena.renderers.compose import families
from athena.schemas.production import Asset, AssetEditPlan, PostRequest, PromptSpec, TextLayers
from athena.storage import get_store
from athena.storage.blobs import BlobMissing, blob_key

router = APIRouter(prefix="/api", tags=["assets"])
EDIT_ESTIMATE_USD_MICROS = 30_000


def _enqueue(ids: Iterable[uuid.UUID]) -> None:
    from athena.orchestration.queue import enqueue_step

    enqueue_step(ids)


enqueue: Callable[[Iterable[uuid.UUID]], None] = _enqueue  # tests replace this


class EditRequest(BaseModel):
    message: str = Field(min_length=3, max_length=2000)
    file_ids: list[str] = Field(default_factory=list[str], max_length=3)


class EditProposal(BaseModel):
    plan: AssetEditPlan
    cost_usd: float
    note: str


class EditResult(BaseModel):
    work_item_id: str
    version: int
    kind: str
    run_id: str
    campaign_id: str | None = None


def _item(db: Session, work_item_id: str) -> tuple[WorkItem, PipelineRun, Workspace, PostRequest]:
    try:
        wid = uuid.UUID(work_item_id)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such picture.") from None
    wi = db.get(WorkItem, wid)
    run = db.get(PipelineRun, wi.run_id) if wi else None
    ws = db.get(Workspace, run.workspace_id) if run and run.workspace_id else None
    if wi is None or run is None or ws is None or ws.tenant_id != tenant_uuid():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such picture.")
    req_art = next(
        (
            a
            for a in db.scalars(
                select(Artifact).where(Artifact.run_id == run.id, Artifact.kind == "PostRequest")
            )
            if a.body.get("work_item_id") == work_item_id
        ),
        None,
    )
    if req_art is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such picture.")
    return wi, run, ws, PostRequest.model_validate(req_art.body)


def _latest(db: Session, item_id: uuid.UUID, kind: str) -> Artifact | None:
    return db.scalars(
        select(Artifact)
        .join(Provenance, Provenance.artifact_id == Artifact.artifact_id)
        .join(StepRun, StepRun.id == Provenance.step_run_id)
        .where(StepRun.work_item_id == item_id, Artifact.kind == kind)
        .order_by(Artifact.created_at.desc())
        .limit(1)
    ).first()


def _edit_cost_usd(db: Session) -> float:
    info = generation_info(db)
    return info.final_usd if info.final_usd is not None else generation_config().ceilings.final_usd


@router.post("/items/{work_item_id}/edit/propose", response_model=EditProposal)
def propose(work_item_id: str, body: EditRequest, db: DbSession, _: SignedIn) -> EditProposal:
    wi, _run, ws, req = _item(db, work_item_id)
    if wi.state not in ("ready", "needs_attention"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Wait until this picture is made.")
    photos = []
    for fid in body.file_ids:
        try:
            up = db.get(Upload, uuid.UUID(fid))
        except ValueError:
            up = None
        if up is None or up.workspace_id != ws.id or up.kind != "image":
            raise HTTPException(status.HTTP_404_NOT_FOUND, "An attached photo was not found for this client.")
        photos.append(up)
    spec_art = _latest(db, wi.id, "PromptSpec")
    picture = ""
    if spec_art is not None:
        spec = PromptSpec.model_validate(spec_art.body)
        picture = spec.subject or ("the client's own photo" if spec.media_source == "supplied" else "")
    templates = ", ".join(f"{f.name} ({f.label})" for f in families().values())
    attached = "\n".join(f"- {u.id}: {u.filename}" for u in photos) or "(none)"
    user = (
        f"The person asks: {body.message}\n\nAttached photos:\n{attached}\n\nTemplates: {templates}\n\n"
        + quote_untrusted(
            f"Current text: {req.text.model_dump_json()}\nTemplate: {req.family}\nRatio: {req.ratio}\n"
            f"Picture: {picture or '(not described)'}",
            source="the current post",
        )
    )

    def call(meter):  # type: ignore[no-untyped-def]
        return call_structured(
            AssetEditPlan,
            step="asset.edit",
            prompt=get_prompt("asset.edit"),
            system_values={"client": ws.name},
            user=user,
            meter=meter,
            max_output_tokens=800,
        ).value

    plan: AssetEditPlan = with_llm(db, ws, EDIT_ESTIMATE_USD_MICROS, call, what="plan the edit")
    if plan.kind == "replace_photo" and plan.photo_file_id not in {str(u.id) for u in photos}:
        plan.kind, plan.photo_file_id = "text_layout", None  # no attached photo to use
    if plan.template_family and plan.template_family not in families():
        plan.template_family = None
    if plan.kind == "edit_image":
        cost = _edit_cost_usd(db)
        note = f"Edits the picture with an image model: about US${cost:.2f} on the agency's account."
    else:
        cost, note = 0.0, "No generation cost: the picture is re-laid out with the template."
    return EditProposal(plan=plan, cost_usd=round(cost, 3), note=note)


def _new_version(
    db: Session,
    run: PipelineRun,
    ws: Workspace,
    old: PostRequest,
    wi: WorkItem,
    new: PostRequest,
    actor: str,
    what: str,
) -> EditResult:
    item_id, applied = engine.create_work_item(db, run.id, "work_item.image")
    new.work_item_id = str(item_id)
    new.change_note = what.strip()[:300]
    write_artifact(
        db,
        NewArtifact(kind="PostRequest", body=new.model_dump(mode="json")),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
        run_id=run.id,
    )
    camp = db.scalars(select(Campaign).where(Campaign.run_id == run.id)).first()
    if camp is not None:  # an edit made while a client round is open belongs to that round (ADR-0054)
        rnd = db.scalars(
            select(RevisionRound).where(RevisionRound.campaign_id == camp.id, RevisionRound.status == "open")
        ).first()
        if rnd is not None and old.concept_id in rnd.concept_ids:
            rnd.feedback = [*rnd.feedback, {"edit": str(item_id), "version": new.version, "what": what}]
    db.add(
        AuditEvent(
            actor=actor,
            action="asset.edit",
            target=str(wi.id),
            detail={"new": str(item_id), "kind": new.source, "version": new.version, "what": what},
        )
    )
    db.commit()
    enqueue(applied.all_step_run_ids())
    return EditResult(
        work_item_id=str(item_id),
        version=new.version,
        kind=new.source,
        run_id=str(run.id),
        campaign_id=str(camp.id) if camp else None,
    )


@router.post(
    "/items/{work_item_id}/edit/apply", response_model=EditResult, status_code=status.HTTP_202_ACCEPTED
)
def apply(work_item_id: str, plan: AssetEditPlan, db: DbSession, who: SignedIn) -> EditResult:
    wi, run, ws, req = _item(db, work_item_id)
    asset_art = _latest(db, wi.id, "Asset")
    if asset_art is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This picture has no image yet.")
    asset = Asset.model_validate(asset_art.body)
    text = TextLayers(
        headline=plan.headline or req.text.headline,
        subline=plan.subline if plan.subline is not None else req.text.subline,
        cta=plan.cta if plan.cta is not None else req.text.cta,
        badge=plan.badge if plan.badge is not None else req.text.badge,
        legal=req.text.legal,
    )
    family = plan.template_family if plan.template_family in families() else req.family
    if req.ratio not in families()[family].ratios:
        family = req.family
    common = {
        "version": req.version + 1,
        "supersedes": str(wi.id),
        "text": text,
        "family": family,
        "frame_index": req.frame_index,
        "frame_count": req.frame_count,
        "frame_role": req.frame_role,
        "concept_id": req.concept_id,
        "continuity_of": None,
    }
    if plan.kind == "replace_photo":
        if not plan.photo_file_id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Attach the photo to use.")
        new = req.model_copy(
            update={**common, "source": "photo", "file_id": plan.photo_file_id, "plate_sha256": None}
        )
    elif plan.kind == "edit_image":
        if not plan.instruction.strip():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Say what to change in the picture.")
        estimate = round(_edit_cost_usd(db) * 1_000_000)
        month_check = check_workspace_month(db, ws.id, month_key(datetime.now(UTC)), estimate)
        if not month_check.ok:
            raise HTTPException(status.HTTP_409_CONFLICT, month_check.refusal(ws.name))
        camp = db.scalars(select(Campaign).where(Campaign.run_id == run.id)).first()
        if camp is not None and not check_campaign(db, ws.id, camp.id, run.id, estimate).ok:
            raise HTTPException(status.HTTP_409_CONFLICT, "The campaign's budget is used up.")
        new = req.model_copy(
            update={
                **common,
                "source": "edit",
                "plate_sha256": asset.plate_sha256,
                "edit_instruction": plan.instruction.strip(),
            }
        )
    else:
        new = req.model_copy(update={**common, "source": "plate", "plate_sha256": asset.plate_sha256})
    new = PostRequest.model_validate(new.model_dump())
    return _new_version(db, run, ws, req, wi, new, actor_label(who), plan.summary)


class RetryIn(BaseModel):
    photo_file_id: str | None = Field(
        default=None, description="Use this photo of the client's instead of the one that failed."
    )


@router.post("/items/{work_item_id}/retry", response_model=EditResult, status_code=status.HTTP_202_ACCEPTED)
def retry(work_item_id: str, body: RetryIn, db: DbSession, who: SignedIn) -> EditResult:
    """Make a picture that failed again, as a new version of it (ADR-0054), optionally from another of
    the client's photos. A missing photo is reported before anything starts."""
    wi, run, ws, req = _item(db, work_item_id)
    if wi.state not in ("needs_attention", "blocked"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a picture that failed can be tried again.")
    update: dict[str, object] = {"version": req.version + 1, "supersedes": str(wi.id)}
    what = "tried again"
    if body.photo_file_id:
        update |= {"source": "photo", "file_id": body.photo_file_id, "plate_sha256": None}
        what = "tried again with another photo"
    source = str(update.get("source", req.source))
    file_id = str(update.get("file_id") or req.file_id or "")
    if source == "photo" and file_id:
        try:
            up = db.get(Upload, uuid.UUID(file_id))
        except ValueError:
            up = None
        if up is None or up.workspace_id != ws.id or up.kind != "image":
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Pick one of this client's photos.")
        try:
            get_store().get(blob_key(ws.tenant_id, up.blob_sha256.hex()))
        except BlobMissing:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"The photo {up.filename} is missing from file storage, so trying again would fail the same "
                "way. Upload it again under the client's files, or pick another photo. Nothing was spent.",
            ) from None
    if source in ("generate", "edit"):
        estimate = round(_edit_cost_usd(db) * 1_000_000)
        month_check = check_workspace_month(db, ws.id, month_key(datetime.now(UTC)), estimate)
        if not month_check.ok:
            raise HTTPException(status.HTTP_409_CONFLICT, month_check.refusal(ws.name))
        camp = db.scalars(select(Campaign).where(Campaign.run_id == run.id)).first()
        if camp is not None and not check_campaign(db, ws.id, camp.id, run.id, estimate).ok:
            raise HTTPException(status.HTTP_409_CONFLICT, "The campaign's budget is used up.")
    new = PostRequest.model_validate(req.model_copy(update=update).model_dump())
    return _new_version(db, run, ws, req, wi, new, actor_label(who), what)


@router.post(
    "/items/{work_item_id}/regenerate", response_model=EditResult, status_code=status.HTTP_202_ACCEPTED
)
def regenerate(work_item_id: str, db: DbSession, who: SignedIn) -> EditResult:
    """A fresh picture from the post's idea, as a new version (the text and template stay). Metered;
    the version it replaces stays one click away with Use the previous version."""
    wi, run, ws, req = _item(db, work_item_id)
    if req.source not in ("generate", "edit"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This picture is the client's own photo; use Edit with AI or another photo instead.",
        )
    if wi.state not in ("ready", "needs_attention", "blocked", "failed"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Wait until this picture has finished.")
    estimate = round(_edit_cost_usd(db) * 1_000_000)
    month_check = check_workspace_month(db, ws.id, month_key(datetime.now(UTC)), estimate)
    if not month_check.ok:
        raise HTTPException(status.HTTP_409_CONFLICT, month_check.refusal(ws.name))
    camp = db.scalars(select(Campaign).where(Campaign.run_id == run.id)).first()
    if camp is not None and not check_campaign(db, ws.id, camp.id, run.id, estimate).ok:
        raise HTTPException(status.HTTP_409_CONFLICT, "The campaign's budget is used up.")
    update: dict[str, object] = {
        "version": req.version + 1,
        "supersedes": str(wi.id),
        "source": "generate",
        "plate_sha256": None,
        "edit_instruction": "",
    }
    new = PostRequest.model_validate(req.model_copy(update=update).model_dump())
    return _new_version(db, run, ws, req, wi, new, actor_label(who), "made again")


@router.post("/items/{work_item_id}/restore", response_model=EditResult, status_code=status.HTTP_202_ACCEPTED)
def restore(work_item_id: str, db: DbSession, who: SignedIn) -> EditResult:
    """Bring back the version this one replaced: its picture and its text, re-laid out (free)."""
    wi, run, ws, req = _item(db, work_item_id)
    if not req.supersedes:
        raise HTTPException(status.HTTP_409_CONFLICT, "This is the first version.")
    old_wi, _run, _ws, old = _item(db, req.supersedes)
    old_asset = _latest(db, old_wi.id, "Asset")
    if old_asset is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "The previous version has no image.")
    new = old.model_copy(
        update={
            "version": req.version + 1,
            "supersedes": str(wi.id),
            "source": "plate",
            "plate_sha256": str(old_asset.body["plate_sha256"]),
            "continuity_of": None,
        }
    )
    return _new_version(
        db,
        run,
        ws,
        req,
        wi,
        PostRequest.model_validate(new.model_dump()),
        actor_label(who),
        "previous version",
    )
