"""Competitors and what they post (ADR-0061): the list per client, and reading their public pages."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from athena import competitor_suggest
from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.plan_view import step_views
from athena.api.routes_clients import find_client
from athena.artifacts import NewArtifact, write_artifact
from athena.competitor_suggest import CompetitorSuggestions
from athena.db.tables import Artifact, AuditEvent, PipelineRun
from athena.orchestration import engine
from athena.schemas.api import FileInfo, StepView
from athena.schemas.brand import (
    CompetitorAds,
    CompetitorHandle,
    CompetitorLandscape,
    CompetitorPosts,
    CompetitorProfile,
    CompetitorSet,
    CompetitorSites,
    PostAnalyses,
    ReelBreakdowns,
    SourceLink,
    platform_of,
)

router = APIRouter(prefix="/api", tags=["competitors"])


def _enqueue(ids: Iterable[uuid.UUID]) -> None:
    from athena.orchestration.queue import enqueue_step

    enqueue_step(ids)


enqueue: Callable[[Iterable[uuid.UUID]], None] = _enqueue  # tests replace this


class CompetitorsView(BaseModel):
    competitors: CompetitorSet
    posts: CompetitorPosts | None = None
    state: str | None = Field(default=None, description="The latest read: collecting, ready or failed.")
    error: str | None = None
    steps: list[StepView] = Field(default_factory=list[StepView], description="ADR-0067: what is running.")
    sites: CompetitorSites | None = None  # ADR-0071: websites, products, positioning
    analyses: PostAnalyses | None = None  # ADR-0061 step 3
    reels: ReelBreakdowns | None = None  # ADR-0061 step 4
    ads: CompetitorAds | None = None  # ADR-0010: ad libraries, manual and Meta's
    client_social: list[CompetitorProfile] = Field(
        default_factory=list[CompetitorProfile],
        description="The client's own pages from the brand library, rated the same way: the benchmark.",
    )
    landscape: CompetitorLandscape | None = None  # ADR-0061 step 5
    landscape_id: str | None = None  # which landscape a plan's chosen findings come from


def _latest(db: DbSession, workspace_id: uuid.UUID, kind: str) -> Artifact | None:
    return db.scalars(
        select(Artifact)
        .where(Artifact.workspace_id == workspace_id, Artifact.kind == kind)
        .order_by(Artifact.created_at.desc())
    ).first()


def _latest_client(db: DbSession, workspace_id: uuid.UUID, kind: str) -> Artifact | None:
    """The newest artifact of a kind from the client's own reads, not a campaign's (ADR-0075)."""
    from athena.competitors import run_campaign

    for row in db.scalars(
        select(Artifact)
        .where(Artifact.workspace_id == workspace_id, Artifact.kind == kind)
        .order_by(Artifact.created_at.desc())
        .limit(50)
    ):
        if run_campaign(db, row.run_id) is None:
            return row
    return None


def _latest_read_run(db: DbSession, workspace_id: uuid.UUID, campaign_id: str | None) -> PipelineRun | None:
    """The newest competitors read for the client (campaign None) or for one campaign."""
    from athena.competitors import run_campaign

    for run in db.scalars(
        select(PipelineRun)
        .where(PipelineRun.workspace_id == workspace_id, PipelineRun.kind == "competitors")
        .order_by(PipelineRun.created_at.desc())
        .limit(50)
    ):
        if run_campaign(db, run.id) == campaign_id:
            return run
    return None


def _run_error(db: DbSession, run: PipelineRun | None) -> str | None:
    from athena.db.tables import StepRun

    if run is None or run.state != "failed":
        return None
    sr = db.scalars(select(StepRun).where(StepRun.run_id == run.id, StepRun.status == "failed")).first()
    return str((sr.error or {}).get("message", "")) if sr is not None and sr.error else "The read stopped."


def _client_social(db: DbSession, workspace_id: uuid.UUID) -> list[CompetitorProfile]:
    from athena.competitors import client_benchmark

    return client_benchmark(db, workspace_id)


def _view(db: DbSession, workspace_id: uuid.UUID) -> CompetitorsView:
    """The client page's view: the client's list and its own reads; campaign reads stay with their
    campaign (ADR-0075)."""
    s = _latest(db, workspace_id, "CompetitorSet")
    p = _latest_client(db, workspace_id, "CompetitorPosts")
    w = _latest_client(db, workspace_id, "CompetitorSites")
    a = _latest_client(db, workspace_id, "PostAnalyses")
    rb = _latest_client(db, workspace_id, "ReelBreakdowns")
    ad = _latest_client(db, workspace_id, "CompetitorAds")
    land = _latest_client(db, workspace_id, "CompetitorLandscape")
    run = _latest_read_run(db, workspace_id, None)
    error = _run_error(db, run)
    return CompetitorsView(
        competitors=CompetitorSet.model_validate(s.body) if s else CompetitorSet(),
        posts=CompetitorPosts.model_validate(p.body) if p else None,
        state=run.state if run else None,
        error=error,
        steps=step_views(db, run.id) if run else [],
        sites=CompetitorSites.model_validate(w.body) if w else None,
        analyses=PostAnalyses.model_validate(a.body) if a else None,
        reels=ReelBreakdowns.model_validate(rb.body) if rb else None,
        ads=CompetitorAds.model_validate(ad.body) if ad else None,
        client_social=_client_social(db, workspace_id),
        landscape=CompetitorLandscape.model_validate(land.body) if land else None,
        landscape_id=str(land.artifact_id) if land else None,
    )


def _site(v: str | None) -> str | None:
    v = (v or "").strip()
    if not v:
        return None
    return v if v.startswith(("http://", "https://")) else f"https://{v}"


@router.get("/clients/{client_id}/competitors", response_model=CompetitorsView)
def get_competitors(client_id: str, db: DbSession, _: SignedIn) -> CompetitorsView:
    return _view(db, find_client(db, client_id).id)


def tidy_link(link: SourceLink) -> SourceLink:
    """A full URL, and the platform inferred from it unless the team chose one (ADR-0072)."""
    url = link.url.strip()
    if "://" not in url:
        url = f"https://{url.lstrip('@')}" if "." in url else url
    platform = platform_of(url) if link.platform == "other" else link.platform
    return link.model_copy(update={"url": url, "platform": platform})


def _tidy(c: CompetitorHandle, actor: str) -> CompetitorHandle:
    """The first version's single handle becomes a link; new observations get who and when."""
    today = datetime.now(UTC).date().isoformat()
    notes = [o if o.by else o.model_copy(update={"by": actor, "at": o.at or today}) for o in c.observations]
    links = [tidy_link(x) for x in c.all_links()][:8]
    # ADR-0071's main website: the one given, else the first website link. Shops and further websites
    # in the links are read too (ADR-0072, competitor_sites.wanted_sites).
    website = _site(c.website) or next((x.url for x in links if x.platform == "website"), None)
    return CompetitorHandle(
        name=c.name.strip(), website=website, links=links, observations=notes, by_hand=c.by_hand, ads=c.ads
    )


class ResearchRead(BaseModel):
    """One read of the competitors (ADR-0061): a landscape and what it was made from."""

    landscape_id: str
    checked_at: str
    created_at: datetime
    findings: int
    posts: int
    analysed_again: bool = False  # made by "Analyse patterns with AI" from an earlier read's posts
    posts_checked_at: str | None = None  # when the posts it studied were read
    campaign_id: str | None = None  # ADR-0075: a campaign read (the client's and the campaign's competitors)


class AnalysisView(BaseModel):
    """The latest "Analyse patterns with AI" run for a client, with its live steps (ADR-0067)."""

    state: str
    error: str | None = None
    steps: list[StepView] = Field(default_factory=list[StepView])
    landscape_id: str | None = None  # the new read, once the analysis is done


# Each analysed post is a small free-tier-first call, plus one landscape call: well under this.
ANALYSE_ESTIMATE_USD_MICROS = 200_000
WORKING_RUN = frozenset(
    {"created", "collecting", "reading_sites", "reading_ads", "analysing", "breaking_down", "landscaping"}
)


class ResearchSnapshot(BaseModel):
    """Everything one read found, for the social research panel (#77)."""

    landscape_id: str
    checked_at: str
    posts: CompetitorPosts | None = None
    analyses: PostAnalyses | None = None
    reels: ReelBreakdowns | None = None
    ads: CompetitorAds | None = None
    sites: CompetitorSites | None = None
    landscape: CompetitorLandscape


def _in_run(db: DbSession, run_id: uuid.UUID | None, kind: str) -> Artifact | None:
    if run_id is None:
        return None
    return db.scalars(
        select(Artifact)
        .where(Artifact.run_id == run_id, Artifact.kind == kind)
        .order_by(Artifact.created_at.desc())
    ).first()


@router.get("/clients/{client_id}/competitors/reads", response_model=list[ResearchRead])
def list_reads(
    client_id: str, db: DbSession, _: SignedIn, campaign_id: str | None = None
) -> list[ResearchRead]:
    """The client's competitor reads, newest first, and with ``campaign_id`` that campaign's too
    (ADR-0075): each can be opened and its findings used in a plan."""
    from athena.competitors import run_campaign
    from athena.schemas.brand import landscape_findings

    ws = find_client(db, client_id)
    out: list[ResearchRead] = []
    for row in db.scalars(
        select(Artifact)
        .where(Artifact.workspace_id == ws.id, Artifact.kind == "CompetitorLandscape")
        .order_by(Artifact.created_at.desc())
        .limit(60)
    ):
        made_for = run_campaign(db, row.run_id)
        if made_for is not None and made_for != campaign_id:
            continue
        if len(out) >= 20:
            break
        land = CompetitorLandscape.model_validate(row.body)
        posts = _in_run(db, row.run_id, "CompetitorPosts")
        found = CompetitorPosts.model_validate(posts.body) if posts else None
        run = db.get(PipelineRun, row.run_id) if row.run_id else None
        out.append(
            ResearchRead(
                landscape_id=str(row.artifact_id),
                checked_at=land.checked_at,
                created_at=row.created_at,
                findings=len(landscape_findings(land)),
                posts=sum(len(c.posts) for c in found.competitors) if found else 0,
                analysed_again=run is not None and run.kind == "competitor_analysis",
                posts_checked_at=found.checked_at if found else None,
                campaign_id=made_for,
            )
        )
    return out


@router.get("/clients/{client_id}/competitors/reads/{landscape_id}", response_model=ResearchSnapshot)
def get_read(client_id: str, landscape_id: uuid.UUID, db: DbSession, _: SignedIn) -> ResearchSnapshot:
    """One read with its posts, their analysis and the websites, all from the same run."""
    ws = find_client(db, client_id)
    row = db.scalars(
        select(Artifact).where(
            Artifact.artifact_id == landscape_id,
            Artifact.workspace_id == ws.id,
            Artifact.kind == "CompetitorLandscape",
        )
    ).first()
    if row is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "That competitor read is not this client's. Reload the page and choose another.",
        )
    land = CompetitorLandscape.model_validate(row.body)
    p = _in_run(db, row.run_id, "CompetitorPosts")
    a = _in_run(db, row.run_id, "PostAnalyses")
    w = _in_run(db, row.run_id, "CompetitorSites")
    rb = _in_run(db, row.run_id, "ReelBreakdowns")
    ad = _in_run(db, row.run_id, "CompetitorAds")
    return ResearchSnapshot(
        landscape_id=str(row.artifact_id),
        checked_at=land.checked_at,
        posts=CompetitorPosts.model_validate(p.body) if p else None,
        analyses=PostAnalyses.model_validate(a.body) if a else None,
        reels=ReelBreakdowns.model_validate(rb.body) if rb else None,
        ads=CompetitorAds.model_validate(ad.body) if ad else None,
        sites=CompetitorSites.model_validate(w.body) if w else None,
        landscape=land,
    )


def _analysis_view(db: DbSession, run: PipelineRun) -> AnalysisView:
    from athena.db.tables import StepRun

    error = None
    if run.state == "failed":
        sr = db.scalars(select(StepRun).where(StepRun.run_id == run.id, StepRun.status == "failed")).first()
        error = (
            str((sr.error or {}).get("message", ""))
            if sr is not None and sr.error
            else "The analysis stopped."
        )
    land = _in_run(db, run.id, "CompetitorLandscape")
    return AnalysisView(
        state=run.state,
        error=error,
        steps=step_views(db, run.id),
        landscape_id=str(land.artifact_id) if land and run.state == "ready" else None,
    )


def _latest_run(db: DbSession, workspace_id: uuid.UUID, kind: str) -> PipelineRun | None:
    return db.scalars(
        select(PipelineRun)
        .where(PipelineRun.workspace_id == workspace_id, PipelineRun.kind == kind)
        .order_by(PipelineRun.created_at.desc())
    ).first()


@router.get("/clients/{client_id}/competitors/analysis", response_model=AnalysisView | None)
def get_analysis(client_id: str, db: DbSession, _: SignedIn) -> AnalysisView | None:
    """The latest "Analyse patterns with AI" run, with its steps, or null when there has been none."""
    run = _latest_run(db, find_client(db, client_id).id, "competitor_analysis")
    return _analysis_view(db, run) if run else None


@router.post(
    "/clients/{client_id}/competitors/reads/{landscape_id}/analyse",
    response_model=AnalysisView,
    status_code=status.HTTP_202_ACCEPTED,
)
def analyse_read(client_id: str, landscape_id: uuid.UUID, db: DbSession, who: SignedIn) -> AnalysisView:
    """ "Analyse patterns with AI" (ADR-0061): the AI studies one read's posts again and writes
    a new landscape, without reading the pages again. The other way is reading the competitors, which
    runs the same analysis on fresh posts. Metered, after the client's budget check (ADR-0020)."""
    from athena.metering.ledger import check_workspace_month, month_key

    ws = find_client(db, client_id)
    row = db.scalars(
        select(Artifact).where(
            Artifact.artifact_id == landscape_id,
            Artifact.workspace_id == ws.id,
            Artifact.kind == "CompetitorLandscape",
        )
    ).first()
    if row is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "That competitor read is not this client's. Reload the page and choose another.",
        )
    posts = _in_run(db, row.run_id, "CompetitorPosts")
    found = CompetitorPosts.model_validate(posts.body) if posts else None
    if posts is None or found is None or not any(c.read_ok and c.posts for c in found.competitors):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This read has no posts to analyse. Read the competitors' recent posts on the client page first.",
        )
    for kind in ("competitors", "competitor_analysis"):
        busy = _latest_run(db, ws.id, kind)
        if busy is not None and busy.state in WORKING_RUN:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Athena is already reading or analysing the competitors. Wait for it.",
            )
    budget = check_workspace_month(db, ws.id, month_key(datetime.now(UTC)), ANALYSE_ESTIMATE_USD_MICROS)
    if not budget.ok:
        raise HTTPException(status.HTTP_409_CONFLICT, budget.refusal(ws.name))
    actor = actor_label(who)
    run_id, applied = engine.start_run(db, "competitor_analysis", workspace_id=ws.id)
    # The steps read the run's posts and websites: copies of the chosen read's, linked to them.
    sources = [
        posts,
        _in_run(db, row.run_id, "CompetitorSites"),
        _in_run(db, row.run_id, "CompetitorAds"),
        _in_run(db, row.run_id, "CompetitorScope"),
    ]
    for src in (a for a in sources if a is not None):
        write_artifact(
            db,
            NewArtifact(kind=src.kind, body=src.body, inputs={src.artifact_id: "analysed_again"}),
            tenant_id=ws.tenant_id,
            producer=f"staff:{actor}",
            workspace_id=ws.id,
            run_id=run_id,
        )
    db.add(
        AuditEvent(
            actor=actor,
            action="competitors.analyse",
            target=str(ws.id),
            detail={"read": str(row.artifact_id), "run": str(run_id)},
        )
    )
    db.commit()
    enqueue(applied.all_step_run_ids())
    db.expire_all()
    return _analysis_view(db, db.get_one(PipelineRun, run_id))


@router.put("/clients/{client_id}/competitors", response_model=CompetitorsView)
def save_competitors(client_id: str, body: CompetitorSet, db: DbSession, who: SignedIn) -> CompetitorsView:
    ws = find_client(db, client_id)
    actor = actor_label(who)
    clean = CompetitorSet(competitors=[_tidy(c, actor) for c in body.competitors])
    old = _latest(db, ws.id, "CompetitorSet")
    write_artifact(
        db,
        NewArtifact(
            kind="CompetitorSet",
            body=clean.model_dump(mode="json"),
            lineage_id=old.lineage_id if old else None,
        ),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
    )
    db.add(
        AuditEvent(
            actor=actor,
            action="competitors.save",
            target=str(ws.id),
            detail={"count": len(clean.competitors)},
        )
    )
    db.flush()
    return _view(db, ws.id)


@router.post(
    "/clients/{client_id}/competitors/collect",
    response_model=CompetitorsView,
    status_code=status.HTTP_202_ACCEPTED,
)
def collect(client_id: str, db: DbSession, who: SignedIn) -> CompetitorsView:
    """Read the competitors now: Instagram through Meta (ADR-0072), then their websites and products
    (Firecrawl, metered, ADR-0071). Results are kept and reused."""
    ws = find_client(db, client_id)
    if not _view(db, ws.id).competitors.competitors:
        raise HTTPException(status.HTTP_409_CONFLICT, "Add a competitor's handle first.")
    _run_id, applied = engine.start_run(db, "competitors", workspace_id=ws.id)
    db.add(AuditEvent(actor=actor_label(who), action="competitors.collect", target=str(ws.id), detail={}))
    db.commit()
    enqueue(applied.all_step_run_ids())
    db.expire_all()
    return _view(db, ws.id)


@router.post("/clients/{client_id}/competitors/suggest", response_model=CompetitorSuggestions)
def suggest_competitors(client_id: str, db: DbSession, who: SignedIn) -> CompetitorSuggestions:
    """Suggest competitors from a few web searches (ADR-0071). Nothing is added until staff choose."""
    ws = find_client(db, client_id)
    db.add(AuditEvent(actor=actor_label(who), action="competitors.suggest", target=str(ws.id), detail={}))
    return competitor_suggest.suggest(db, ws)


# --- a campaign's own competitors (ADR-0075) -------------------------------------------------------


class CampaignCompetitorsView(BaseModel):
    """One campaign's own competitors, such as a product's rivals, and its latest read's steps."""

    campaign_id: str
    competitors: CompetitorSet  # the campaign's own list
    client_competitors: list[str] = Field(
        default_factory=list[str], description="The client's competitors, which a campaign read covers too."
    )
    state: str | None = None
    error: str | None = None
    steps: list[StepView] = Field(default_factory=list[StepView])


def _campaign_view(db: DbSession, campaign_id: str, workspace_id: uuid.UUID) -> CampaignCompetitorsView:
    from athena.competitors import campaign_list

    own = campaign_list(db, workspace_id, campaign_id)
    client = _latest(db, workspace_id, "CompetitorSet")
    run = _latest_read_run(db, workspace_id, campaign_id)
    return CampaignCompetitorsView(
        campaign_id=campaign_id,
        competitors=CompetitorSet.model_validate(own.body) if own else CompetitorSet(),
        client_competitors=[c.name for c in CompetitorSet.model_validate(client.body).competitors]
        if client
        else [],
        state=run.state if run else None,
        error=_run_error(db, run),
        steps=step_views(db, run.id) if run else [],
    )


@router.get("/campaigns/{campaign_id}/competitors", response_model=CampaignCompetitorsView)
def get_campaign_competitors(campaign_id: str, db: DbSession, _: SignedIn) -> CampaignCompetitorsView:
    from athena.api.routes_campaigns import _campaign  # pyright: ignore[reportPrivateUsage]

    c, ws = _campaign(db, campaign_id)
    return _campaign_view(db, str(c.id), ws.id)


@router.put("/campaigns/{campaign_id}/competitors", response_model=CampaignCompetitorsView)
def save_campaign_competitors(
    campaign_id: str, body: CompetitorSet, db: DbSession, who: SignedIn
) -> CampaignCompetitorsView:
    """Save the campaign's own competitor list: a new version, kept beside the client's (ADR-0075)."""
    from athena.api.routes_campaigns import _campaign  # pyright: ignore[reportPrivateUsage]
    from athena.competitors import campaign_list
    from athena.schemas.brand import CampaignCompetitorSet

    c, ws = _campaign(db, campaign_id)
    actor = actor_label(who)
    clean = CampaignCompetitorSet(
        campaign_id=str(c.id), competitors=[_tidy(x, actor) for x in body.competitors]
    )
    old = campaign_list(db, ws.id, str(c.id))
    write_artifact(
        db,
        NewArtifact(
            kind="CampaignCompetitorSet",
            body=clean.model_dump(mode="json"),
            lineage_id=old.lineage_id if old else None,
        ),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
    )
    db.add(
        AuditEvent(
            actor=actor,
            action="competitors.save_campaign",
            target=str(c.id),
            detail={"count": len(clean.competitors)},
        )
    )
    db.flush()
    return _campaign_view(db, str(c.id), ws.id)


@router.post(
    "/campaigns/{campaign_id}/competitors/collect",
    response_model=CampaignCompetitorsView,
    status_code=status.HTTP_202_ACCEPTED,
)
def collect_for_campaign(campaign_id: str, db: DbSession, who: SignedIn) -> CampaignCompetitorsView:
    """A campaign read (ADR-0075): the client's competitors and the campaign's own, read and analysed the
    same way as the client's (Meta, websites, posts studied, landscape). It stays with this campaign."""
    from athena.api.routes_campaigns import _campaign  # pyright: ignore[reportPrivateUsage]
    from athena.competitors import competitors_for
    from athena.schemas.brand import CompetitorScope

    c, ws = _campaign(db, campaign_id)
    if not competitors_for(db, ws.id, str(c.id)):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Add a competitor first, here for this campaign or on the client page for every campaign.",
        )
    for kind in ("competitors", "competitor_analysis"):
        busy = _latest_run(db, ws.id, kind)
        if busy is not None and busy.state in WORKING_RUN:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Athena is already reading or analysing the competitors. Wait for it.",
            )
    actor = actor_label(who)
    run_id, applied = engine.start_run(db, "competitors", workspace_id=ws.id)
    write_artifact(
        db,
        NewArtifact(
            kind="CompetitorScope", body=CompetitorScope(campaign_id=str(c.id)).model_dump(mode="json")
        ),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
        run_id=run_id,
    )
    db.add(AuditEvent(actor=actor, action="competitors.collect_campaign", target=str(c.id), detail={}))
    db.commit()
    enqueue(applied.all_step_run_ids())
    db.expire_all()
    return _campaign_view(db, str(c.id), ws.id)


# --- ADR-0060: a competitor's picture as a style reference for generation ------------------------

REFERENCE_TAG = "competitor reference"


class ReferenceIn(BaseModel):
    post_url: str = Field(min_length=8, max_length=2000)


def _find_post(db: DbSession, workspace_id: uuid.UUID, post_url: str) -> tuple[str, str] | None:
    """(competitor name, picture link) of a post in this client's reads, newest read first."""
    from athena.schemas.brand import CompetitorPosts as _Posts

    for a in db.scalars(
        select(Artifact)
        .where(Artifact.workspace_id == workspace_id, Artifact.kind == "CompetitorPosts")
        .order_by(Artifact.created_at.desc())
        .limit(10)
    ):
        posts = _Posts.model_validate(a.body)
        for who in posts.competitors:
            for p in who.posts:
                if p.url == post_url and p.image_url:
                    return who.name, p.image_url
    return None


@router.post(
    "/clients/{client_id}/competitors/reference",
    response_model=FileInfo,
    status_code=status.HTTP_201_CREATED,
)
def use_as_reference(client_id: str, body: ReferenceIn, db: DbSession, who: SignedIn) -> FileInfo:
    """Keep a competitor post's picture as one of the client's brand files, marked as a competitor
    reference, so a generated picture can take its look (ADR-0060: reproducing is allowed; how close
    the result is shows at the gates). It is never offered as the client's own photo."""
    from athena.api.routes_clients import _clean_image, file_info  # pyright: ignore[reportPrivateUsage]
    from athena.db.tables import Upload
    from athena.steps.social import _download  # pyright: ignore[reportPrivateUsage]
    from athena.storage import put_blob

    ws = find_client(db, client_id)
    found = _find_post(db, ws.id, body.post_url)
    if found is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That post, with a picture, is not in this client's competitor reads."
        )
    name, image_url = found
    try:
        got = _download(image_url)
    except Exception:  # noqa: BLE001 - shown below in plain words
        got = None
    if got is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The picture's link has expired (Instagram's do after a while). Read the competitors again, then "
            "use it as a reference.",
        )
    data, mime, width, height = _clean_image(got[0])
    blob = put_blob(db, data, mime, tenant_id=ws.tenant_id, width=width, height=height)
    up = Upload(
        workspace_id=ws.id,
        blob_sha256=blob.sha256,
        filename=f"{name} reference.{'jpg' if mime == 'image/jpeg' else 'png'}"[:240],
        kind="image",
        mime=mime,
        size=blob.size,
        purpose="brand",
        tags=[REFERENCE_TAG, name[:40]],
        source_url=body.post_url,
        rights_attested=False,
        uploaded_by=actor_label(who),
    )
    db.add(up)
    db.flush()
    db.add(
        AuditEvent(
            actor=actor_label(who),
            action="competitor.reference",
            target=str(up.id),
            detail={"competitor": name, "post": body.post_url},
        )
    )
    db.commit()
    return file_info(up, ws.tenant_id)
