"""The client's brand library (ADR-0009, ADR-0030). Any signed-in staff member.

POST .../brand-library/build starts a ``brand_library`` run on the run engine; the worker crawls,
measures and interprets, and the run waits in ``awaiting_review``. PUT .../brand-library confirms
the library as staff edited it: new artifact versions, and the pointers in ``brand_library`` move.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from athena import impact
from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.routes_clients import find_client
from athena.artifacts import NewArtifact, write_artifact
from athena.db.tables import Artifact, AuditEvent, BrandLibrary, PipelineRun, StepRun, UsageEvent, Workspace
from athena.metering.ledger import check_workspace_month, month_key
from athena.orchestration import engine
from athena.schemas.api import (
    BrandLibraryView,
    Candidates,
    ConfirmLibrary,
    Library,
    LibraryBuild,
    SignedUrl,
    StepView,
)
from athena.schemas.brand import (
    BrandKit,
    BrandMeasurements,
    CompanyProfile,
    CrawlSnapshot,
    OfferingKit,
    SocialProfile,
)
from athena.steps.brand_library import library_diff
from athena.storage import get_store
from athena.storage.blobs import blob_key

router = APIRouter(prefix="/api", tags=["brand library"])

# Firecrawl map plus up to 12 pages, and one T2 call over the measurements: well under this.
BUILD_ESTIMATE_USD_MICROS = 400_000
FINAL = {"confirmed", "failed", "cancelled"}


def _enqueue(ids: Iterable[uuid.UUID]) -> None:
    from athena.orchestration.queue import enqueue_step

    enqueue_step(ids)


enqueue: Callable[[Iterable[uuid.UUID]], None] = _enqueue  # tests replace this


def _latest_run(db: Session, ws: Workspace) -> PipelineRun | None:
    return db.scalars(
        select(PipelineRun)
        .where(PipelineRun.workspace_id == ws.id, PipelineRun.kind == "brand_library")
        .order_by(PipelineRun.created_at.desc())
        .limit(1)
    ).first()


def _run_artifacts(db: Session, run_id: uuid.UUID, kind: str) -> list[Artifact]:
    return list(
        db.scalars(
            select(Artifact)
            .where(Artifact.run_id == run_id, Artifact.kind == kind)
            .order_by(Artifact.created_at)
        )
    )


def _build(db: Session, run: PipelineRun) -> LibraryBuild:
    error = None
    if run.state == "failed":
        failed = db.scalars(
            select(StepRun)
            .where(StepRun.run_id == run.id, StepRun.status == "failed")
            .order_by(StepRun.finished_at.desc())
        ).first()
        error = (failed.error or {}).get("message") if failed else "The build failed."
    snaps = _run_artifacts(db, run.id, "CrawlSnapshot")
    snap = CrawlSnapshot.model_validate(snaps[-1].body) if snaps else None
    cost = db.scalar(
        select(func.coalesce(func.sum(UsageEvent.cost_usd_micros), 0)).where(UsageEvent.run_id == run.id)
    )
    return LibraryBuild(
        run_id=str(run.id),
        state=run.state,
        error=error,
        crawler=snap.crawler if snap else None,
        pages=[p.url for p in snap.pages] if snap else [],
        skipped=snap.skipped if snap else [],
        cost_usd=round(int(cost or 0) / 1_000_000, 4),
        started_at=run.created_at,
        updated_at=run.updated_at,
        steps=_steps(db, run.id),
    )


def _steps(db: Session, run_id: uuid.UUID) -> list[StepView]:
    from athena.api.plan_view import step_views  # the same step view as a campaign plan's

    return step_views(db, run_id)


def _library_from_run(db: Session, run_id: uuid.UUID) -> Library | None:
    kits = _run_artifacts(db, run_id, "BrandKit")
    profiles = _run_artifacts(db, run_id, "CompanyProfile")
    if not kits or not profiles:
        return None
    return Library(
        brand_kit=BrandKit.model_validate(kits[-1].body),
        company=CompanyProfile.model_validate(profiles[-1].body),
        offerings=[OfferingKit.model_validate(a.body) for a in _run_artifacts(db, run_id, "OfferingKit")],
    )


def _confirmed(db: Session, row: BrandLibrary) -> Library:
    kit = db.get_one(Artifact, row.brand_kit_id)
    profile = db.get_one(Artifact, row.company_profile_id)
    offerings = [db.get_one(Artifact, uuid.UUID(i)) for i in row.offering_ids]
    return Library(
        brand_kit=BrandKit.model_validate(kit.body),
        company=CompanyProfile.model_validate(profile.body),
        offerings=[OfferingKit.model_validate(o.body) for o in offerings],
    )


def _view(db: Session, ws: Workspace) -> BrandLibraryView:
    run = _latest_run(db, ws)
    row = db.get(BrandLibrary, ws.id)
    view = BrandLibraryView(client_id=str(ws.id), website_url=ws.website_url)
    if run is not None:
        view.build = _build(db, run)
        if run.state == "awaiting_review":
            view.draft = _library_from_run(db, run.id)
        measured = _run_artifacts(db, run.id, "BrandMeasurements")
        if measured:
            m = BrandMeasurements.model_validate(measured[-1].body)
            questions = view.draft.company.questions if view.draft else []
            view.candidates = Candidates(colours=m.colours, fonts=m.fonts, logos=m.logos, questions=questions)
    if row is not None:
        view.confirmed = _confirmed(db, row)
        view.version, view.confirmed_by, view.confirmed_at = row.version, row.confirmed_by, row.confirmed_at
    if view.draft and view.confirmed:
        c, d = view.confirmed, view.draft
        view.diff = library_diff(c.brand_kit, c.company, c.offerings, d.brand_kit, d.company, d.offerings)
    social_arts = (
        _run_artifacts(db, run.id, "SocialProfile")
        if run is not None and run.state == "awaiting_review"
        else []
    )
    if not social_arts and row is not None:
        social_arts = [db.get_one(Artifact, uuid.UUID(i)) for i in (row.social_profile_ids or [])]
    view.social = [SocialProfile.model_validate(a.body) for a in social_arts]
    shown = view.draft or view.confirmed
    if shown and shown.brand_kit.logo and shown.brand_kit.logo.blob_sha256:
        key = blob_key(ws.tenant_id, shown.brand_kit.logo.blob_sha256)
        view.logo_url = get_store().signed_url(key, seconds=900)
    return view


@router.get("/clients/{client_id}/brand-library", response_model=BrandLibraryView)
def get_library(client_id: str, db: DbSession, _: SignedIn) -> BrandLibraryView:
    return _view(db, find_client(db, client_id))


@router.post(
    "/clients/{client_id}/brand-library/build",
    response_model=BrandLibraryView,
    status_code=status.HTTP_202_ACCEPTED,
)
def build_library(client_id: str, db: DbSession, who: SignedIn) -> BrandLibraryView:
    ws = find_client(db, client_id)
    if not ws.website_url:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Add the client's website on the client page first."
        )
    current = _latest_run(db, ws)
    if current is not None and current.state not in FINAL | {"awaiting_review"}:
        raise HTTPException(status.HTTP_409_CONFLICT, "Athena is already building this brand library.")
    budget = check_workspace_month(db, ws.id, month_key(datetime.now(UTC)), BUILD_ESTIMATE_USD_MICROS)
    if not budget.ok:
        raise HTTPException(status.HTTP_409_CONFLICT, budget.refusal(ws.name))
    if current is not None and current.state == "awaiting_review":
        engine.apply_run_event(db, current.id, "cancel")  # a new build replaces the unreviewed one
    run_id, applied = engine.start_run(db, "brand_library", workspace_id=ws.id)
    db.add(
        AuditEvent(
            actor=actor_label(who),
            action="brand_library.build",
            target=str(ws.id),
            detail={"run": str(run_id)},
        )
    )
    db.commit()
    enqueue(applied.all_step_run_ids())
    return _view(db, ws)


@router.put("/clients/{client_id}/brand-library", response_model=BrandLibraryView)
def confirm_library(client_id: str, body: ConfirmLibrary, db: DbSession, who: SignedIn) -> BrandLibraryView:
    """Save the library as staff confirmed it: new versions of each artifact (ADR-0005)."""
    ws = find_client(db, client_id)
    actor = actor_label(who)
    run = _latest_run(db, ws)
    reviewing = run is not None and run.state == "awaiting_review"
    row = db.get(BrandLibrary, ws.id)

    def lineage_of(kind: str, index: int = 0) -> uuid.UUID | None:
        source: list[Artifact] = []
        if reviewing and run is not None:
            source = _run_artifacts(db, run.id, kind)
        elif row is not None:
            ids = {"BrandKit": [row.brand_kit_id], "CompanyProfile": [row.company_profile_id]}.get(
                kind, [uuid.UUID(i) for i in row.offering_ids]
            )
            source = [db.get_one(Artifact, i) for i in ids]
        return source[index].lineage_id if index < len(source) else None

    def write(kind: str, model: Any, index: int = 0) -> uuid.UUID:
        return write_artifact(
            db,
            NewArtifact(kind=kind, body=model.model_dump(mode="json"), lineage_id=lineage_of(kind, index)),
            tenant_id=ws.tenant_id,
            producer=f"staff:{actor}",
            workspace_id=ws.id,
        )

    lib = body.library
    kit_id = write("BrandKit", lib.brand_kit)
    profile_id = write("CompanyProfile", lib.company)
    offering_ids = [str(write("OfferingKit", o, i)) for i, o in enumerate(lib.offerings)]
    if row is None:
        row = BrandLibrary(
            workspace_id=ws.id,
            version=0,
            brand_kit_id=kit_id,
            company_profile_id=profile_id,
            offering_ids=[],
            confirmed_by=actor,
        )
        db.add(row)
    row.version += 1
    row.brand_kit_id, row.company_profile_id, row.offering_ids = kit_id, profile_id, offering_ids
    row.confirmed_by, row.confirmed_at = actor, datetime.now(UTC)
    if reviewing and run is not None:
        row.run_id = run.id
        row.social_profile_ids = [str(a.artifact_id) for a in _run_artifacts(db, run.id, "SocialProfile")]
        engine.apply_run_event(db, run.id, "library_confirmed")
    db.flush()
    # Free updates are applied now; paid ones are only marked (ADR-0031).
    relaid, step_runs = impact.apply_free_updates(db, ws, actor)
    db.add(
        AuditEvent(
            actor=actor,
            action="brand_library.confirm",
            target=str(ws.id),
            detail={"version": row.version, "offerings": len(offering_ids), "relaid_out": relaid},
        )
    )
    db.commit()
    enqueue(step_runs)
    view = _view(db, ws)
    view.relaid_out = relaid
    return view


@router.get("/clients/{client_id}/brand-library/logo", response_model=SignedUrl)
def logo_url(client_id: str, db: DbSession, _: SignedIn) -> SignedUrl:
    view = _view(db, find_client(db, client_id))
    if not view.logo_url:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No logo is stored for this client yet.")
    return SignedUrl(url=view.logo_url, expires_in=900)
