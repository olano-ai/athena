"""Campaigns started from the client's brief (ADR-0054). Any signed-in staff member.

POST /api/clients/{id}/campaigns/from-brief reads the brief with one typed LLM call
(`brief.extract`), checks its quotes against the brief, and saves three artifacts' worth of state:
the brief as given (BriefSource), the draft (BriefDraft), and later the confirmed Brief.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.llm_help import with_llm
from athena.api.plan_view import plan_view
from athena.api.routes_clients import file_info, find_client, repair_avif_uploads, tenant_uuid
from athena.artifacts import NewArtifact, write_artifact
from athena.assignees import holder
from athena.db.tables import (
    Artifact,
    AuditEvent,
    BrandLibrary,
    Campaign,
    CampaignAsset,
    PipelineRun,
    Provenance,
    Upload,
    Workspace,
)
from athena.llm import AllModelsFailed, StructuredOutputError, call_structured
from athena.llm.gateway import Meter, request_meter
from athena.metering.ledger import check_workspace_month, month_key
from athena.prompts.registry import PromptError, get_prompt
from athena.schemas.api import (
    AddAssets,
    BriefReading,
    BriefRequest,
    BriefSourceFile,
    CampaignAssetInfo,
    CampaignDetail,
    CampaignInfo,
    CampaignReview,
    ConfirmBrief,
    MonthView,
    SuggestRequest,
)
from athena.schemas.brand import BrandKit, CompanyProfile, OfferingKit
from athena.schemas.brief import Brief, BriefDraft, BriefSuggestions
from athena.steps.brief_extract import UploadedText, brief_parts, extract_brief, unverified_count
from athena.steps.brief_extract import build_context as build_brief_context
from athena.suggestions import _WAITING as WAITING  # pyright: ignore[reportPrivateUsage]

router = APIRouter(prefix="/api", tags=["campaigns"])

# A typical brief is 5-20k tokens in and 2-4k out on a T2 model: a few US cents. The budget check
# uses a generous estimate so a nearly spent client month stops before the call, not after.
BRIEF_ESTIMATE_USD_MICROS = 150_000


def _campaign(db: Session, campaign_id: str) -> tuple[Campaign, Workspace]:
    try:
        cid = uuid.UUID(campaign_id)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such campaign.") from None
    row = db.execute(
        select(Campaign, Workspace)
        .join(Workspace, Workspace.id == Campaign.workspace_id)
        .where(Campaign.id == cid, Workspace.tenant_id == tenant_uuid())
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such campaign.")
    return row[0], row[1]


def _info(c: Campaign) -> CampaignInfo:
    return CampaignInfo(
        id=str(c.id),
        client_id=str(c.workspace_id),
        name=c.name,
        status=c.status,  # type: ignore[arg-type]
        created_by=c.created_by,
        created_at=c.created_at,
        updated_at=c.updated_at,
        deleted_at=c.deleted_at,
        deleted_by=c.deleted_by,
    )


def _detail(db: Session, c: Campaign, ws: Workspace) -> CampaignDetail:
    source = db.get(Artifact, c.source_artifact_id) if c.source_artifact_id else None
    draft = db.get(Artifact, c.draft_artifact_id) if c.draft_artifact_id else None
    brief = db.get(Artifact, c.brief_artifact_id) if c.brief_artifact_id else None
    reading = None
    if draft is not None:
        prov = db.get(Provenance, draft.artifact_id)
        body = BriefDraft.model_validate(draft.body)
        reading = BriefReading(
            prompt=f"{prov.prompt_name}@{prov.prompt_version}" if prov else "",
            model=f"{prov.model_provider}/{prov.model_id}" if prov else "",
            cost_usd=round((prov.cost_usd_micros if prov else 0) / 1_000_000, 4),
            duration_ms=(prov.duration_ms or 0) if prov else 0,
            unverified=unverified_count(body),
        )
    src = source.body if source else {"text": "", "files": []}
    run = db.get(PipelineRun, c.run_id) if c.run_id else None
    held = holder(db, ws, run) if run is not None and run.state in WAITING else None
    return CampaignDetail(
        **_info(c).model_dump(),
        client_name=ws.name,
        brief_text=src.get("text", ""),
        files=[BriefSourceFile(**f) for f in src.get("files", [])],
        draft=BriefDraft.model_validate(draft.body) if draft else None,
        reading=reading,
        brief=Brief.model_validate(brief.body) if brief else None,
        brief_version=brief.version if brief else None,
        assets=_assets(db, c, ws),
        plan=plan_view(db, c, ws),
        mode=c.mode,  # type: ignore[arg-type]
        months=_months(db, c),
        review_override=c.client_review,  # type: ignore[arg-type]
        waiting_on=held.label if held else None,
        waiting_stage=held.stage if held else None,
    )


def _months(db: Session, c: Campaign) -> list[MonthView]:
    from sqlalchemy import select

    from athena.db.tables import CampaignMonth, PipelineRun

    out: list[MonthView] = []
    for m in db.scalars(
        select(CampaignMonth).where(CampaignMonth.campaign_id == c.id).order_by(CampaignMonth.month.desc())
    ):
        run = db.get(PipelineRun, m.run_id)
        out.append(
            MonthView(
                month=m.month,
                run_id=str(m.run_id),
                state=run.state if run else "missing",
                started_by=m.started_by,
            )
        )
    return out


def _assets(db: Session, c: Campaign, ws: Workspace) -> list[CampaignAssetInfo]:
    rows = db.execute(
        select(CampaignAsset, Upload)
        .join(Upload, Upload.id == CampaignAsset.upload_id)
        .where(CampaignAsset.campaign_id == c.id)
        .order_by(CampaignAsset.created_at)
    ).all()
    repair_avif_uploads(db, ws, [u for _a, u in rows])  # misfiled AVIF photos show as pictures
    return [
        CampaignAssetInfo(file=file_info(u, ws.tenant_id), role=a.role, note=a.note)  # type: ignore[arg-type]
        for a, u in rows
    ]


def _link_assets(
    db: Session, c: Campaign, ws: Workspace, file_ids: list[str], role: str, note: str | None, actor: str
) -> None:
    for fid in dict.fromkeys(file_ids):
        try:
            up = db.get(Upload, uuid.UUID(fid))
        except ValueError:
            up = None
        if up is None or up.workspace_id != ws.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "One of the files was not found for this client.")
        if up.kind in ("image", "video") and up.purpose == "media" and not up.rights_attested:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"Confirm the client owns {up.filename} first."
            )
        if db.get(CampaignAsset, (c.id, up.id)) is None:
            db.add(CampaignAsset(campaign_id=c.id, upload_id=up.id, role=role, note=note, added_by=actor))


@router.get("/clients/{client_id}/campaigns", response_model=list[CampaignInfo])
def list_campaigns(client_id: str, db: DbSession, _: SignedIn, deleted: bool = False) -> list[CampaignInfo]:
    """The client's campaigns, newest first. ``deleted=true`` lists the deleted ones instead."""
    ws = find_client(db, client_id)
    gone = Campaign.deleted_at.is_not(None) if deleted else Campaign.deleted_at.is_(None)
    rows = db.scalars(
        select(Campaign).where(Campaign.workspace_id == ws.id, gone).order_by(Campaign.created_at.desc())
    )
    return [_info(c) for c in rows]


@router.post(
    "/clients/{client_id}/campaigns/from-brief",
    response_model=CampaignDetail,
    status_code=status.HTTP_201_CREATED,
)
def campaign_from_brief(client_id: str, body: BriefRequest, db: DbSession, who: SignedIn) -> CampaignDetail:
    ws = find_client(db, client_id)
    ids: list[uuid.UUID] = []
    for fid in dict.fromkeys(body.file_ids):
        try:
            ids.append(uuid.UUID(fid))
        except ValueError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "One of the files was not found.") from None
    uploads = (
        list(db.scalars(select(Upload).where(Upload.id.in_(ids), Upload.workspace_id == ws.id)))
        if ids
        else []
    )
    if len(uploads) != len(ids):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "One of the files was not found for this client.")
    uploads.sort(key=lambda u: ids.index(u.id))
    unreadable = [u.filename for u in uploads if not u.segments]
    if unreadable:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Athena found no text in {', '.join(unreadable)}. Photos and scanned pages cannot be read "
            "yet; paste the text of the brief instead.",
        )
    for aid in body.asset_ids:
        try:
            asset = db.get(Upload, uuid.UUID(aid))
        except ValueError:
            asset = None
        if asset is None or asset.workspace_id != ws.id:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, "One of the photos or videos was not found for this client."
            )
    parts = brief_parts(
        body.text,
        [UploadedText(u.filename, [(s["ref"], s["text"]) for s in u.segments or []]) for u in uploads],
    )
    if not parts:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Paste the brief or choose a file to read."
        )

    now = datetime.now(UTC)
    budget = check_workspace_month(db, ws.id, month_key(now), BRIEF_ESTIMATE_USD_MICROS)
    if not budget.ok:
        raise HTTPException(status.HTTP_409_CONFLICT, budget.refusal(ws.name))
    files = [
        {"id": str(u.id), "filename": u.filename, "refs": [s["ref"] for s in u.segments or []]}
        for u in uploads
    ]
    tenant, client_name, workspace_id = ws.tenant_id, ws.name, ws.id
    db.commit()  # hold no transaction open during the model call

    try:
        result = extract_brief(
            parts,
            client=client_name,
            today=now.date(),
            meter=request_meter(
                tenant_id=tenant, workspace_id=workspace_id, key_prefix=f"brief:{uuid.uuid4()}"
            ),
        )
    except (AllModelsFailed, LookupError) as exc:
        raise HTTPException(
            status.HTTP_424_FAILED_DEPENDENCY,
            "No AI model could read the brief. Check Settings: a provider key, or the model chosen for "
            f"writing tasks. ({exc})",
        ) from exc
    except StructuredOutputError as exc:
        raise HTTPException(
            status.HTTP_424_FAILED_DEPENDENCY,
            "The AI model's answer did not fit the brief form, even after one retry. Try again.",
        ) from exc
    except PromptError as exc:  # a deploy problem, not the user's
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, str(exc)) from exc

    draft = result.value
    name = (
        (body.name or "").strip()
        or (draft.campaign_name.value if draft.campaign_name else "")
        or "New campaign"
    )
    actor = actor_label(who)
    source_id = write_artifact(
        db,
        NewArtifact(kind="BriefSource", body={"text": body.text, "files": files}),
        tenant_id=tenant,
        producer=f"staff:{actor}",
        workspace_id=workspace_id,
    )
    prompt_name, _, prompt_version = result.prompt_ref.partition("@")
    draft_id = write_artifact(
        db,
        NewArtifact(
            kind="BriefDraft",
            body=draft.model_dump(mode="json"),
            inputs={source_id: "brief"},
            prompt_name=prompt_name,
            prompt_version=prompt_version,
            model_provider=result.model.provider,
            model_id=result.model.model_id,
            cost_usd_micros=result.cost_usd_micros,
            duration_ms=result.duration_ms,
        ),
        tenant_id=tenant,
        producer="step:brief.extract",
        workspace_id=workspace_id,
        step="brief.extract",
    )
    c = Campaign(
        workspace_id=workspace_id,
        name=name[:200],
        status="brief_draft",
        source_artifact_id=source_id,
        draft_artifact_id=draft_id,
        created_by=actor,
    )
    db.add(c)
    db.flush()
    ws_now = db.get_one(Workspace, workspace_id)
    _link_assets(db, c, ws_now, body.asset_ids, "product", None, actor)
    db.add(
        AuditEvent(
            actor=actor,
            action="campaign.from_brief",
            target=str(c.id),
            detail={
                "client": str(workspace_id),
                "files": len(files),
                "cost_usd_micros": result.cost_usd_micros,
            },
        )
    )
    db.flush()
    db.refresh(c)
    return _detail(db, c, db.get_one(Workspace, workspace_id))


@router.get("/campaigns/{campaign_id}", response_model=CampaignDetail)
def get_campaign(campaign_id: str, db: DbSession, _: SignedIn) -> CampaignDetail:
    c, ws = _campaign(db, campaign_id)
    return _detail(db, c, ws)


@router.put("/campaigns/{campaign_id}/client-review", response_model=CampaignDetail)
def set_client_review(campaign_id: str, body: CampaignReview, db: DbSession, who: SignedIn) -> CampaignDetail:
    """What the client reviews for this campaign (ADR-0042), overriding the client's setting.

    Decisions already made stay; a gate waiting on the client clears as soon as the client stage is
    no longer needed, and one that now needs the client waits for the client's decision."""
    c, ws = _campaign(db, campaign_id)
    was = c.client_review
    c.client_review = body.client_review
    c.updated_at = datetime.now(UTC)
    db.add(
        AuditEvent(
            actor=actor_label(who),
            action="campaign.client_review",
            target=str(c.id),
            detail={"from": was, "to": body.client_review, "client_default": ws.client_review},
        )
    )
    db.commit()
    return _detail(db, c, ws)


@router.put("/campaigns/{campaign_id}/brief", response_model=CampaignDetail)
def confirm_brief(campaign_id: str, body: ConfirmBrief, db: DbSession, who: SignedIn) -> CampaignDetail:
    """Save the brief as staff confirmed it. Saving again makes a new version (ADR-0005)."""
    c, ws = _campaign(db, campaign_id)
    previous = db.get(Artifact, c.brief_artifact_id) if c.brief_artifact_id else None
    inputs = {i: "draft" for i in [c.draft_artifact_id] if i is not None}
    actor = actor_label(who)
    brief_id = write_artifact(
        db,
        NewArtifact(
            kind="Brief",
            body=body.brief.model_dump(mode="json"),
            lineage_id=previous.lineage_id if previous else None,
            inputs=inputs,
        ),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
    )
    c.brief_artifact_id = brief_id
    c.name = body.name.strip()
    c.status = "briefed"
    c.updated_at = datetime.now(UTC)
    db.add(
        AuditEvent(actor=actor, action="campaign.confirm_brief", target=str(c.id), detail={"name": c.name})
    )
    db.flush()
    return _detail(db, c, ws)


@router.post("/campaigns/{campaign_id}/assets", response_model=CampaignDetail)
def add_assets(campaign_id: str, body: AddAssets, db: DbSession, who: SignedIn) -> CampaignDetail:
    """Attach the client's files to this campaign: product photos, references, videos (ADR-0054)."""
    c, ws = _campaign(db, campaign_id)
    actor = actor_label(who)
    _link_assets(db, c, ws, body.file_ids, body.role, body.note, actor)
    db.add(
        AuditEvent(
            actor=actor, action="campaign.assets_add", target=str(c.id), detail={"files": body.file_ids}
        )
    )
    db.flush()
    return _detail(db, c, ws)


@router.delete("/campaigns/{campaign_id}/assets/{file_id}", response_model=CampaignDetail)
def remove_asset(campaign_id: str, file_id: str, db: DbSession, who: SignedIn) -> CampaignDetail:
    c, ws = _campaign(db, campaign_id)
    try:
        row = db.get(CampaignAsset, (c.id, uuid.UUID(file_id)))
    except ValueError:
        row = None
    if row is not None:
        db.delete(row)
        db.add(
            AuditEvent(
                actor=actor_label(who),
                action="campaign.assets_remove",
                target=str(c.id),
                detail={"file": file_id},
            )
        )
        db.flush()
    return _detail(db, c, ws)


SUGGEST_ESTIMATE_USD_MICROS = 100_000


def _library_context(db: Session, ws: Workspace) -> str:
    row = db.get(BrandLibrary, ws.id)
    if row is None:
        return "The agency has not built this client's brand library yet."
    profile = CompanyProfile.model_validate(db.get_one(Artifact, row.company_profile_id).body)
    kit = BrandKit.model_validate(db.get_one(Artifact, row.brand_kit_id).body)
    offerings = [
        OfferingKit.model_validate(db.get_one(Artifact, uuid.UUID(i)).body) for i in row.offering_ids
    ]
    lines = [
        f"Company: {profile.name}. {profile.description}",
        "What makes them different: " + "; ".join(u.text for u in profile.usps if u.verified),
        "Audiences: " + "; ".join(f"{a.name}: {a.description}" for a in profile.audiences),
        "Tone of voice: " + ", ".join(kit.tone_descriptors),
        "Do: " + "; ".join(kit.dos),
        "Don't: " + "; ".join(kit.donts),
        "Products and services:",
        *(f"- {o.name}" + (f" ({o.price})" if o.price else "") + f": {o.description}" for o in offerings),
        "Facts: " + "; ".join(f"{f.label}: {f.value}" for f in profile.facts if f.verified),
    ]
    return "\n".join(lines)


@router.post("/campaigns/{campaign_id}/suggest", response_model=BriefSuggestions)
def suggest(campaign_id: str, body: SuggestRequest, db: DbSession, _: SignedIn) -> BriefSuggestions:
    """Suggest answers to open questions and values for empty fields. Nothing is saved."""
    c, ws = _campaign(db, campaign_id)
    source = db.get(Artifact, c.source_artifact_id) if c.source_artifact_id else None
    src = source.body if source else {"text": "", "files": []}
    file_ids = [uuid.UUID(f["id"]) for f in src.get("files", [])]
    uploads = list(db.scalars(select(Upload).where(Upload.id.in_(file_ids)))) if file_ids else []
    parts = brief_parts(
        src.get("text", ""),
        [UploadedText(u.filename, [(s["ref"], s["text"]) for s in u.segments or []]) for u in uploads],
    )
    library = _library_context(db, ws)
    brief_json = body.brief.model_dump_json(exclude={"answers"}, exclude_none=True)
    answered = {a.question for a in body.brief.answers}
    open_questions = [q.question for q in body.brief.open_questions if q.question not in answered]
    user = (
        "The brief so far (JSON):\n" + brief_json
        + "\n\nOpen questions still to answer:\n" + "\n".join(f"- {q}" for q in open_questions or ["(none)"])
        + "\n\nWhat the agency knows about the client (its brand library):\n" + library
        + "\n\n" + build_brief_context(parts)
    )  # fmt: skip
    client_name = ws.name

    def call(meter: Meter) -> BriefSuggestions:
        return call_structured(
            BriefSuggestions,
            step="brief.suggest",
            prompt=get_prompt("brief.suggest"),
            system_values={"client": client_name},
            user=user,
            meter=meter,
            max_output_tokens=4000,
        ).value

    out = with_llm(db, ws, SUGGEST_ESTIMATE_USD_MICROS, call, what="suggest answers")
    # Only questions that are really open, copied as asked.
    out.answers = [a for a in out.answers if a.question in open_questions]
    return out


@router.delete("/campaigns/{campaign_id}", response_model=CampaignInfo)
def delete_campaign(campaign_id: str, db: DbSession, who: SignedIn) -> CampaignInfo:
    """Hide a campaign. Its briefs stay as they were (ADR-0005), so it can be restored."""
    c, _ws = _campaign(db, campaign_id)
    if c.deleted_at is None:
        c.deleted_at, c.deleted_by = datetime.now(UTC), actor_label(who)
        db.add(
            AuditEvent(
                actor=actor_label(who), action="campaign.delete", target=str(c.id), detail={"name": c.name}
            )
        )
        db.flush()
    return _info(c)


@router.post("/campaigns/{campaign_id}/resume", response_model=CampaignDetail)
def resume_campaign(campaign_id: str, db: DbSession, who: SignedIn) -> CampaignDetail:
    """ADR-0016: an archived campaign goes back to where it was waiting; nothing was lost."""
    from athena.orchestration import engine
    from athena.reminders import resume_event

    c, ws = _campaign(db, campaign_id)
    run = db.get(PipelineRun, c.run_id) if c.run_id else None
    if run is None or run.state != "archived":
        raise HTTPException(status.HTTP_409_CONFLICT, "This campaign is not archived.")
    event = resume_event(db, run.id)
    if event is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Athena cannot tell where this campaign was waiting.")
    engine.apply_run_event(db, run.id, event, data={"by": actor_label(who)})
    db.add(
        AuditEvent(
            actor=actor_label(who), action="campaign.resume", target=str(c.id), detail={"event": event}
        )
    )
    db.commit()
    return _detail(db, c, ws)


@router.post("/campaigns/{campaign_id}/restore", response_model=CampaignInfo)
def restore_campaign(campaign_id: str, db: DbSession, who: SignedIn) -> CampaignInfo:
    c, _ws = _campaign(db, campaign_id)
    if c.deleted_at is not None:
        c.deleted_at, c.deleted_by = None, None
        db.add(
            AuditEvent(
                actor=actor_label(who), action="campaign.restore", target=str(c.id), detail={"name": c.name}
            )
        )
        db.flush()
    return _info(c)
