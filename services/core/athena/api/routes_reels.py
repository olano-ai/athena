"""Multi-shot reels from the frames of one post or campaign concept (ADR-0038), on ADR-0008 video.

A person picks two or more finished frames of a carousel or story sequence, says how each moves and
sees Higgsfield's own price for every shot before anything is made (ADR-0064). Each shot is an
ordinary clip (``work_item.video``); the reel is a work item that waits for them all, then
``reel.assemble`` joins them in the backend with ffmpeg (``athena.reels``). Shots go through the
same consent check, budget checks and metering as any clip. Reels are silent.

A standalone post (``/posts/{id}/reel``) and a campaign concept (``/campaigns/{id}/concepts/{id}/reel``)
share every function below: only how the run and its frames are found differs (``_Target``). A
concept's reel is offered after Gate 1 is approved for it, from frames that finished QA, and the
finished reel goes into the campaign's export package (``steps/export.py``).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena import consent, reels
from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.routes_campaigns import _campaign  # pyright: ignore[reportPrivateUsage]
from athena.api.routes_posts import _run  # pyright: ignore[reportPrivateUsage]
from athena.api.routes_video import video_available, why_stopped
from athena.artifacts import NewArtifact, write_artifact
from athena.db.tables import Artifact, AuditEvent, PipelineRun, WorkItem, Workspace
from athena.impact import latest_for_item
from athena.llm.providers import ProviderFault
from athena.metering.ledger import check_campaign, check_workspace_month, month_key
from athena.orchestration import engine
from athena.scheduling import image_url
from athena.schemas.api import ReelInfo, ReelShotInfo, StepView
from athena.schemas.production import (
    PostRequest,
    ReelAsset,
    ReelRequest,
    ReelShot,
    Transition,
    VideoAsset,
    VideoJob,
    VideoRequest,
    current_requests,
)
from athena.steps.export import latest_decisions
from athena.steps.planning import latest_concepts
from athena.steps.reel import newest_requests
from athena.storage import get_store
from athena.storage.blobs import blob_key
from athena.tools import video_gen

router = APIRouter(prefix="/api", tags=["video"])


def _enqueue(ids: Iterable[uuid.UUID]) -> None:
    from athena.orchestration.queue import enqueue_step

    enqueue_step(ids)


enqueue: Callable[[Iterable[uuid.UUID]], None] = _enqueue  # tests replace this


class ReelShotIn(BaseModel):
    item_id: str = Field(description="A finished frame of this post.")
    motion: str = Field(min_length=3, max_length=600)
    duration: int = Field(default=5, ge=3, le=15)


class ReelIn(BaseModel):
    shots: list[ReelShotIn] = Field(min_length=2, max_length=10, description="In the order they play.")
    purpose: str = Field(default="draft", pattern="^(draft|final)$")
    transition: Transition | None = None  # None: the template's, from config/reel_assembly.yaml
    # ADR-0038: end on the last shot's finished frame, held still, its words and logo sharp. Free.
    end_card: bool = False


class ReelAvailability(BaseModel):
    available: bool
    note: str
    max_shots: int
    transition: Transition


class ReelPriceShot(BaseModel):
    index: int
    duration: int
    usd: float


class ReelPrice(BaseModel):
    """Higgsfield's own price for each shot (ADR-0064); nothing was spent asking. Joining is free."""

    label: str
    shots: list[ReelPriceShot]
    total_usd: float
    priced_by: str = "Higgsfield"


@router.get("/reels", response_model=ReelAvailability)
def reel_info(db: DbSession, _: SignedIn) -> ReelAvailability:
    cfg = reels.reel_config()
    if not video_available(db):
        note = "Reels need a Higgsfield key: an admin adds it under Settings, Providers."
    elif not reels.ffmpeg_available():
        note = "Reels need ffmpeg on the server, and it is not installed."
    else:
        note = "Cut several frames of a post together as one silent reel."
    return ReelAvailability(
        available=video_available(db) and reels.ffmpeg_available(),
        note=note,
        max_shots=cfg.max_shots,
        transition=cfg.transition,
    )


@dataclass
class _Target:
    """Where a reel is made: a standalone post's run, or one concept of a campaign's run (ADR-0038)."""

    run: PipelineRun
    ws: Workspace
    concept_id: str | None = None
    campaign_id: str | None = None
    post_id: str | None = None

    def audit(self) -> dict[str, object]:
        if self.campaign_id is not None:
            return {"campaign": self.campaign_id, "concept": self.concept_id}
        return {"post": self.post_id}

    def owns(self, reel: ReelRequest) -> bool:
        return reel.concept_id == self.concept_id if self.concept_id is not None else True


def _post_target(db: Session, post_id: str) -> _Target:
    run, ws = _run(db, post_id)
    return _Target(run, ws, post_id=post_id)


def _concept_target(db: Session, campaign_id: str, concept_id: str) -> _Target:
    """A campaign concept, only after Gate 1 approved it (CLAUDE.md rule 15: a person approved it)."""
    c, ws = _campaign(db, campaign_id)
    run = db.get(PipelineRun, c.run_id) if c.run_id else None
    if run is None or c.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This campaign has no plan yet.")
    rows = list(
        db.scalars(
            select(Artifact)
            .where(Artifact.run_id == run.id, Artifact.kind == "Concept")
            .order_by(Artifact.created_at)
        )
    )
    if not any(x.id == concept_id for x in latest_concepts(rows)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such post in this plan.")
    decisions = list(
        db.scalars(
            select(Artifact)
            .where(Artifact.run_id == run.id, Artifact.kind == "GateDecision")
            .order_by(Artifact.created_at)
        )
    )
    first = latest_decisions(decisions, 1).get(concept_id)
    if run.state in ("created", "planning", "awaiting_gate_1") or first is None or first.action != "approve":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Reels are made from finished frames, after Gate 1 is approved for this post. "
            "Approve the post at Gate 1 first.",
        )
    return _Target(run, ws, concept_id=concept_id, campaign_id=campaign_id)


def _frames(
    db: Session, target: _Target, body: ReelIn
) -> list[tuple[ReelShotIn, WorkItem, PostRequest, str]]:
    """The shots' finished frames, checked: all in this post or concept, ready and through QA, one
    ratio and language, none repeated."""
    run = target.run
    requests = {
        r.work_item_id: r
        for r in current_requests(
            [
                PostRequest.model_validate(a.body)
                for a in db.scalars(
                    select(Artifact).where(Artifact.run_id == run.id, Artifact.kind == "PostRequest")
                )
            ]
        )
        if target.concept_id is None or r.concept_id == target.concept_id
    }
    seen: set[str] = set()
    out: list[tuple[ReelShotIn, WorkItem, PostRequest, str]] = []
    for n, shot in enumerate(body.shots, start=1):
        req = requests.get(shot.item_id)
        if req is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Shot {n} is not a frame of this post.")
        if shot.item_id in seen:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"Frame {req.frame_index + 1} is in the reel twice."
            )
        seen.add(shot.item_id)
        wi = db.get(WorkItem, uuid.UUID(shot.item_id))
        asset = latest_for_item(db, uuid.UUID(shot.item_id), "Asset") if wi is not None else None
        qa = latest_for_item(db, uuid.UUID(shot.item_id), "QAReport") if wi is not None else None
        failed_qa = qa is not None and qa.body.get("passed") is False
        if wi is None or wi.state != "ready" or asset is None or failed_qa:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Frame {req.frame_index + 1} is not finished yet. Reels are made from finished frames.",
            )
        out.append((shot, wi, req, str(asset.body["blob_sha256"])))
    if len({req.ratio for _, _, req, _ in out}) > 1:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Every shot must be in the same size (ratio)."
        )
    if len({req.language for _, _, req, _ in out}) > 1:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Every shot must be in the same language.")
    return out


def _bodies(
    ws: Workspace, frames: list[tuple[ReelShotIn, WorkItem, PostRequest, str]], purpose: str
) -> tuple[video_gen.VideoModel, list[dict[str, object]]]:
    cfg = video_gen.video_config()
    model = cfg.model(cfg.final if purpose == "final" else cfg.draft)
    bodies: list[dict[str, object]] = [
        video_gen.render_higgsfield(
            model,
            prompt=shot.motion,
            image_url=image_url(ws.tenant_id, sha),
            duration=shot.duration,
            ratio=req.ratio,
        )
        for shot, _wi, req, sha in frames
    ]
    return model, bodies


def _estimates(model: video_gen.VideoModel, bodies: list[dict[str, object]]) -> list[int]:
    provider = video_gen.VIDEO_PROVIDERS["higgsfield"]
    try:
        return [provider.estimate(model.endpoint, dict(b)) for b in bodies]
    except ProviderFault as exc:
        raise HTTPException(
            status.HTTP_424_FAILED_DEPENDENCY,
            f"Higgsfield could not price this reel: {exc}. Nothing was made.",
        ) from exc


def _ready_to_ask(db: Session) -> None:
    if not video_available(db):
        raise HTTPException(status.HTTP_409_CONFLICT, "Reels need a Higgsfield key (Settings, Providers).")
    if not reels.ffmpeg_available():
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Reels need ffmpeg on the server, and it is not installed."
        )


def _check_budgets(db: Session, target: _Target, micros: int, what: str) -> None:
    """The client-month budget and the agency's own cap, and for a campaign concept the campaign's budget
    (ADR-0044, ADR-0058), against the whole estimate, before anything is sent."""
    ws = target.ws
    month = check_workspace_month(db, ws.id, month_key(datetime.now(UTC)), micros)
    if not month.ok:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            month.refusal(ws.name) + f" {what} needs up to US${micros / 1e6:.2f}. No video was made.",
        )
    if target.campaign_id is not None:
        camp = check_campaign(db, ws.id, uuid.UUID(target.campaign_id), target.run.id, micros)
        if not camp.ok:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"The campaign's budget (US${(camp.budget_usd_micros or 0) / 1e6:.2f}) cannot cover this. "
                f"{what} needs up to US${micros / 1e6:.2f}. An admin can raise the campaign's budget on "
                "the Spend page. No video was made.",
            )


def _check_consent(db: Session, ws: Workspace, source_id: uuid.UUID, number: int) -> None:
    """ADR-0024: a photo of a person needs their consent before it is made into a video."""
    spec_art = latest_for_item(db, source_id, "PromptSpec")
    refs = [str(r.get("blob_sha256")) for r in (spec_art.body.get("references", []) if spec_art else [])]
    names = consent.photos_without_consent(db, ws.id, refs)
    if names:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Shot {number}: " + consent.message(names, "a video"))


@router.post("/posts/{post_id}/reel/price", response_model=ReelPrice)
def price_reel(post_id: str, body: ReelIn, db: DbSession, _: SignedIn) -> ReelPrice:
    _ready_to_ask(db)
    return _price(db, _post_target(db, post_id), body)


@router.post("/campaigns/{campaign_id}/concepts/{concept_id}/reel/price", response_model=ReelPrice)
def price_concept_reel(
    campaign_id: str, concept_id: str, body: ReelIn, db: DbSession, _: SignedIn
) -> ReelPrice:
    _ready_to_ask(db)
    return _price(db, _concept_target(db, campaign_id, concept_id), body)


def _price(db: Session, target: _Target, body: ReelIn) -> ReelPrice:
    frames = _frames(db, target, body)
    model, bodies = _bodies(target.ws, frames, body.purpose)
    micros = _estimates(model, bodies)
    return ReelPrice(
        label=model.label,
        shots=[
            ReelPriceShot(index=i, duration=int(b["duration"]), usd=round(m / 1e6, 4))  # type: ignore[call-overload]
            for i, (b, m) in enumerate(zip(bodies, micros, strict=True))
        ],
        total_usd=round(sum(micros) / 1e6, 4),
    )


@router.post("/posts/{post_id}/reel", response_model=ReelInfo, status_code=status.HTTP_202_ACCEPTED)
def make_reel(post_id: str, body: ReelIn, db: DbSession, who: SignedIn) -> ReelInfo:
    """Make every shot and join them. Priced by Higgsfield and budget-checked for the whole reel first."""
    _ready_to_ask(db)
    return _make(db, _post_target(db, post_id), body, who)


@router.post(
    "/campaigns/{campaign_id}/concepts/{concept_id}/reel",
    response_model=ReelInfo,
    status_code=status.HTTP_202_ACCEPTED,
)
def make_concept_reel(
    campaign_id: str, concept_id: str, body: ReelIn, db: DbSession, who: SignedIn
) -> ReelInfo:
    """The same reel for the finished frames of a campaign concept, after Gate 1 approved it (ADR-0038)."""
    _ready_to_ask(db)
    return _make(db, _concept_target(db, campaign_id, concept_id), body, who)


def _make(db: Session, target: _Target, body: ReelIn, who: SignedIn) -> ReelInfo:
    run, ws = target.run, target.ws
    frames = _frames(db, target, body)
    if len(frames) > reels.reel_config().max_shots:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"A reel has at most {reels.reel_config().max_shots} shots.",
        )
    for n, (_shot, source, _req, _sha) in enumerate(frames, start=1):
        _check_consent(db, ws, source.id, n)
    model, bodies = _bodies(ws, frames, body.purpose)
    total = sum(_estimates(model, bodies))
    _check_budgets(db, target, total, "The reel")
    actor = actor_label(who)
    ratio = frames[0][2].ratio
    reel_id, waiting = engine.create_work_item(db, run.id, "work_item.reel", event="wait")
    step_ids = list(waiting.all_step_run_ids())
    shots: list[ReelShot] = []
    for index, (shot, wi, req, sha) in enumerate(frames):
        clip_id, started = engine.create_work_item(db, run.id, "work_item.video")
        step_ids += started.all_step_run_ids()
        write_artifact(
            db,
            NewArtifact(
                kind="VideoRequest",
                body=VideoRequest(
                    work_item_id=str(clip_id),
                    source_item_id=str(wi.id),
                    keyframe_sha256=sha,
                    ratio=req.ratio,
                    motion=shot.motion.strip(),
                    duration=shot.duration,
                    purpose=body.purpose,  # type: ignore[arg-type]
                    funding_source="agency",  # reels run on Higgsfield's API and the agency's balance
                    concept_id=req.concept_id,
                    reel_id=str(reel_id),
                    shot_index=index,
                ).model_dump(mode="json"),
            ),
            tenant_id=ws.tenant_id,
            producer=f"staff:{actor}",
            workspace_id=ws.id,
            run_id=run.id,
        )
        shots.append(
            ReelShot(
                index=index,
                source_item_id=str(wi.id),
                video_item_id=str(clip_id),
                motion=shot.motion.strip(),
                duration=shot.duration,
            )
        )
    write_artifact(
        db,
        NewArtifact(
            kind="ReelRequest",
            body=ReelRequest(
                work_item_id=str(reel_id),
                ratio=ratio,
                shots=shots,
                transition=body.transition or reels.reel_config().transition,
                purpose=body.purpose,  # type: ignore[arg-type]
                concept_id=frames[0][2].concept_id,
                end_card_item_id=str(frames[-1][1].id) if body.end_card else None,
                end_card_sha256=frames[-1][3] if body.end_card else None,
            ).model_dump(mode="json"),
        ),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
        run_id=run.id,
    )
    db.add(
        AuditEvent(
            actor=actor,
            action="reel.make",
            target=str(reel_id),
            detail={
                **target.audit(),
                "shots": len(shots),
                "end_card": body.end_card,
                "estimate_usd": round(total / 1e6, 4),
            },
        )
    )
    db.commit()
    enqueue(step_ids)
    db.expire_all()
    return next(r for r in reels_for(db, run, ws) if r.id == str(reel_id))


# --- one shot again (ADR-0038) ---------------------------------------------------------------------


class ShotRetryPrice(BaseModel):
    """Higgsfield's own price for making one stopped shot again (ADR-0064); nothing was spent asking."""

    index: int
    duration: int
    usd: float
    label: str
    funding_source: str
    priced_by: str = "Higgsfield"


@dataclass
class _ShotAgain:
    run: PipelineRun
    ws: Workspace
    reel: ReelRequest
    shot: ReelShot
    old: VideoRequest
    source: WorkItem
    sha: str


def _reel_requests(db: Session, run: PipelineRun) -> list[Artifact]:
    return list(db.scalars(select(Artifact).where(Artifact.run_id == run.id, Artifact.kind == "ReelRequest")))


def _shot_again(db: Session, target: _Target, reel_id: str, index: int) -> _ShotAgain:
    """The stopped shot to make again, checked: the reel is open, the shot stopped, its frame is still
    finished. Anything else is refused before a cent is asked for."""
    run, ws = target.run, target.ws
    reel = next(
        (r for r in newest_requests(_reel_requests(db, run)) if r.work_item_id == reel_id and target.owns(r)),
        None,
    )
    if reel is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That reel is not part of this post.")
    shot = next((s for s in reel.shots if s.index == index), None)
    if shot is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"The reel has no shot {index + 1}.")
    reel_state = db.scalar(select(WorkItem.state).where(WorkItem.id == uuid.UUID(reel_id)))
    clip_state = db.scalar(select(WorkItem.state).where(WorkItem.id == uuid.UUID(shot.video_item_id)))
    if clip_state != "needs_attention" or reel_state not in ("waiting", "needs_attention"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Shot {index + 1} has not stopped, so there is nothing to try again. Only a shot that stopped "
            "can be made again.",
        )
    old_art = next(  # written by the route, not by a step: found by the clip it asked for
        (
            a
            for a in db.scalars(
                select(Artifact)
                .where(Artifact.run_id == run.id, Artifact.kind == "VideoRequest")
                .order_by(Artifact.created_at.desc())
            )
            if a.body.get("work_item_id") == shot.video_item_id
        ),
        None,
    )
    source = db.get(WorkItem, uuid.UUID(shot.source_item_id))
    asset = latest_for_item(db, uuid.UUID(shot.source_item_id), "Asset") if source is not None else None
    if old_art is None or source is None or source.state != "ready" or asset is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Frame {index + 1}'s picture is not finished any more, so the shot cannot be made again. "
            "Finish that frame first, then make a new reel.",
        )
    return _ShotAgain(
        run, ws, reel, shot, VideoRequest.model_validate(old_art.body), source, str(asset.body["blob_sha256"])
    )


def _shot_body(again: _ShotAgain) -> tuple[video_gen.VideoModel, dict[str, object]]:
    cfg = video_gen.video_config()
    model = cfg.model(cfg.final if again.old.purpose == "final" else cfg.draft)
    body = video_gen.render_higgsfield(
        model,
        prompt=again.shot.motion,
        image_url=image_url(again.ws.tenant_id, again.sha),
        duration=again.shot.duration,
        ratio=again.reel.ratio,
        sound=again.old.sound,
    )
    return model, body


@router.get("/posts/{post_id}/reels/{reel_id}/shots/{index}/retry/price", response_model=ShotRetryPrice)
def price_shot_again(post_id: str, reel_id: str, index: int, db: DbSession, _: SignedIn) -> ShotRetryPrice:
    """What making one stopped shot again would cost, from Higgsfield, before anything is made."""
    _ready_to_ask(db)
    return _price_again(db, _post_target(db, post_id), reel_id, index)


@router.get(
    "/campaigns/{campaign_id}/concepts/{concept_id}/reels/{reel_id}/shots/{index}/retry/price",
    response_model=ShotRetryPrice,
)
def price_concept_shot_again(
    campaign_id: str, concept_id: str, reel_id: str, index: int, db: DbSession, _: SignedIn
) -> ShotRetryPrice:
    _ready_to_ask(db)
    return _price_again(db, _concept_target(db, campaign_id, concept_id), reel_id, index)


def _price_again(db: Session, target: _Target, reel_id: str, index: int) -> ShotRetryPrice:
    again = _shot_again(db, target, reel_id, index)
    model, body = _shot_body(again)
    (micros,) = _estimates(model, [body])
    return ShotRetryPrice(
        index=index,
        duration=again.shot.duration,
        usd=round(micros / 1e6, 4),
        label=model.label,
        funding_source=again.old.funding_source,
    )


@router.post(
    "/posts/{post_id}/reels/{reel_id}/shots/{index}/retry",
    response_model=ReelInfo,
    status_code=status.HTTP_202_ACCEPTED,
)
def retry_shot(post_id: str, reel_id: str, index: int, db: DbSession, who: SignedIn) -> ReelInfo:
    """Make one stopped shot again as a new clip, keeping every other shot (ADR-0038). It is priced,
    consent-checked and budget-checked exactly as the first submission was, on the same funding source;
    the reel waits for the new clip and joins the shots when every one has settled."""
    _ready_to_ask(db)
    return _retry(db, _post_target(db, post_id), reel_id, index, who)


@router.post(
    "/campaigns/{campaign_id}/concepts/{concept_id}/reels/{reel_id}/shots/{index}/retry",
    response_model=ReelInfo,
    status_code=status.HTTP_202_ACCEPTED,
)
def retry_concept_shot(
    campaign_id: str, concept_id: str, reel_id: str, index: int, db: DbSession, who: SignedIn
) -> ReelInfo:
    _ready_to_ask(db)
    return _retry(db, _concept_target(db, campaign_id, concept_id), reel_id, index, who)


def _retry(db: Session, target: _Target, reel_id: str, index: int, who: SignedIn) -> ReelInfo:
    again = _shot_again(db, target, reel_id, index)
    _check_consent(db, again.ws, again.source.id, index + 1)
    model, body = _shot_body(again)
    (estimate,) = _estimates(model, [body])
    _check_budgets(db, target, estimate, "The shot")
    actor = actor_label(who)
    run, ws, shot = again.run, again.ws, again.shot
    clip_id, started = engine.create_work_item(db, run.id, "work_item.video")
    step_ids = list(started.all_step_run_ids())
    new_request = again.old.model_copy(update={"work_item_id": str(clip_id), "keyframe_sha256": again.sha})
    write_artifact(
        db,
        NewArtifact(kind="VideoRequest", body=new_request.model_dump(mode="json")),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
        run_id=run.id,
    )
    new_shot = shot.model_copy(update={"video_item_id": str(clip_id)})
    new_reel = again.reel.model_copy(
        update={
            "version": again.reel.version + 1,
            "shots": [new_shot if s.index == index else s for s in again.reel.shots],
        }
    )
    write_artifact(
        db,
        NewArtifact(kind="ReelRequest", body=new_reel.model_dump(mode="json")),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
        run_id=run.id,
    )
    reel_uuid = uuid.UUID(reel_id)
    if db.scalar(select(WorkItem.state).where(WorkItem.id == reel_uuid)) == "needs_attention":
        step_ids += engine.apply_item_event(db, reel_uuid, "resume").all_step_run_ids()
    db.add(
        AuditEvent(
            actor=actor,
            action="reel.retry_shot",
            target=reel_id,
            detail={
                **target.audit(),
                "shot": index + 1,
                "replaces": shot.video_item_id,
                "clip": str(clip_id),
                "estimate_usd": round(estimate / 1e6, 4),
            },
        )
    )
    db.commit()
    enqueue(step_ids)
    db.expire_all()
    return next(r for r in reels_for(db, run, ws) if r.id == reel_id)


# --- how a reel looks to the page ---------------------------------------------------------------

_SHOT_STATUS = {
    "created": "queued",
    "animating": "running",
    "rendering": "running",
    "storing": "running",
    "ready": "succeeded",
    "needs_attention": "failed",
    "cancelled": "cancelled",
}


def _keyframe(db: Session, run_id: uuid.UUID, clip_id: str) -> str | None:
    """The picture a shot's clip was made from: its finished clip's keyframe, else its request's."""
    done = latest_for_item(db, uuid.UUID(clip_id), "VideoAsset")
    if done is not None:
        return str(done.body["keyframe_sha256"])
    asked = db.scalars(
        select(Artifact)
        .where(
            Artifact.run_id == run_id,
            Artifact.kind == "VideoRequest",
            Artifact.body["work_item_id"].astext == clip_id,
        )
        .order_by(Artifact.created_at.desc())
        .limit(1)
    ).first()
    return str(asked.body["keyframe_sha256"]) if asked is not None else None


def frame_changed(db: Session, run_id: uuid.UUID, shot: ReelShot) -> str | None:
    """Why a shot no longer matches its frame, or None (ADR-0038). A frame that was regenerated,
    edited or re-laid out after the shot was made has a new finished picture; the shot keeps the old
    one, so the reel is marked out of date. Nothing is remade without a person (ADR-0031)."""
    used = _keyframe(db, run_id, shot.video_item_id)
    if used is None:
        return None
    source = uuid.UUID(shot.source_item_id)
    wi = db.get(WorkItem, source)
    asset = latest_for_item(db, source, "Asset")
    if wi is None or wi.state == "cancelled":
        return f"Shot {shot.index + 1}: its frame was removed after the shot was made."
    if asset is not None and str(asset.body["blob_sha256"]) != used:
        return f"Shot {shot.index + 1}: its frame has changed since the shot was made."
    return None


def _shot_step(db: Session, shot: ReelShot, reel_open: bool = False) -> tuple[ReelShotInfo, StepView]:
    vid = uuid.UUID(shot.video_item_id)
    wi = db.get(WorkItem, vid)
    state = wi.state if wi else "missing"
    error = why_stopped(db, vid) if state == "needs_attention" else None
    job_art = latest_for_item(db, vid, "VideoJob")
    job = VideoJob.model_validate(job_art.body) if job_art else None
    done_art = latest_for_item(db, vid, "VideoAsset")
    done = VideoAsset.model_validate(done_art.body) if done_art else None
    note = {
        "animating": "Asking Higgsfield for the price and starting the clip.",
        "rendering": "Higgsfield is making the clip: a few minutes, no need to wait here.",
        "storing": "Saving the clip.",
    }.get(state, error or "")
    step = StepView(
        step=f"shot.{shot.index}",
        status=_SHOT_STATUS.get(state, "queued"),
        started_at=job.submitted_at if job else None,
        finished_at=wi.updated_at if wi is not None and state in ("ready", "needs_attention") else None,
        note=note,
        cost_usd=done.cost_usd if done else (round(job.cost_usd_micros / 1e6, 4) if job else 0.0),
    )
    info = ReelShotInfo(
        index=shot.index,
        source_item_id=shot.source_item_id,
        clip_id=shot.video_item_id,
        state=state,
        duration=done.duration if done else shot.duration,
        motion=shot.motion,
        error=error,
        can_retry=reel_open and state == "needs_attention",
    )
    return info, step


def reels_for(db: Session, run: PipelineRun, ws: Workspace) -> list[ReelInfo]:
    """The reels made from a post's frames, oldest first, with each shot and the join as steps."""
    from athena.api.plan_view import item_step_views

    out: list[ReelInfo] = []
    firsts: dict[str, datetime] = {}  # a reel keeps its place by when it was first asked for
    for art in db.scalars(
        select(Artifact)
        .where(Artifact.run_id == run.id, Artifact.kind == "ReelRequest")
        .order_by(Artifact.created_at)
    ):
        firsts.setdefault(str(art.body["work_item_id"]), art.created_at)
    for req in sorted(newest_requests(_reel_requests(db, run)), key=lambda r: firsts[r.work_item_id]):
        reel_id = uuid.UUID(req.work_item_id)
        wi = db.get(WorkItem, reel_id)
        reel_open = wi is not None and wi.state in ("waiting", "needs_attention")
        pairs = [_shot_step(db, s, reel_open) for s in sorted(req.shots, key=lambda s: s.index)]
        steps = [step for _info, step in pairs]
        steps += [s for s in item_step_views(db, reel_id) if s.step == "reel.assemble"]
        info = ReelInfo(
            id=req.work_item_id,
            concept_id=req.concept_id,
            state=wi.state if wi else "missing",
            ratio=req.ratio,
            transition=req.transition,
            shots=[i for i, _ in pairs],
            steps=steps,
            end_card=bool(req.end_card_sha256),
        )
        if req.end_card_item_id and req.end_card_sha256:
            card = latest_for_item(db, uuid.UUID(req.end_card_item_id), "Asset")
            if card is not None and str(card.body["blob_sha256"]) != req.end_card_sha256:
                info.out_of_date.append("The end card: its frame has changed since the reel was asked for.")
        for shot, (shot_info, _step) in zip(sorted(req.shots, key=lambda s: s.index), pairs, strict=True):
            why = frame_changed(db, run.id, shot)
            if why is not None:
                shot_info.out_of_date = True
                info.out_of_date.append(why)
        done = latest_for_item(db, reel_id, "ReelAsset")
        if done is not None:
            asset = ReelAsset.model_validate(done.body)
            info.url = get_store().signed_url(blob_key(ws.tenant_id, asset.blob_sha256), seconds=900)
            info.duration, info.cost_usd, info.checks = asset.duration, asset.cost_usd, asset.checks
        if info.state == "needs_attention":
            failed = [s for s in item_step_views(db, reel_id) if s.step == "reel.assemble" and s.note]
            info.error = failed[-1].note if failed else "The reel could not be put together."
        out.append(info)
    return out
