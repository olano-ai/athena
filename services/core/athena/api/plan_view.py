"""The campaign plan as the web app shows it (ADR-0029, ADR-0039, ADR-0016)."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from athena import impact
from athena.copywriting.claims import register_for
from athena.copywriting.localise import ESTIMATE_USD_MICROS as LOCALISE_ESTIMATE_USD_MICROS
from athena.db.tables import (
    Artifact,
    Campaign,
    PipelineRun,
    Provenance,
    RevisionRound,
    StepRun,
    Upload,
    UsageEvent,
    WorkItem,
    Workspace,
)
from athena.generation import generation_config
from athena.publishers.scheduler_csv import hootsuite_takes
from athena.reels import reel_suggested
from athena.replan import BY_KEY, STEP_ORDER
from athena.replan import options as rerun_options
from athena.scheduling import scheduling_config
from athena.schemas.api import (
    ConceptItem,
    ConceptView,
    PlanView,
    ReelInfo,
    RoundView,
    StepLogLine,
    StepView,
)
from athena.schemas.brand import CompetitorEvidence
from athena.schemas.planning import (
    CampaignStrategy,
    Concept,
    ContentCalendar,
    CreativeDirections,
    ExportPackage,
    LocalisedCopy,
    PostCopy,
    ResearchBrief,
    StepNotes,
    StrategyAlignment,
    StrategyPick,
)
from athena.schemas.production import AssetSet, PostRequest, QACheck, current_requests
from athena.schemas.publishing import ScheduledPost
from athena.steps.export import latest_decisions, review_depth
from athena.steps.planning import PLACEMENTS, PlanRequest, latest_concepts, planning_config
from athena.storage import get_store
from athena.storage.blobs import blob_key, readable_error


def concept_estimate_usd(c: Concept) -> float:
    """What producing a concept may cost: generated frames × ratios at the final ceiling."""
    generated = sum(1 for f in c.frames if f.media == "generate")
    return round(generated * len(c.ratios) * generation_config().ceilings.final_usd, 2)


def _latest(db: Session, run_id: uuid.UUID, kind: str) -> Artifact | None:
    return db.scalars(
        select(Artifact)
        .where(Artifact.run_id == run_id, Artifact.kind == kind)
        .order_by(Artifact.created_at.desc())
        .limit(1)
    ).first()


# What each editable step's output feeds, in order (ADR-0063): an edit leaves these out of date.
_FEEDS = {
    "ResearchBrief": (
        "research",
        (
            ("StrategyAlignment", "alignment"),
            ("CreativeDirections", "directions"),
            ("CampaignStrategy", "strategy"),
            ("ContentCalendar", "calendar"),
            ("Concept", "posts"),
            ("PostCopy", "captions"),
        ),
    ),
    "CampaignStrategy": (
        "strategy",
        (("ContentCalendar", "calendar"), ("Concept", "posts"), ("PostCopy", "captions")),
    ),
    "ContentCalendar": ("calendar", (("Concept", "posts"), ("PostCopy", "captions"))),
}


def _is_copy(db: Session, artifact_id: uuid.UUID) -> bool:
    """A regenerated run's copy of an earlier output (ADR-0063) is not a hand edit."""
    from athena.db.tables import ArtifactInput

    return (
        db.scalars(
            select(ArtifactInput.role).where(
                ArtifactInput.artifact_id == artifact_id, ArtifactInput.role == "copied"
            )
        ).first()
        is not None
    )


def _stale_after_edits(db: Session, run_id: uuid.UUID) -> tuple[list[str], list[str]]:
    """Steps made before the latest version of an earlier step, and the steps the team edited by hand.

    A later step is out of date when an earlier one changed after it: a hand edit, a restore, or a
    "this step only" regenerate (ADR-0063). In a run that went forward normally, nothing is."""
    stale: list[str] = []
    edited: list[str] = []
    for kind, (name, feeds) in _FEEDS.items():
        latest = _latest(db, run_id, kind)
        if latest is None:
            continue
        if (latest.producer or "").startswith("staff:") and not _is_copy(db, latest.artifact_id):
            edited.append(name)
        for down_kind, down in feeds:
            first = db.scalars(
                select(Artifact.created_at)
                .where(Artifact.run_id == run_id, Artifact.kind == down_kind)
                .order_by(Artifact.created_at.desc())
                .limit(1)
            ).first()
            if first is not None and first < latest.created_at and down not in stale:
                stale.append(down)
    # "Posts only" (ADR-0063): the posts were written again after their captions, which stay as they were.
    if "captions" not in stale and _started_with(db, run_id, "only_posts"):
        stale.append("captions")
    return stale, edited


def _started_with(db: Session, run_id: uuid.UUID, event: str) -> bool:
    from athena.db.tables import RunEvent

    return (
        db.scalars(select(RunEvent.id).where(RunEvent.run_id == run_id, RunEvent.event == event)).first()
        is not None
    )


def run_chain(db: Session, run_id: uuid.UUID) -> list[tuple[uuid.UUID, str | None]]:
    """This run and the runs it was regenerated from (ADR-0063), oldest first, each with the step
    the next run regenerated (None for the newest)."""
    chain: list[tuple[uuid.UUID, str | None]] = []
    current, regenerated = run_id, None
    while current is not None and len(chain) < 20:
        chain.append((current, regenerated))
        notes = db.scalars(
            select(Artifact)
            .where(Artifact.run_id == current, Artifact.kind == "StepNotes")
            .order_by(Artifact.created_at.desc())
            .limit(1)
        ).first()
        nxt = StepNotes.model_validate(notes.body) if notes else None
        if nxt is None or not nxt.from_run:
            break
        regenerated = BY_KEY[nxt.step].step if nxt.step in BY_KEY else None
        current = uuid.UUID(nxt.from_run)
    return list(reversed(chain))


def step_views(db: Session, run_id: uuid.UUID) -> list[StepView]:
    """The run's own steps (not per-picture work items), each with its AI calls and cost so far.

    A step run more than once (Gate 1 changes re-plan the posts) shows its latest run. After a
    regenerate, the steps before the regenerated one come from the run it was regenerated from.
    """
    rows: list[StepRun] = []
    for rid, regenerated in run_chain(db, run_id):
        keep = STEP_ORDER[: STEP_ORDER.index(regenerated)] if regenerated in STEP_ORDER else None
        rows += [
            r
            for r in db.scalars(
                select(StepRun)
                .where(StepRun.run_id == rid, StepRun.work_item_id.is_(None))
                .order_by(StepRun.created_at)
            )
            if keep is None or r.step in keep
        ]
    run_ids = {r.run_id for r in rows} | {run_id}
    usage = {
        sid: (int(n), int(cost))
        for sid, n, cost in db.execute(
            select(
                UsageEvent.step_run_id,
                func.count().filter(UsageEvent.unit_type == "tokens"),  # AI calls, not searches
                func.coalesce(func.sum(UsageEvent.cost_usd_micros), 0),
            )
            .where(UsageEvent.run_id.in_(run_ids))
            .group_by(UsageEvent.step_run_id)
        )
    }
    latest: dict[str, StepView] = {}
    for r in rows:
        p = r.progress or {}
        calls, cost = usage.get(r.id, (0, 0))
        latest.pop(r.step, None)  # keep the order of the latest run
        latest[r.step] = StepView(
            step=r.step,
            status=r.status,
            started_at=r.started_at,
            finished_at=r.finished_at,
            done=int(p.get("done", 0)),
            total=int(p.get("total", 0)),
            note=_now_doing(r.status, p),
            items=[str(i) for i in p.get("items", [])],
            ai_calls=calls,
            cost_usd=round(cost / 1e6, 4),
            attempt=r.attempt,
            log=_log_lines(p),
        )
    return list(latest.values())


def _now_doing(status: str, p: dict[str, object]) -> str:
    """The step's own note, or, while it runs, which AI model it is waiting on and why (ADR-0067)."""
    note = str(p.get("note", ""))
    ai = p.get("ai")
    if status == "running" and isinstance(ai, dict) and ai.get("title"):
        doing = f"{ai['title']}: {ai.get('note') or 'waiting for the answer'}"
        return f"{note} · {doing}" if note else doing
    return note


def _log_lines(p: dict[str, object]) -> list[StepLogLine]:
    raw = p.get("log")
    if not isinstance(raw, list):
        return []
    out: list[StepLogLine] = []
    for x in raw:
        if isinstance(x, dict):
            try:
                out.append(StepLogLine.model_validate(x))
            except ValueError:
                continue
    return out


def item_step_views(db: Session, work_item_id: uuid.UUID) -> list[StepView]:
    """ADR-0067: one picture's own steps (prepare or generate, checks, fixes), latest attempt of each."""
    rows = list(
        db.scalars(select(StepRun).where(StepRun.work_item_id == work_item_id).order_by(StepRun.created_at))
    )
    usage = {
        sid: (int(n), int(cost))
        for sid, n, cost in db.execute(
            select(
                UsageEvent.step_run_id,
                func.count().filter(UsageEvent.unit_type == "tokens"),
                func.coalesce(func.sum(UsageEvent.cost_usd_micros), 0),
            )
            .where(UsageEvent.step_run_id.in_([r.id for r in rows]))
            .group_by(UsageEvent.step_run_id)
        )
    }
    latest: dict[str, StepView] = {}
    for r in rows:
        p = r.progress or {}
        calls, cost = usage.get(r.id, (0, 0))
        prev = latest.pop(r.step, None)
        latest[r.step] = StepView(
            step=r.step,
            status=r.status,
            started_at=r.started_at,
            finished_at=r.finished_at,
            done=int(p.get("done", 0)),
            total=int(p.get("total", 0)),
            note=str(p.get("note", ""))
            or ((readable_error((r.error or {}).get("message")) or "") if r.error else ""),
            items=[str(i) for i in p.get("items", [])],
            attempt=r.attempt,
            log=_log_lines(p),
            ai_calls=calls + (prev.ai_calls if prev else 0),
            cost_usd=round(cost / 1e6 + (prev.cost_usd if prev else 0.0), 4),  # every attempt's spend
        )
    return list(latest.values())


def languages_wanted(db: Session, c: Campaign, ws: Workspace) -> list[str]:
    """ADR-0041: the brief's other languages, then the client's usual ones (English is the source)."""
    from athena.schemas.brief import Brief

    brief_art = db.get(Artifact, c.brief_artifact_id) if c.brief_artifact_id else None
    asked = Brief.model_validate(brief_art.body).languages if brief_art else []
    out: list[str] = []
    for lang in [*asked, *(ws.languages or [])]:
        if lang != "en" and lang not in out:
            out.append(lang)
    return out


def plan_view(db: Session, c: Campaign, ws: Workspace) -> PlanView | None:
    if c.run_id is None:
        return None
    run = db.get(PipelineRun, c.run_id)
    if run is None:
        return None
    req_art = _latest(db, run.id, "PlanRequest")
    req = PlanRequest.model_validate(req_art.body) if req_art else None
    cost = db.scalar(
        select(func.coalesce(func.sum(UsageEvent.cost_usd_micros), 0)).where(UsageEvent.run_id == run.id)
    )
    error = None
    if run.state == "failed":
        failed = db.scalars(
            select(StepRun)
            .where(StepRun.run_id == run.id, StepRun.status == "failed")
            .order_by(StepRun.finished_at.desc())
        ).first()
        error = (failed.error or {}).get("message") if failed else "The plan stopped."

    def body(kind: str) -> dict[str, object] | None:
        a = _latest(db, run.id, kind)
        return dict(a.body) if a else None

    directions = body("CreativeDirections")
    pick = body("StrategyPick")
    strategy = body("CampaignStrategy")
    calendar = body("ContentCalendar")
    concepts = latest_concepts(
        list(
            db.scalars(
                select(Artifact)
                .where(Artifact.run_id == run.id, Artifact.kind == "Concept")
                .order_by(Artifact.created_at)
            )
        )
    )
    copies: dict[str, PostCopy] = {}
    for a in db.scalars(
        select(Artifact)
        .where(Artifact.run_id == run.id, Artifact.kind == "PostCopy")
        .order_by(Artifact.created_at)
    ):
        p = PostCopy.model_validate(a.body)
        copies[p.concept_id] = p
    adapted: dict[str, list[LocalisedCopy]] = {}
    latest_adapted: dict[tuple[str, str], LocalisedCopy] = {}
    for a in db.scalars(
        select(Artifact)
        .where(Artifact.run_id == run.id, Artifact.kind == "LocalisedCopy")
        .order_by(Artifact.created_at)
    ):
        lc = LocalisedCopy.model_validate(a.body)
        latest_adapted[(lc.concept_id, lc.language)] = lc
    for (cid, _lang), lc in sorted(latest_adapted.items()):
        adapted.setdefault(cid, []).append(lc)
    photo_ids = {f.photo_id for c2 in concepts for f in c2.frames if f.photo_id}
    urls: dict[str, str] = {}
    if photo_ids:
        for u in db.scalars(select(Upload).where(Upload.id.in_([uuid.UUID(i) for i in photo_ids]))):
            urls[str(u.id)] = get_store().signed_url(blob_key(ws.tenant_id, u.blob_sha256.hex()), seconds=900)
    decision_rows = list(
        db.scalars(
            select(Artifact)
            .where(Artifact.run_id == run.id, Artifact.kind == "GateDecision")
            .order_by(Artifact.created_at)
        )
    )
    gate1, gate2 = latest_decisions(decision_rows, 1), latest_decisions(decision_rows, 2)
    client1, client2 = (
        latest_decisions(decision_rows, 1, "client"),
        latest_decisions(decision_rows, 2, "client"),
    )
    asked: dict[str, int] = {}
    for a in decision_rows:
        if a.body.get("action") == "request_changes":
            asked[str(a.body.get("concept_id"))] = asked.get(str(a.body.get("concept_id")), 0) + 1
    items = _items(db, run.id, ws)
    from athena.api.routes_reels import reels_for

    reels_by_concept: dict[str, list[ReelInfo]] = {}  # ADR-0038: reels cut from a concept's frames
    for reel in reels_for(db, run, ws):
        if reel.concept_id:
            reels_by_concept.setdefault(reel.concept_id, []).append(reel)
    sets: dict[str, list[QACheck]] = {}  # ADR-0038: the latest English set checks per post
    for a in db.scalars(
        select(Artifact)
        .where(Artifact.run_id == run.id, Artifact.kind == "AssetSet")
        .order_by(Artifact.created_at)
    ):
        s = AssetSet.model_validate(a.body)
        if s.concept_id and s.language == "en":
            sets[s.concept_id] = s.continuity
    from athena.competitors import close_matches, close_pictures, latest_posts

    rivals = latest_posts(db, ws.id)

    def texts(c2: Concept) -> list[str]:
        pc = copies.get(c2.id)
        return [
            c2.hook,
            *(f.headline for f in c2.frames),
            *((p.caption for p in pc.placements) if pc else ()),
        ]

    def by_rule(c2: Concept) -> bool:
        if any(f.media == "film" for f in c2.frames):
            return False  # ADR-0061: the client films this one; nothing to cut from pictures
        return reel_suggested(
            len(c2.frames),
            {
                c2.channel,
                *PLACEMENTS.get(c2.channel, []),
                *(p.placement for p in (copies[c2.id].placements if c2.id in copies else [])),
            },
            scheduling_config().video_placements,
            planning_config().video_channels,
        )

    views = [
        ConceptView(
            concept=c2,
            competitor_matches=close_matches(texts(c2), rivals),
            picture_matches=close_pictures(
                [i.image_hash for i in items.get(c2.id, []) if i.image_hash], rivals
            ),
            copy=copies.get(c2.id),
            translations=adapted.get(c2.id, []),
            estimate_usd=concept_estimate_usd(c2),
            photo_urls={i: urls[i] for i in (f.photo_id for f in c2.frames) if i and i in urls},
            gate1=gate1[c2.id].action if c2.id in gate1 else None,
            gate2=gate2[c2.id].action if c2.id in gate2 else None,
            reasons=list((gate2.get(c2.id) or gate1.get(c2.id)).reasons)  # type: ignore[union-attr]
            if (gate2.get(c2.id) or gate1.get(c2.id))
            else [],
            client1=client1[c2.id].action if c2.id in client1 else None,
            client2=client2[c2.id].action if c2.id in client2 else None,
            client_quote=(client2.get(c2.id) or client1.get(c2.id)).quote  # type: ignore[union-attr]
            if (client2.get(c2.id) or client1.get(c2.id))
            else None,
            changes_requested=asked.get(c2.id, 0),
            items=items.get(c2.id, []),
            continuity=sets.get(c2.id, []),
            reels=reels_by_concept.get(c2.id, []),
            reel_suggested=c2.reel or by_rule(c2),
            reel_source="planner" if c2.reel else ("rule" if by_rule(c2) else None),
        )
        for c2 in concepts
    ]
    export = _latest(db, run.id, "ExportPackage")
    research = _latest(db, run.id, "ResearchBrief")
    alignment = _latest(db, run.id, "StrategyAlignment")
    evidence = _latest(db, run.id, "CompetitorEvidence")
    stale, edited = _stale_after_edits(db, run.id)
    pkg = ExportPackage.model_validate(export.body) if export else None
    scheduled = [
        ScheduledPost.model_validate(a.body)
        for a in db.scalars(
            select(Artifact).where(Artifact.run_id == run.id, Artifact.kind == "ScheduledPost")
        )
    ]
    return PlanView(
        run_id=str(run.id),
        state=run.state,
        created_at=run.created_at,
        start=req.start if req else "",
        end=req.end if req else "",
        cost_usd=round(int(cost or 0) / 1e6, 4),
        error=error,
        directions=CreativeDirections.model_validate(directions) if directions else None,
        pick=StrategyPick.model_validate(pick) if pick else None,
        strategy=CampaignStrategy.model_validate(strategy) if strategy else None,
        calendar=ContentCalendar.model_validate(calendar) if calendar else None,
        concepts=views,
        estimate_usd=round(sum(v.estimate_usd for v in views), 2),
        export_url=get_store().signed_url(
            blob_key(ws.tenant_id, pkg.blob_sha256), seconds=900, filename=pkg.filename
        )
        if pkg
        else None,
        export_files=len(pkg.files) if pkg else 0,
        regulated=register_for(db, ws.id, offer=None, mandatory=[]).regulated,
        research=ResearchBrief.model_validate(research.body) if research else None,
        alignment=StrategyAlignment.model_validate(alignment.body) if alignment else None,
        competitors=CompetitorEvidence.model_validate(evidence.body) if evidence else None,
        schedule_channels=sorted({p.channel for p in scheduled}),
        hootsuite_channels=sorted({p.channel for p in scheduled if hootsuite_takes(p)}),
        client_review=review_depth(c, ws),
        steps=step_views(db, run.id),
        rerun=rerun_options(db, run),
        out_of_date=stale,
        edited=edited,
        regenerated=StepNotes.model_validate(notes.body)
        if (notes := _latest(db, run.id, "StepNotes"))
        else None,
        languages_wanted=languages_wanted(db, c, ws),
        localise_usd=LOCALISE_ESTIMATE_USD_MICROS / 1_000_000,
        round_allowance=ws.round_allowance,
        rounds=[
            RoundView(
                number=r.number,
                concept_ids=r.concept_ids,
                outcome=r.outcome,
                status=r.status,
                within_allowance=r.number <= ws.round_allowance,
                opened_by=r.opened_by,
                opened_at=r.opened_at,
                closed_at=r.closed_at,
                feedback=r.feedback,
            )
            for r in db.scalars(
                select(RevisionRound).where(RevisionRound.campaign_id == c.id).order_by(RevisionRound.number)
            )
        ],
    )


def _items(db: Session, run_id: uuid.UUID, ws: Workspace) -> dict[str, list[ConceptItem]]:
    """The made pictures of each concept, by frame and ratio, with their checks."""
    out: dict[str, list[ConceptItem]] = {}
    stale = impact.analyse(db, ws, run_id).by_item()
    from athena.api.routes_video import clips_for

    clips = clips_for(db, run_id, ws.tenant_id)
    reqs = [
        PostRequest.model_validate(a.body)
        for a in db.scalars(
            select(Artifact)
            .where(Artifact.run_id == run_id, Artifact.kind == "PostRequest")
            .order_by(Artifact.created_at)
        )
    ]
    for r in current_requests(reqs):
        if not r.concept_id:
            continue
        wid = uuid.UUID(r.work_item_id)
        wi = db.get(WorkItem, wid)
        item = ConceptItem(
            id=r.work_item_id,
            ratio=r.ratio,
            frame_index=r.frame_index,
            state=wi.state if wi else "missing",
            version=r.version,
            previous_id=r.supersedes,
            language=r.language,
            funding_source=r.funding_source,
            out_of_date=stale.get(r.work_item_id, []),
            videos=clips.get(r.work_item_id, []),
            can_regenerate=r.source in ("generate", "edit")
            and bool(wi and wi.state in ("ready", "needs_attention", "blocked", "failed")),
        )
        if item.can_regenerate:
            item.regenerate_usd = round(_regenerate_usd(db), 2)
        item.previous_url, item.change = previous_picture(db, ws, r)
        asset = _item_latest(db, wid, "Asset")
        if asset is not None:
            item.url = get_store().signed_url(
                blob_key(ws.tenant_id, str(asset.body["blob_sha256"])), seconds=900
            )
            item.image_hash = asset.body.get("image_hash")  # type: ignore[assignment]
        qa = _item_latest(db, wid, "QAReport")
        if qa is not None:
            item.qa_passed = bool(qa.body.get("passed"))
        if wi is not None and wi.state in ("needs_attention", "blocked"):
            failed = db.scalars(
                select(StepRun)
                .where(StepRun.work_item_id == wid, StepRun.status == "failed")
                .order_by(StepRun.finished_at.desc())
            ).first()
            if failed is not None:
                item.error = readable_error((failed.error or {}).get("message"))
        out.setdefault(r.concept_id, []).append(item)
    for v in out.values():
        v.sort(key=lambda i: (i.language != "en", i.language, i.ratio, i.frame_index))
    return out


def previous_picture(db: Session, ws: Workspace, req: PostRequest) -> tuple[str | None, str | None]:
    """ADR-0054: the replaced version's picture (signed) and what this version changed, to compare."""
    if not req.supersedes:
        return None, None
    note = req.edit_instruction.strip() or req.change_note.strip() or "made again"
    change = note[:1].upper() + note[1:]
    try:
        asset = _item_latest(db, uuid.UUID(req.supersedes), "Asset")
    except ValueError:
        asset = None
    if asset is None:
        return None, change
    url = get_store().signed_url(blob_key(ws.tenant_id, str(asset.body["blob_sha256"])), seconds=900)
    return url, change


def _item_latest(db: Session, item_id: uuid.UUID, kind: str) -> Artifact | None:
    return db.scalars(
        select(Artifact)
        .join(Provenance, Provenance.artifact_id == Artifact.artifact_id)
        .join(StepRun, StepRun.id == Provenance.step_run_id)
        .where(StepRun.work_item_id == item_id, Artifact.kind == kind)
        .order_by(Artifact.created_at.desc())
        .limit(1)
    ).first()


def _regenerate_usd(db: Session) -> float:
    from athena.api.routes_assets import _edit_cost_usd  # pyright: ignore[reportPrivateUsage]

    return _edit_cost_usd(db)
