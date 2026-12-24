"""Posts from the client's own photos (ADR-0037) or from a generated image (ADR-0012, ADR-0047),
composited with the base layouts (ADR-0040).

POST /api/clients/{id}/posts starts a ``post_set`` run with one ``work_item.image`` per ratio. A
photo post has no generation spend, so no budget check is needed. A generated post passes the
client-month budget check with the ceiling estimate before anything is queued (ADR-0044), names its
funding source (ADR-0028), and needs an image model whose provider has a key.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from athena import impact
from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.routes_clients import find_client, tenant_uuid
from athena.api.routes_models import available_providers
from athena.api.views import CurrentView, scrub_post_set
from athena.artifacts import NewArtifact, write_artifact
from athena.db.tables import (
    Artifact,
    AuditEvent,
    PipelineRun,
    Provenance,
    StepRun,
    Upload,
    UsageEvent,
    WorkItem,
    Workspace,
)
from athena.generation import generation_config
from athena.llm import routing as r
from athena.metering.ledger import check_workspace_month, month_key
from athena.orchestration import engine
from athena.renderers.compose import families
from athena.renderers.image_prompts import Unrenderable
from athena.schemas.api import (
    FrameIn,
    GenerationDetail,
    GenerationInfo,
    GenerationOption,
    LayoutFamily,
    PostItem,
    PostSet,
    PostSetRequest,
    SetView,
)
from athena.schemas.production import (
    Asset,
    AssetSet,
    BrandConstraints,
    BrandTokens,
    GenerationRecord,
    PostRequest,
    PromptSpec,
    Purpose,
    QAReport,
    TextLayers,
    current_requests,
)
from athena.steps.production import render_for
from athena.storage import get_store
from athena.storage.blobs import blob_key, readable_error

router = APIRouter(prefix="/api", tags=["posts"])


def _enqueue(ids: Iterable[uuid.UUID]) -> None:
    from athena.orchestration.queue import enqueue_step

    enqueue_step(ids)


enqueue: Callable[[Iterable[uuid.UUID]], None] = _enqueue  # tests replace this


@router.get("/layouts", response_model=list[LayoutFamily])
def list_layouts(db: DbSession, _: SignedIn, client_id: str | None = None) -> list[LayoutFamily]:
    """The base library, or, for a client, the families in its layout kit (ADR-0040)."""
    from athena.layout_kits import allowed, current_kit

    fams = families()
    if client_id:
        fams = allowed(current_kit(db, find_client(db, client_id).id)[0])
    return [
        LayoutFamily(
            name=f.name, version=f.version, label=f.label, description=f.description, ratios=list(f.ratios)
        )
        for f in fams.values()
    ]


# --- what generation would cost here (ADR-0007 ceilings, ADR-0047 routing) --------------------


def _sample_spec(purpose: Purpose) -> PromptSpec:
    return PromptSpec(
        media_source="generated",
        purpose=purpose,
        aspect_ratio="4:5",
        text_layers=TextLayers(headline="Sample"),
        template_family="bottom-scrim",
        template_version="1.0",
        brand=BrandTokens(),
        subject="a sample subject",
        safe_zones=["the lower third of the frame"],
        brand_constraints=BrandConstraints(),
    )


def _estimate(model: r.ModelRef, purpose: Purpose) -> float | None:
    try:
        req = render_for(_sample_spec(purpose), model)
    except Unrenderable:
        return None
    micros = req.estimate_usd_micros(model)
    return micros / 1e6 if micros <= generation_config().ceilings.usd_micros(purpose) else None


def generation_info(db: Session) -> GenerationInfo:
    cfg = generation_config()
    refs = r.effective_refs(db).get("IMAGE")
    catalogue = r.models_file().by_ref()
    available = available_providers(db)
    options: list[GenerationOption] = []
    for ref in [refs.primary, *refs.fallbacks] if refs else []:
        m = catalogue.get(ref)
        if m is None:
            continue
        options.append(
            GenerationOption(
                ref=m.ref,
                label=m.label or m.model_id,
                available=m.provider in available,
                draft_usd=_estimate(m, "draft"),
                final_usd=_estimate(m, "final"),
            )
        )
    usable = [o for o in options if o.available]
    draft = next((o.draft_usd for o in usable if o.draft_usd is not None), None)
    final = next((o.final_usd for o in usable if o.final_usd is not None), None)
    if not options:
        note = "No image model is chosen. An admin picks one under Settings, Models."
    elif not usable:
        names = ", ".join(o.label for o in options)
        note = (
            f"The chosen image models ({names}) need a provider key. "
            "Add one under Settings, Providers and keys."
        )
    elif draft is None and final is None:
        note = "Every chosen model is above the cost ceilings in config/image_generation.yaml."
    else:
        note = "On the agency's account."
    return GenerationInfo(
        available=bool(usable) and (draft is not None or final is not None),
        note=note,
        draft_usd=draft,
        final_usd=final,
        draft_ceiling_usd=cfg.ceilings.draft_usd,
        final_ceiling_usd=cfg.ceilings.final_usd,
        models=options,
    )


@router.get("/generation", response_model=GenerationInfo)
def get_generation(db: DbSession, _: SignedIn) -> GenerationInfo:
    return generation_info(db)


# --- views -------------------------------------------------------------------------------------


def _item_artifact(db: Session, item_id: uuid.UUID, kind: str) -> Artifact | None:
    return db.scalars(
        select(Artifact)
        .join(Provenance, Provenance.artifact_id == Artifact.artifact_id)
        .join(StepRun, StepRun.id == Provenance.step_run_id)
        .where(StepRun.work_item_id == item_id, Artifact.kind == kind)
        .order_by(Artifact.created_at.desc())
        .limit(1)
    ).first()


def _run_cost_usd(db: Session, run_id: uuid.UUID) -> float:
    total = db.scalar(
        select(func.coalesce(func.sum(UsageEvent.cost_usd_micros), 0)).where(UsageEvent.run_id == run_id)
    )
    return round(int(total or 0) / 1e6, 4)


def _view(db: Session, run: PipelineRun, ws: Workspace) -> PostSet:
    requests = [
        PostRequest.model_validate(a.body)
        for a in db.scalars(select(Artifact).where(Artifact.run_id == run.id, Artifact.kind == "PostRequest"))
    ]
    by_item = {req.work_item_id: req for req in requests}
    current = {r.work_item_id for r in current_requests(requests)}
    stale = impact.analyse(db, ws, run.id).by_item()
    items: list[PostItem] = []
    from athena.api.routes_video import clips_for

    clips = clips_for(db, run.id, ws.tenant_id)
    for wi in db.scalars(
        select(WorkItem)
        .where(WorkItem.run_id == run.id, WorkItem.kind == "work_item.image")
        .order_by(WorkItem.created_at)
    ):
        if str(wi.id) not in current:
            continue  # an earlier version of a picture that was edited
        req = by_item.get(str(wi.id))
        item = PostItem(
            id=str(wi.id),
            ratio=req.ratio if req else "",
            state=wi.state,
            frame_index=req.frame_index if req else 0,
            frame_role=req.frame_role if req else None,
            headline=req.text.headline if req else "",
            version=req.version if req else 1,
            funding_source=req.funding_source if req else "agency",
            previous_id=req.supersedes if req else None,
            out_of_date=stale.get(str(wi.id), []),
            videos=clips.get(str(wi.id), []),
            can_regenerate=bool(req and req.source in ("generate", "edit"))
            and wi.state in ("ready", "needs_attention", "blocked", "failed"),
        )
        if item.can_regenerate:
            from athena.api.routes_assets import _edit_cost_usd  # pyright: ignore[reportPrivateUsage]

            item.regenerate_usd = round(_edit_cost_usd(db), 2)
        from athena.api.plan_view import item_step_views, previous_picture

        item.steps = item_step_views(db, wi.id)
        if req is not None:
            item.previous_url, item.change = previous_picture(db, ws, req)
        asset_art = _item_artifact(db, wi.id, "Asset")
        if asset_art is not None:
            asset = Asset.model_validate(asset_art.body)
            item.url = get_store().signed_url(blob_key(ws.tenant_id, asset.blob_sha256), seconds=900)
            item.width, item.height, item.family = asset.width, asset.height, asset.template_family
            item.plate_source, item.attempt = asset.plate_source, asset.attempt
        qa = _item_artifact(db, wi.id, "QAReport")
        if qa is not None:
            item.qa = QAReport.model_validate(qa.body)
        gen = _item_artifact(db, wi.id, "GenerationRecord")
        if gen is not None:
            g = GenerationRecord.model_validate(gen.body)
            spec_art = _item_artifact(db, wi.id, "PromptSpec")
            spec_model = PromptSpec.model_validate(spec_art.body) if spec_art is not None else None
            notes = spec_model.fix_notes if spec_model is not None else []
            if spec_model is not None and spec_model.preset is not None:
                item.preset_label = spec_model.preset.label or spec_model.preset.preset_id
                item.ai_persona = spec_model.preset.ai_persona
            item.generation = GenerationDetail(
                provider=g.provider,
                model=g.model_id,
                renderer=g.renderer,
                quality=g.quality,
                cost_usd=round(g.cost_usd_micros / 1e6, 4),
                duration_ms=g.duration_ms,
                attempt=g.attempt,
                prompt=g.prompt,
                skipped=g.skipped,
                fix_notes=notes,
            )
        if wi.state in ("needs_attention", "blocked"):
            failed = db.scalars(
                select(StepRun)
                .where(StepRun.work_item_id == wi.id, StepRun.status == "failed")
                .order_by(StepRun.finished_at.desc())
            ).first()
            if failed is not None:
                item.error = readable_error((failed.error or {}).get("message"))
        from athena.api.routes_presets import batches_for

        item.batches = batches_for(db, wi.id)
        items.append(item)
    order = {r: i for i, r in enumerate(dict.fromkeys(req.ratio for req in requests))}
    items.sort(key=lambda i: (order.get(i.ratio, 99), i.frame_index))
    first = min(requests, key=lambda r: (r.frame_index, r.version)) if requests else None
    assembled = {
        a.body.get("aspect_ratio"): AssetSet.model_validate(a.body)
        for a in db.scalars(
            select(Artifact)
            .where(Artifact.run_id == run.id, Artifact.kind == "AssetSet")
            .order_by(Artifact.created_at)
        )
    }
    sets = [
        SetView(
            ratio=ratio,
            item_ids=[i.id for i in items if i.ratio == ratio],
            continuity=assembled[ratio].continuity if ratio in assembled else [],
        )
        for ratio in order
    ]
    from athena.api.routes_reels import reels_for

    return PostSet(
        id=str(run.id),
        client_id=str(ws.id),
        state=run.state,
        source="generate" if first and first.source in ("generate", "edit") else "photo",
        headline=first.text.headline if first else "",
        idea=first.idea if first else "",
        family=first.family if first else "",
        file_id=first.file_id if first else None,
        purpose=first.purpose if first else "final",
        cost_usd=_run_cost_usd(db, run.id),
        format="carousel" if first is not None and first.frame_count > 1 else "single_image",
        frame_count=first.frame_count if first else 1,
        created_at=run.created_at,
        items=items,
        sets=sets,
        reels=reels_for(db, run, ws),
    )


def _run(db: Session, run_id: str) -> tuple[PipelineRun, Workspace]:
    try:
        rid = uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such post.") from None
    row = db.execute(
        select(PipelineRun, Workspace)
        .join(Workspace, Workspace.id == PipelineRun.workspace_id)
        .where(PipelineRun.id == rid, PipelineRun.kind == "post_set", Workspace.tenant_id == tenant_uuid())
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such post.")
    return row[0], row[1]


# --- creating ----------------------------------------------------------------------------------


def _photo(db: Session, ws: Workspace, file_id: str | None, *, what: str) -> Upload:
    try:
        upload = db.get(Upload, uuid.UUID(file_id or ""))
    except ValueError:
        upload = None
    if upload is None or upload.workspace_id != ws.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{what} was not found for this client.")
    if upload.kind != "image":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose a photo. Video posts arrive in Phase 5."
        )
    if upload.purpose == "media" and not upload.rights_attested:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Confirm the client owns this photo first."
        )
    return upload


def _frames(body: PostSetRequest) -> list[FrameIn]:
    """The frames of the request: the frames given (a carousel), or one frame from the top-level fields."""
    if body.frames:
        return body.frames
    return [
        FrameIn(
            source=body.source,
            file_id=body.file_id,
            idea=body.idea,
            product_file_ids=body.product_file_ids,
            text=body.text,
        )
    ]


CAROUSEL_RATIOS = ("1:1", "4:5")  # what Instagram and Facebook carousels show (ADR-0038)


def _check_frames(
    db: Session, ws: Workspace, body: PostSetRequest, frames: list[FrameIn], user_id: uuid.UUID
) -> None:
    if body.frames:
        if not 2 <= len(body.frames) <= 10:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A carousel has 2 to 10 frames.")
        wrong = [r for r in body.ratios if r not in CAROUSEL_RATIOS]
        if wrong:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"Carousels are square (1:1) or portrait (4:5), not {', '.join(wrong)}.",
            )
    generated = 0
    for i, f in enumerate(frames, start=1):
        where = f" (frame {i})" if body.frames else ""
        if f.source == "photo":
            _photo(db, ws, f.file_id, what=f"That photo{where}")
            continue
        generated += 1
        if len(f.idea.strip()) < 10:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"Say what the image should show, in a sentence or two{where}.",
            )
        for fid in f.product_file_ids:
            _photo(db, ws, fid, what=f"A product photo{where}")
    if not generated:
        return
    if body.preset_id and body.funding_source != "agency":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Templates run on the agency's Higgsfield balance, not a personal plan.",
        )
    if body.preset_id:  # ADR-0048: a template route is checked before anything is queued
        from athena.api.routes_presets import route_check

        route_check(db, preset_id=body.preset_id, use=body.preset_use)
        return
    if body.funding_source == "client":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Client-connected provider accounts are not built yet. Choose the agency's account "
            "or your own Higgsfield plan.",
        )
    if body.funding_source == "person_higgsfield":  # ADR-0047, ADR-0074: their plan, their confirmation
        from athena import funding

        if not body.confirm_plan_spend:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Confirm that these pictures spend your own Higgsfield credits.",
            )
        try:
            funding.require_plan(db, user_id)
        except funding.FundingUnavailable as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        return  # credits are not US dollars: the USD budgets do not apply to this spend
    info = generation_info(db)
    if not info.available:
        raise HTTPException(status.HTTP_424_FAILED_DEPENDENCY, info.note)
    per_image = info.draft_usd if body.purpose == "draft" else info.final_usd
    if per_image is None:
        raise HTTPException(
            status.HTTP_424_FAILED_DEPENDENCY,
            f"No available image model fits the {body.purpose} ceiling. Check Settings, Models.",
        )
    # ADR-0044: the budget check with the ceiling (the most this request can spend), before anything runs.
    estimate = generation_config().ceilings.usd_micros(body.purpose) * len(set(body.ratios)) * generated
    month_check = check_workspace_month(db, ws.id, month_key(datetime.now(UTC)), estimate)
    if not month_check.ok:
        raise HTTPException(status.HTTP_409_CONFLICT, month_check.refusal(ws.name))


@router.post("/clients/{client_id}/posts", response_model=PostSet, status_code=status.HTTP_202_ACCEPTED)
def create_posts(
    client_id: str, body: PostSetRequest, db: DbSession, who: SignedIn, view: CurrentView
) -> PostSet:
    ws = find_client(db, client_id)
    frames = _frames(body)
    _check_frames(db, ws, body, frames, who[0].id)
    family = families().get(body.family)
    if family is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"There is no template called {body.family}."
        )
    missing = [x for x in body.ratios if x not in family.ratios]
    if missing:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"{family.label} has no {', '.join(missing)} layout."
        )
    run_id, applied = engine.start_run(db, "post_set", workspace_id=ws.id)
    step_ids = list(applied.all_step_run_ids())
    actor = actor_label(who)
    for ratio in dict.fromkeys(body.ratios):
        lead: uuid.UUID | None = None
        for index, f in enumerate(frames):
            # Generated frames after the first wait for frame 1's picture as their continuity reference.
            waits = lead is not None and f.source == "generate"
            item_id, item_applied = engine.create_work_item(
                db, run_id, "work_item.image", event="wait" if waits else "start"
            )
            lead = lead or item_id
            req = PostRequest(
                work_item_id=str(item_id),
                source=f.source,
                file_id=f.file_id if f.source == "photo" else None,
                ratio=ratio,
                family=body.family,
                text=f.text,
                language=body.language,
                offering=body.offering,
                idea=f.idea.strip(),
                purpose=body.purpose,
                product_file_ids=f.product_file_ids,
                funding_source=body.funding_source,
                funding_user_id=str(who[0].id) if body.funding_source == "person_higgsfield" else None,
                preset_id=body.preset_id if f.source == "generate" else None,
                preset_use=body.preset_use if f.source == "generate" else "",
                frame_index=index,
                frame_count=len(frames),
                frame_role=f.role,
                continuity_of=str(lead) if waits else None,
            )
            write_artifact(
                db,
                NewArtifact(kind="PostRequest", body=req.model_dump(mode="json")),
                tenant_id=ws.tenant_id,
                producer=f"staff:{actor}",
                workspace_id=ws.id,
                run_id=run_id,
            )
            step_ids += item_applied.all_step_run_ids()
    db.add(
        AuditEvent(
            actor=actor,
            action="posts.create",
            target=str(run_id),
            detail={
                "client": str(ws.id),
                "ratios": body.ratios,
                "family": body.family,
                "frames": len(frames),
                "sources": [f.source for f in frames],
                "purpose": body.purpose,
                "funding_source": body.funding_source,
            },
        )
    )
    db.commit()
    enqueue(step_ids)
    run = db.get_one(PipelineRun, run_id)
    return scrub_post_set(_view(db, run, ws), view)


@router.get("/clients/{client_id}/posts", response_model=list[PostSet])
def list_posts(client_id: str, db: DbSession, _: SignedIn, view: CurrentView) -> list[PostSet]:
    ws = find_client(db, client_id)
    runs = db.scalars(
        select(PipelineRun)
        .where(PipelineRun.workspace_id == ws.id, PipelineRun.kind == "post_set")
        .order_by(PipelineRun.created_at.desc())
        .limit(30)
    )
    return [scrub_post_set(_view(db, run, ws), view) for run in runs]


@router.get("/posts/{run_id}", response_model=PostSet)
def get_posts(run_id: str, db: DbSession, _: SignedIn, view: CurrentView) -> PostSet:
    run, ws = _run(db, run_id)
    return scrub_post_set(_view(db, run, ws), view)


@router.post("/posts/{run_id}/approve", response_model=PostSet)
def approve_posts(run_id: str, db: DbSession, who: SignedIn, view: CurrentView) -> PostSet:
    """The internal review stage (ADR-0042). Client review and publishing come in Phase 3."""
    run, ws = _run(db, run_id)
    if run.state != "review":
        raise HTTPException(status.HTTP_409_CONFLICT, "These posts are not ready for review yet.")
    engine.apply_run_event(db, run.id, "approve")
    db.add(AuditEvent(actor=actor_label(who), action="posts.approve", target=str(run.id), detail={}))
    db.flush()
    return scrub_post_set(_view(db, run, ws), view)
