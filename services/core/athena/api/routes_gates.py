"""Gates on a planned campaign (ADR-0016, ADR-0042, ADR-0039, ADR-0043, ADR-0044).

Gate 1, per concept: approve, reject, edit (a new Concept and PostCopy version, re-linted, free) or
request changes (one T2 call, at most three per concept). Approving the gate checks the client-month
budget against what the approved concepts may cost, then creates one work item per frame per ratio
in the same transaction. Gate 2, per post: approve or reject; exporting packages the approved posts.
This is the internal stage; the client stage needs named accounts (ADR-0045).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.llm_help import with_llm
from athena.api.plan_view import concept_estimate_usd
from athena.api.routes_campaigns import _campaign, _detail  # pyright: ignore[reportPrivateUsage]
from athena.artifacts import NewArtifact, write_artifact
from athena.copywriting.claims import ClaimsRegister, check_claims, register_for
from athena.copywriting.lint import lint_copy
from athena.copywriting.localise import ESTIMATE_USD_MICROS as LOCALISE_ESTIMATE_USD_MICROS
from athena.db.tables import Artifact, AuditEvent, Campaign, PipelineRun, RevisionRound, Upload, Workspace
from athena.llm import call_structured, quote_untrusted
from athena.metering.ledger import check_campaign, check_workspace_month, month_key, set_budget
from athena.orchestration import engine
from athena.prompts.registry import get_prompt
from athena.schemas.api import CampaignDetail
from athena.schemas.planning import (
    CampaignStrategy,
    Concept,
    ConceptDraft,
    ContentCalendar,
    FeedbackReading,
    GateAction,
    GateDecision,
    LocalisedCopy,
    PlacementCopy,
    PostCopy,
    RejectReason,
    Stage,
    StrategyAlignment,
)
from athena.schemas.planning import (
    DecisionChannel as Channel,
)
from athena.schemas.production import PostRequest, TextLayers, current_requests
from athena.steps.export import cleared, latest_decisions, needs_client, review_depth
from athena.steps.planning import check_concept, latest_concepts, planning_config, write_copy

router = APIRouter(prefix="/api", tags=["gates"])
MAX_CHANGE_REQUESTS = 3
REVISE_ESTIMATE_USD_MICROS = 60_000


def _enqueue(ids: Iterable[uuid.UUID]) -> None:
    from athena.orchestration.queue import enqueue_step

    enqueue_step(ids)


enqueue: Callable[[Iterable[uuid.UUID]], None] = _enqueue  # tests replace this


class FrameEdit(BaseModel):
    headline: str = Field(min_length=1, max_length=90)
    subline: str = Field(default="", max_length=160)


RoundOutcome = Literal["include", "billable", "admin", "decline"]


class DecisionIn(BaseModel):
    action: GateAction
    stage: Stage = "internal"
    channel: Channel = "app"
    quote: str = Field(default="", max_length=2000)
    round_outcome: RoundOutcome | None = None  # when a client change opens a round beyond the allowance
    comment: str = Field(default="", max_length=2000)
    hook: str | None = Field(default=None, max_length=120)
    frames: list[FrameEdit] | None = Field(default=None, max_length=5)
    captions: dict[str, str] | None = None  # placement → caption
    reasons: list[RejectReason] = Field(default_factory=list[RejectReason], max_length=4)


class FeedbackIn(BaseModel):
    """Client feedback from outside the app: pasted text and/or uploaded files (ADR-0054)."""

    text: str = Field(default="", max_length=60_000)
    file_ids: list[str] = Field(default_factory=list[str], max_length=10)


class FeedbackDecision(BaseModel):
    concept_id: str
    decision: Literal["approve", "request_changes", "reject"]
    quote: str = Field(default="", max_length=2000)
    comment: str = Field(default="", max_length=2000)


class FeedbackConfirm(BaseModel):
    channel: Channel = "email"
    items: list[FeedbackDecision] = Field(min_length=1, max_length=40)
    round_outcome: RoundOutcome | None = None
    file_ids: list[str] = Field(default_factory=list[str], max_length=10)  # the files it came in, kept


def feedback_files(db: Session, ws: Workspace, file_ids: list[str]) -> list[Upload]:
    """The client's own files a piece of feedback came in (ADR-0054); anything else is a 404."""
    out: list[Upload] = []
    for fid in file_ids:
        try:
            u = db.get(Upload, uuid.UUID(fid))
        except ValueError:
            u = None
        if u is None or u.workspace_id != ws.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "A feedback file was not found for this client.")
        out.append(u)
    return out


FEEDBACK_ESTIMATE_USD_MICROS = 60_000


def open_round(
    db: Session,
    c: Campaign,
    ws: Workspace,
    concept_ids: list[str],
    feedback: list[dict[str, object]],
    by: str,
    outcome: str | None,
) -> RevisionRound:
    """Add client change requests to the open round, or open the next one (ADR-0054). Beyond the
    allowance a round needs an outcome; the client's default is used when staff give none."""
    current = db.scalars(
        select(RevisionRound)
        .where(RevisionRound.campaign_id == c.id, RevisionRound.status == "open")
        .order_by(RevisionRound.number.desc())
    ).first()
    if current is None:
        number = (
            db.scalar(select(func.max(RevisionRound.number)).where(RevisionRound.campaign_id == c.id)) or 0
        ) + 1
        within = number <= ws.round_allowance
        current = RevisionRound(
            campaign_id=c.id,
            number=number,
            concept_ids=[],
            feedback=[],
            outcome="within" if within else (outcome or ws.round_outcome),
            status="open",
            opened_by=by,
        )
        db.add(current)
    current.concept_ids = list(dict.fromkeys([*current.concept_ids, *concept_ids]))
    current.feedback = [*current.feedback, *feedback]
    db.flush()
    return current


def _client_decision(
    db: Session,
    c: Campaign,
    ws: Workspace,
    run: PipelineRun,
    gate: int,
    body: FeedbackDecision,
    *,
    channel: str,
    actor: str,
    outcome: str | None,
    files: list[Upload] | None = None,
) -> None:
    """Record one client decision; a change request opens a round and sends the post back inside."""
    files = files or []
    action = body.decision
    internal = latest_decisions(_rows(db, run.id, "GateDecision"), gate)
    if internal.get(body.concept_id) is None or internal[body.concept_id].action != "approve":
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The client only decides on posts the team has approved (ADR-0042)."
        )
    rnd = None
    if action == "request_changes":
        rnd = open_round(
            db,
            c,
            ws,
            [body.concept_id],
            [
                {
                    "concept_id": body.concept_id,
                    "quote": body.quote,
                    "comment": body.comment,
                    "channel": channel,
                    "files": [{"id": str(u.id), "filename": u.filename} for u in files],
                }
            ],
            actor,
            outcome,
        )
        # The post goes back to the team: its internal approval no longer stands.
        back = GateDecision(gate=gate, concept_id=body.concept_id, action="request_changes", by=actor,  # type: ignore[arg-type]
                            comment=f"Client asked: {body.comment or body.quote}"[:2000])  # fmt: skip
        _write(db, ws, run, "GateDecision", back.model_dump(mode="json"), actor)
    d = GateDecision(
        gate=gate,  # type: ignore[arg-type]
        concept_id=body.concept_id,
        action=action,  # type: ignore[arg-type]
        stage="client",
        channel=channel,  # type: ignore[arg-type]
        quote=body.quote,
        comment=body.comment,
        by=f"client via {channel} (recorded by {actor})",
        round=rnd.number if rnd else None,
        source_files=[str(u.id) for u in files],
    )
    _write(db, ws, run, "GateDecision", d.model_dump(mode="json"), actor)


def _run(db: Session, c: Campaign, state: str | tuple[str, ...]) -> PipelineRun:
    run = db.get(PipelineRun, c.run_id) if c.run_id else None
    states = (state,) if isinstance(state, str) else state
    if run is None or run.state not in states:
        raise HTTPException(status.HTTP_409_CONFLICT, "The campaign is not at that step.")
    return run


def _rows(db: Session, run_id: uuid.UUID, kind: str) -> list[Artifact]:
    return list(
        db.scalars(
            select(Artifact)
            .where(Artifact.run_id == run_id, Artifact.kind == kind)
            .order_by(Artifact.created_at)
        )
    )


def _write(
    db: Session, ws: Workspace, run: PipelineRun, kind: str, body: dict[str, object], actor: str
) -> None:
    write_artifact(
        db,
        NewArtifact(kind=kind, body=body),
        tenant_id=ws.tenant_id,
        producer=actor if actor.startswith("auto:") else f"staff:{actor}",
        workspace_id=ws.id,
        run_id=run.id,
    )


def _claims(db: Session, ws: Workspace, strategy: CampaignStrategy) -> ClaimsRegister:
    return register_for(db, ws.id, offer=strategy.offer, mandatory=strategy.mandatory)


def _find(db: Session, run: PipelineRun, concept_id: str) -> Concept:
    found = next((c for c in latest_concepts(_rows(db, run.id, "Concept")) if c.id == concept_id), None)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such post in this plan.")
    return found


@router.post("/campaigns/{campaign_id}/concepts/{concept_id}/decision", response_model=CampaignDetail)
def decide(
    campaign_id: str, concept_id: str, body: DecisionIn, db: DbSession, who: SignedIn
) -> CampaignDetail:
    c, ws = _campaign(db, campaign_id)
    run = _run(db, c, ("awaiting_gate_1", "awaiting_gate_2"))
    gate = 1 if run.state == "awaiting_gate_1" else 2
    concept = _find(db, run, concept_id)
    actor = actor_label(who)
    if body.stage == "client":
        if body.action == "edit":
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Clients approve, reject or ask for changes."
            )
        if not needs_client(review_depth(c, ws), gate):
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"{ws.name} does not review Gate {gate} (client settings)."
            )
        if body.action not in ("approve", "reject", "request_changes"):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Clients approve, reject or ask for changes."
            )
        item = FeedbackDecision(
            concept_id=concept.id,
            decision=body.action,  # type: ignore[arg-type]
            quote=body.quote,
            comment=body.comment,
        )
        _client_decision(
            db, c, ws, run, gate, item, channel=body.channel, actor=actor, outcome=body.round_outcome
        )
        db.add(
            AuditEvent(
                actor=actor,
                action=f"gate{gate}.client.{body.action}",
                target=concept.id,
                detail={"channel": body.channel},
            )
        )
        db.commit()
        return _detail(db, c, ws)
    strategy = CampaignStrategy.model_validate(_rows(db, run.id, "CampaignStrategy")[-1].body)
    copies = {
        PostCopy.model_validate(a.body).concept_id: PostCopy.model_validate(a.body)
        for a in _rows(db, run.id, "PostCopy")
    }
    if body.action in ("edit", "request_changes") and gate == 2:
        raise HTTPException(status.HTTP_409_CONFLICT, "At Gate 2, approve or reject; edits belong to Gate 1.")
    if body.action == "edit":
        updated = concept.model_copy(deep=True)
        if body.hook:
            updated.hook = body.hook
        for f, e in zip(updated.frames, body.frames or [], strict=False):
            f.headline, f.subline = e.headline, e.subline
        _write(db, ws, run, "Concept", updated.model_dump(mode="json"), actor)
        if body.captions and concept.id in copies:
            old = copies[concept.id]
            edited = [
                PlacementCopy(**{**p.model_dump(), "caption": body.captions.get(p.placement, p.caption)})
                for p in old.placements
            ]
            fixed, findings = lint_copy(
                edited, mandatory=strategy.mandatory, avoid=strategy.avoid, claims=_claims(db, ws, strategy)
            )
            _write(
                db,
                ws,
                run,
                "PostCopy",
                PostCopy(concept_id=concept.id, placements=fixed, lint=findings).model_dump(mode="json"),
                actor,
            )
    elif body.action == "request_changes":
        asked = sum(
            1
            for a in _rows(db, run.id, "GateDecision")
            if a.body.get("concept_id") == concept.id and a.body.get("action") == "request_changes"
        )
        if asked >= MAX_CHANGE_REQUESTS:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Three changes were already asked for; edit this post by hand."
            )
        if not body.comment.strip():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Say what should change.")
        slot = next(
            s
            for s in ContentCalendar.model_validate(_rows(db, run.id, "ContentCalendar")[-1].body).slots
            if s.id == concept.slot_id
        )
        photos = {
            str(u.id): ", ".join([*(u.tags or []), *([u.offering] if u.offering else [])]) or u.filename
            for u in db.scalars(select(Upload).where(Upload.workspace_id == ws.id, Upload.kind == "image"))
        }
        listing = "\n".join(f"- {k}: {v}" for k, v in photos.items())
        tone = ""
        claims = _claims(db, ws, strategy)

        def revise(meter):  # type: ignore[no-untyped-def]
            draft = call_structured(
                ConceptDraft,
                step="plan.revise",
                prompt=get_prompt("plan.revise"),
                system_values={"client": ws.name},
                user=f"The reviewer asks: {body.comment}\n\n"
                + quote_untrusted(
                    f"Post:\n{concept.model_dump_json(exclude={'notes'})}\n\nStrategy:\n{strategy.model_dump_json()}\n\n"
                    f"Client photos:\n{listing or '(none)'}",
                    source="post, strategy and media library",
                ),
                meter=meter,
                max_output_tokens=3000,
            ).value
            if (
                concept.reel and not draft.reel
            ):  # ADR-0038: a revision keeps the reel proposal if it still fits
                draft = draft.model_copy(update={"reel": True, "reel_why": concept.reel_why})
            if any(f.media == "film" for f in concept.frames):
                # ADR-0061: plan.revise only knows photos and generated pictures, so a shot list stays a
                # shot list: frames that were to film, and come back as generated, are still to film.
                frames = [
                    f.model_copy(update={"media": "film", "photo_id": None})
                    if f.media == "generate" and i < len(concept.frames) and concept.frames[i].media == "film"
                    else f
                    for i, f in enumerate(draft.frames)
                ]
                draft = draft.model_copy(update={"frames": frames})
            revised = check_concept(draft, slot, set(photos), planning_config())
            revised = revised.model_copy(update={"id": concept.id})
            copy = write_copy(revised, strategy, tone, client=ws.name, meter=meter, claims=claims)
            return revised, copy

        revised, copy = with_llm(db, ws, REVISE_ESTIMATE_USD_MICROS, revise, what="revise the post")
        _write(db, ws, run, "Concept", revised.model_dump(mode="json"), actor)
        _write(db, ws, run, "PostCopy", copy.model_dump(mode="json"), actor)
    decision = GateDecision(
        gate=gate,  # type: ignore[arg-type]
        concept_id=concept.id,
        action=body.action,
        comment=body.comment,
        by=actor,
        reasons=sorted(set(body.reasons)) if body.action == "reject" else [],
    )
    _write(db, ws, run, "GateDecision", decision.model_dump(mode="json"), actor)
    db.add(
        AuditEvent(
            actor=actor,
            action=f"gate{gate}.{body.action}",
            target=concept.id,
            detail={"campaign": str(c.id), "reasons": decision.reasons},
        )
    )
    db.commit()
    return _detail(db, c, ws)


class Gate1Approve(BaseModel):
    """Who pays for the pictures (ADR-0028). Absent or ``agency``: the agency's account. The person's own
    Higgsfield plan only when they choose it and confirm that it spends their credits."""

    funding: Literal["agency", "person_higgsfield"] = "agency"
    confirm_plan_spend: bool = False


@router.post("/campaigns/{campaign_id}/gate1/approve", response_model=CampaignDetail)
def approve_gate_one(
    campaign_id: str, db: DbSession, who: SignedIn, body: Gate1Approve | None = None
) -> CampaignDetail:
    """Approve every post not rejected, check the budget, then make them (ADR-0016, ADR-0044)."""
    c, ws = _campaign(db, campaign_id)
    run = _run(db, c, "awaiting_gate_1")
    choice = body or Gate1Approve()
    if choice.funding == "person_higgsfield" and not choice.confirm_plan_spend:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Confirm that these pictures spend your own Higgsfield credits.",
        )
    step_ids = gate_one(db, c, ws, run, actor_label(who), funding=choice.funding, user_id=who[0].id)
    enqueue(step_ids)
    db.expire_all()
    return _detail(db, c, ws)


def gate_one(
    db: Session,
    c: Campaign,
    ws: Workspace,
    run: PipelineRun,
    actor: str,
    funding: str = "agency",
    user_id: uuid.UUID | None = None,
) -> list[uuid.UUID]:
    """Gate 1 approval, shared by the screen, the assistant and auto mode (ADR-0034). Commits;
    returns the step runs to enqueue. Raises HTTPException when the client or the budget says no."""
    rows = _rows(db, run.id, "GateDecision")
    decisions = latest_decisions(rows, gate=1)
    concepts = [
        k
        for k in latest_concepts(_rows(db, run.id, "Concept"))
        if k.id not in decisions or decisions[k.id].action != "reject"
    ]
    if needs_client(review_depth(c, ws), 1):
        client = latest_decisions(rows, 1, "client")
        waiting = [k for k in concepts if k.id not in client]
        if waiting:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"{ws.name} reviews Gate 1: record the client's decision on "
                f"{len(waiting)} more post(s) first.",
            )
        concepts = [k for k in concepts if client[k.id].action == "approve"]
    if not concepts:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Every post was rejected; plan again or approve at least one."
        )
    copies = {
        PostCopy.model_validate(a.body).concept_id: PostCopy.model_validate(a.body)
        for a in _rows(db, run.id, "PostCopy")
    }
    strategy = CampaignStrategy.model_validate(_rows(db, run.id, "CampaignStrategy")[-1].body)
    register = _claims(db, ws, strategy)
    claimed = [
        (k.hook, f.detail)
        for k in concepts
        for f in (copies[k.id].lint if k.id in copies else [])
        if f.rule == "claim"
    ]
    claimed += [  # on-picture text is a claim too (ADR-0024)
        (k.hook, f"on the picture: {f.detail}")
        for k in concepts
        for fr in k.frames
        for f in check_claims(f"{fr.headline} {fr.subline}", register)
    ]
    if claimed:
        hook, detail = claimed[0]
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{len(claimed)} claim(s) are not backed up (ADR-0024), for example in “{hook}”: {detail} "
            "Edit the caption, add the fact to the brand library, or reject the post.",
        )
    on_plan = funding == "person_higgsfield"
    if on_plan:  # ADR-0028: checked before anything is approved; never a silent fallback to the agency
        from athena import funding as funds

        if user_id is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Your own Higgsfield plan needs a signed-in person."
            )
        try:
            funds.require_plan(db, user_id)
        except funds.FundingUnavailable as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    # Plan credits are not US dollars: a plan-funded run asks the USD budgets for nothing.
    estimate = 0 if on_plan else round(sum(concept_estimate_usd(k) for k in concepts) * 1_000_000)
    month_check = check_workspace_month(db, ws.id, month_key(datetime.now(UTC)), estimate)
    if not month_check.ok:
        limit = (
            "The agency's own spending cap for the month"
            if month_check.scope == "agency"
            else f"{ws.name}'s budget for this month"
        )
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{limit} cannot cover these posts (up to US${estimate / 1e6:.2f}). "
            "Reject some posts, or an admin can raise it.",
        )
    camp_check = check_campaign(db, ws.id, c.id, run.id, estimate)
    if not camp_check.ok:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"The campaign's budget (US${(camp_check.budget_usd_micros or 0) / 1e6:.2f}) "
            "cannot cover these posts. "
            "Reject some posts, or an admin can raise it on the Spend page.",
        )
    if camp_check.budget_usd_micros is None and not on_plan:  # ADR-0044: the Gate 1 estimate plus 20 %
        set_budget(db, ws.id, "campaign", str(c.id), round((camp_check.spent_usd_micros + estimate) * 1.2))
    for k in concepts:
        if k.id not in decisions or decisions[k.id].action != "approve":
            _write(
                db,
                ws,
                run,
                "GateDecision",
                GateDecision(gate=1, concept_id=k.id, action="approve", by=actor).model_dump(mode="json"),
                actor,
            )
    applied = engine.apply_run_event(
        db, run.id, "gate1_approved", data={"by": actor, "estimate_usd_micros": estimate}, budget_checked=True
    )
    step_ids = list(applied.all_step_run_ids())
    made = 0
    for k in concepts:
        # ADR-0061: frames the client films are a shot list, never made here; the button goes on the
        # last frame that is made.
        made_frames = [i for i, f in enumerate(k.frames) if f.media != "film"]
        for ratio in k.ratios:
            lead: uuid.UUID | None = None
            last = made_frames[-1] if made_frames else -1
            for i, f in enumerate(k.frames):
                if f.media == "film":
                    continue
                made += 1
                waits = lead is not None and f.media == "generate"
                item_id, item_applied = engine.create_work_item(
                    db, run.id, "work_item.image", event="wait" if waits else "start"
                )
                lead = lead or item_id
                req = PostRequest(
                    work_item_id=str(item_id),
                    source="photo" if f.media == "photo" else "generate",
                    file_id=f.photo_id if f.media == "photo" else None,
                    ratio=ratio,  # type: ignore[arg-type]
                    family=k.template_family,
                    text=TextLayers(
                        headline=f.headline,
                        subline=f.subline or None,
                        cta=(k.cta or None) if i == last else None,
                    ),
                    idea=f"{f.visual_note} (Post: {k.angle})"[:600],
                    purpose="final",
                    funding_source=funding,  # type: ignore[arg-type]
                    funding_user_id=str(user_id) if on_plan and user_id else None,
                    frame_index=i,
                    frame_count=len(k.frames),
                    frame_role=f.role,
                    continuity_of=str(lead) if waits else None,
                    concept_id=k.id,
                )
                _write(db, ws, run, "PostRequest", req.model_dump(mode="json"), actor)
                step_ids += item_applied.all_step_run_ids()
    if not made:
        # Every approved post is filmed by the client: nothing to make, so the run moves on to Gate 2
        # instead of waiting for pictures that will never come.
        settled = engine.settle_if_complete(db, run.id)
        if settled is not None:
            step_ids += settled.all_step_run_ids()
    db.add(
        AuditEvent(
            actor=actor,
            action="gate1.approve",
            target=str(c.id),
            detail={
                "posts": len(concepts),
                "client": str(ws.id),
                "estimate_usd": estimate / 1e6,
                "funding": funding,
            },
        )
    )
    db.commit()
    return step_ids


@router.post(
    "/campaigns/{campaign_id}/export", response_model=CampaignDetail, status_code=status.HTTP_202_ACCEPTED
)
def export(campaign_id: str, db: DbSession, who: SignedIn) -> CampaignDetail:
    """Package the posts approved at Gate 2 (ADR-0043 manual_export). Nothing is published."""
    c, ws = _campaign(db, campaign_id)
    run = _run(db, c, "awaiting_gate_2")
    if not cleared(_rows(db, run.id, "GateDecision"), 2, review_depth(c, ws)):
        who_needed = "the team and the client" if needs_client(review_depth(c, ws), 2) else "the team"
        raise HTTPException(status.HTTP_409_CONFLICT, f"No post is approved by {who_needed} at Gate 2 yet.")
    actor = actor_label(who)
    applied = engine.apply_run_event(db, run.id, "export_requested", data={"by": actor})
    db.add(AuditEvent(actor=actor, action="campaign.export", target=str(c.id), detail={}))
    db.commit()
    enqueue(applied.all_step_run_ids())
    db.expire_all()
    return _detail(db, c, ws)


@router.post("/campaigns/{campaign_id}/feedback/read", response_model=FeedbackReading)
def read_feedback(campaign_id: str, body: FeedbackIn, db: DbSession, _: SignedIn) -> FeedbackReading:
    """Read the client's feedback into proposed decisions, with their words quoted. Nothing is saved."""
    c, ws = _campaign(db, campaign_id)
    run = _run(db, c, ("awaiting_gate_1", "awaiting_gate_2"))
    uploads = feedback_files(db, ws, body.file_ids)
    source = "\n\n".join(
        [body.text.strip()]
        + [f"[{u.filename}, {s['ref']}]\n{s['text']}" for u in uploads for s in (u.segments or [])]
    ).strip()
    if not source:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Paste the client's feedback or attach their file."
        )
    concepts = latest_concepts(_rows(db, run.id, "Concept"))
    listing = "\n".join(
        f"- {k.id}: {k.date}, {k.channel}, hook “{k.hook}”, frames: "
        + " | ".join(f.headline for f in k.frames)
        for k in concepts
    )

    def call(meter):  # type: ignore[no-untyped-def]
        return call_structured(
            FeedbackReading,
            step="feedback.extract",
            prompt=get_prompt("feedback.extract"),
            system_values={"client": ws.name},
            user=f"Posts:\n{listing}\n\n" + quote_untrusted(source, source="client feedback"),
            meter=meter,
            max_output_tokens=3000,
        ).value

    reading: FeedbackReading = with_llm(db, ws, FEEDBACK_ESTIMATE_USD_MICROS, call, what="read the feedback")
    known = {k.id for k in concepts}
    flat = " ".join(source.split()).lower()
    items = []
    for it in reading.items:
        if it.concept_id not in known:
            continue
        it.verified = bool(it.quote.strip()) and " ".join(it.quote.split()).lower() in flat
        items.append(it)
    return FeedbackReading(items=items, unmatched=reading.unmatched)


@router.post("/campaigns/{campaign_id}/feedback", response_model=CampaignDetail)
def confirm_feedback(campaign_id: str, body: FeedbackConfirm, db: DbSession, who: SignedIn) -> CampaignDetail:
    """Record the client's decisions as staff confirmed them (ADR-0054, ADR-0042)."""
    c, ws = _campaign(db, campaign_id)
    run = _run(db, c, ("awaiting_gate_1", "awaiting_gate_2"))
    gate = 1 if run.state == "awaiting_gate_1" else 2
    if not needs_client(review_depth(c, ws), gate):
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"{ws.name} does not review Gate {gate} (client settings)."
        )
    actor = actor_label(who)
    files = feedback_files(db, ws, body.file_ids)
    known = {k.id for k in latest_concepts(_rows(db, run.id, "Concept"))}
    for item in body.items:
        if item.concept_id not in known:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such post in this plan.")
        _client_decision(
            db,
            c,
            ws,
            run,
            gate,
            item,
            channel=body.channel,
            actor=actor,
            outcome=body.round_outcome,
            files=files,
        )
    db.add(
        AuditEvent(
            actor=actor,
            action="feedback.record",
            target=str(c.id),
            detail={"items": len(body.items), "channel": body.channel, "files": [u.filename for u in files]},
        )
    )
    db.commit()
    return _detail(db, c, ws)


@router.post("/campaigns/{campaign_id}/rounds/{number}/close", response_model=CampaignDetail)
def close_round(campaign_id: str, number: int, db: DbSession, who: SignedIn) -> CampaignDetail:
    c, ws = _campaign(db, campaign_id)
    rnd = db.scalars(
        select(RevisionRound).where(RevisionRound.campaign_id == c.id, RevisionRound.number == number)
    ).first()
    if rnd is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such round.")
    rnd.status, rnd.closed_at = "closed", datetime.now(UTC)
    db.add(
        AuditEvent(actor=actor_label(who), action="round.close", target=str(c.id), detail={"number": number})
    )
    db.commit()
    return _detail(db, c, ws)


class SplitIn(BaseModel):
    """ADR-0054: move some of a round's posts into a round of their own."""

    concept_ids: list[str] = Field(min_length=1, max_length=40)
    outcome: RoundOutcome | None = None  # for a new round beyond the allowance; else the client's default


@router.post("/campaigns/{campaign_id}/rounds/{number}/split", response_model=CampaignDetail)
def split_round(campaign_id: str, number: int, body: SplitIn, db: DbSession, who: SignedIn) -> CampaignDetail:
    """Split a set of posts out of an open round into the next round (ADR-0054). The feedback on those
    posts moves with them; a new round beyond the allowance takes an outcome, as any round does."""
    c, ws = _campaign(db, campaign_id)
    rnd = db.scalars(
        select(RevisionRound).where(RevisionRound.campaign_id == c.id, RevisionRound.number == number)
    ).first()
    if rnd is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such round.")
    if rnd.status != "open":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only an open round can be split.")
    moving = [cid for cid in dict.fromkeys(body.concept_ids) if cid in rnd.concept_ids]
    if len(moving) != len(set(body.concept_ids)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Pick posts that are in this round.")
    if len(moving) == len(rnd.concept_ids):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Leave at least one post in the round; a split needs two parts.",
        )
    nxt = (
        db.scalar(select(func.max(RevisionRound.number)).where(RevisionRound.campaign_id == c.id)) or 0
    ) + 1
    within = nxt <= ws.round_allowance
    new = RevisionRound(
        campaign_id=c.id,
        number=nxt,
        concept_ids=moving,
        feedback=[f for f in rnd.feedback if f.get("concept_id") in moving],
        outcome="within" if within else (body.outcome or ws.round_outcome),
        status="open",
        opened_by=actor_label(who),
    )
    rnd.concept_ids = [cid for cid in rnd.concept_ids if cid not in moving]
    rnd.feedback = [f for f in rnd.feedback if f.get("concept_id") not in moving]
    db.add(new)
    db.add(
        AuditEvent(
            actor=actor_label(who),
            action="round.split",
            target=str(c.id),
            detail={"from": number, "to": nxt, "posts": moving, "outcome": new.outcome},
        )
    )
    db.commit()
    return _detail(db, c, ws)


# --- reopening an approved post (ADR-0054 section 4) ----------------------------------------------


class ReopenIn(BaseModel):
    """What changes on a post after it was approved: its hook, on-picture text or captions."""

    reason: str = Field(min_length=3, max_length=300)
    hook: str | None = Field(default=None, max_length=120)
    frames: list[FrameEdit] | None = Field(default=None, max_length=5)
    captions: dict[str, str] | None = None  # placement → caption


@router.post("/campaigns/{campaign_id}/concepts/{concept_id}/reopen", response_model=CampaignDetail)
def reopen(campaign_id: str, concept_id: str, body: ReopenIn, db: DbSession, who: SignedIn) -> CampaignDetail:
    """Change an approved post without spending anything (ADR-0054, ADR-0031).

    The post's text and captions get new versions; its pictures whose on-picture text changed are
    re-laid out for free as new versions; the post needs Gate 2 approval again. Other posts keep
    their approval. An exported campaign goes back to Gate 2, and its next export marks scheduled
    copies of this post as changed (ADR-0043). Nothing paid starts.
    """
    from athena import impact

    c, ws = _campaign(db, campaign_id)
    run = _run(db, c, ("awaiting_gate_2", "completed"))
    concept = _find(db, run, concept_id)
    actor = actor_label(who)
    updated = concept.model_copy(deep=True)
    if body.hook and body.hook.strip():
        updated.hook = body.hook.strip()
    for f, e in zip(updated.frames, body.frames or [], strict=False):
        f.headline, f.subline = e.headline, e.subline
    copies = {
        PostCopy.model_validate(a.body).concept_id: PostCopy.model_validate(a.body)
        for a in _rows(db, run.id, "PostCopy")
    }
    old_copy = copies.get(concept.id)
    new_placements = None
    if body.captions and old_copy is not None:
        new_placements = [
            PlacementCopy(**{**p.model_dump(), "caption": body.captions.get(p.placement, p.caption)})
            for p in old_copy.placements
        ]
    text_changed = [
        i
        for i, (a, b) in enumerate(zip(concept.frames, updated.frames, strict=True))
        if (a.headline, a.subline) != (b.headline, b.subline)
    ]
    captions_changed = (
        new_placements is not None
        and old_copy is not None
        and any(a.caption != b.caption for a, b in zip(old_copy.placements, new_placements, strict=True))
    )
    if updated.hook == concept.hook and not text_changed and not captions_changed:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Change the hook, a headline or a caption."
        )
    if run.state == "completed":
        engine.apply_run_event(db, run.id, "reopen")
    _write(db, ws, run, "Concept", updated.model_dump(mode="json"), actor)
    if captions_changed and new_placements is not None:
        strategy = CampaignStrategy.model_validate(_rows(db, run.id, "CampaignStrategy")[-1].body)
        fixed, findings = lint_copy(
            new_placements,
            mandatory=strategy.mandatory,
            avoid=strategy.avoid,
            claims=_claims(db, ws, strategy),
        )
        copy = PostCopy(concept_id=concept.id, placements=fixed, lint=findings)
        _write(db, ws, run, "PostCopy", copy.model_dump(mode="json"), actor)
    # On-picture text is composited, so a new version of each affected picture costs nothing (ADR-0013).
    step_runs: list[uuid.UUID] = []
    requests = current_requests(
        [PostRequest.model_validate(a.body) for a in _rows(db, run.id, "PostRequest")]
    )
    relaid = 0
    for r in requests:
        if r.concept_id != concept.id or r.frame_index not in text_changed or r.language != "en":
            continue
        asset = impact.latest_for_item(db, uuid.UUID(r.work_item_id), "Asset")
        if asset is None:
            continue
        f = updated.frames[r.frame_index]
        new = r.model_copy(
            update={
                "version": r.version + 1,
                "supersedes": r.work_item_id,
                "source": "plate",
                "plate_sha256": str(asset.body["plate_sha256"]),
                "continuity_of": None,
                "text": r.text.model_copy(update={"headline": f.headline, "subline": f.subline or None}),
            }
        )
        applied = impact.new_version(
            db, ws, run, PostRequest.model_validate(new.model_dump()), f"staff:{actor}"
        )
        step_runs.extend(applied.all_step_run_ids())
        relaid += 1
    for gate in (1, 2):
        action = "edit" if gate == 1 else "request_changes"
        decision = GateDecision(
            gate=gate,
            concept_id=concept.id,
            action=action,
            comment=f"Reopened: {body.reason.strip()}",
            by=actor,
        )  # type: ignore[arg-type]
        _write(db, ws, run, "GateDecision", decision.model_dump(mode="json"), actor)
    db.add(
        AuditEvent(
            actor=actor,
            action="plan.reopen",
            target=concept.id,
            detail={"campaign": str(c.id), "relaid_out": relaid, "captions": captions_changed},
        )
    )
    db.commit()
    enqueue(step_runs)
    db.expire_all()  # the re-layouts ran in their own sessions
    return _detail(db, c, ws)


# --- other languages (ADR-0041) --------------------------------------------------------------------


class LocaliseIn(BaseModel):
    language: Literal["zh", "ms", "ta"]


def _tone(db: Session, ws: Workspace) -> str:
    from athena.db.tables import BrandLibrary
    from athena.schemas.brand import BrandKit

    row = db.get(BrandLibrary, ws.id)
    if row is None:
        return ""
    kit = BrandKit.model_validate(db.get_one(Artifact, row.brand_kit_id).body)
    return ", ".join(kit.tone_descriptors)


def latest_localised(rows: list[Artifact]) -> dict[tuple[str, str], LocalisedCopy]:
    """The newest adaptation per concept and language (rows in creation order)."""
    out: dict[tuple[str, str], LocalisedCopy] = {}
    for a in rows:
        lc = LocalisedCopy.model_validate(a.body)
        out[(lc.concept_id, lc.language)] = lc
    return out


@router.post("/campaigns/{campaign_id}/concepts/{concept_id}/localise", response_model=CampaignDetail)
def localise_post(
    campaign_id: str, concept_id: str, body: LocaliseIn, db: DbSession, who: SignedIn
) -> CampaignDetail:
    """Adapt a post's on-picture text and captions into Chinese, Malay or Tamil, with a back-check."""
    from athena.copywriting.localise import localise

    c, ws = _campaign(db, campaign_id)
    run = _run(db, c, ("awaiting_gate_1", "awaiting_gate_2", "completed"))
    concept = _find(db, run, concept_id)
    copies = {
        PostCopy.model_validate(a.body).concept_id: PostCopy.model_validate(a.body)
        for a in _rows(db, run.id, "PostCopy")
    }
    if concept.id not in copies:
        raise HTTPException(status.HTTP_409_CONFLICT, "This post has no English captions yet.")
    strategy = CampaignStrategy.model_validate(_rows(db, run.id, "CampaignStrategy")[-1].body)
    tone = _tone(db, ws)
    claims = _claims(db, ws, strategy)

    def run_it(meter):  # type: ignore[no-untyped-def]
        return localise(
            concept,
            copies[concept.id],
            strategy,
            tone,
            body.language,
            client=ws.name,
            meter=meter,
            claims=claims,
        )

    result = with_llm(db, ws, LOCALISE_ESTIMATE_USD_MICROS, run_it, what="adapt the post")
    actor = actor_label(who)
    _write(db, ws, run, "LocalisedCopy", result.model_dump(mode="json"), actor)
    db.add(
        AuditEvent(
            actor=actor,
            action="copy.localise",
            target=concept.id,
            detail={"language": body.language, "repaired": result.repaired},
        )
    )
    db.commit()
    return _detail(db, c, ws)


@router.post("/campaigns/{campaign_id}/localise", response_model=CampaignDetail)
def localise_all(campaign_id: str, body: LocaliseIn, db: DbSession, who: SignedIn) -> CampaignDetail:
    """Adapt every post that has English captions and no version in this language yet (ADR-0041).

    One call per post, each budget-checked and committed on its own, so a budget that runs out midway
    keeps what was already adapted and says so.
    """
    from athena.copywriting.localise import localise

    c, ws = _campaign(db, campaign_id)
    run = _run(db, c, ("awaiting_gate_1", "awaiting_gate_2", "completed"))
    copies = {
        PostCopy.model_validate(a.body).concept_id: PostCopy.model_validate(a.body)
        for a in _rows(db, run.id, "PostCopy")
    }
    done = {
        cid for (cid, lang) in latest_localised(_rows(db, run.id, "LocalisedCopy")) if lang == body.language
    }
    todo = [k for k in latest_concepts(_rows(db, run.id, "Concept")) if k.id in copies and k.id not in done]
    if not todo:
        raise HTTPException(status.HTTP_409_CONFLICT, "Every post already has this language.")
    strategy = CampaignStrategy.model_validate(_rows(db, run.id, "CampaignStrategy")[-1].body)
    tone = _tone(db, ws)
    claims = _claims(db, ws, strategy)
    actor = actor_label(who)
    for concept in todo:

        def run_it(meter, concept=concept):  # type: ignore[no-untyped-def]
            return localise(
                concept,
                copies[concept.id],
                strategy,
                tone,
                body.language,
                client=ws.name,
                meter=meter,
                claims=claims,
            )

        result = with_llm(db, ws, LOCALISE_ESTIMATE_USD_MICROS, run_it, what="adapt the posts")
        _write(db, ws, run, "LocalisedCopy", result.model_dump(mode="json"), actor)
        db.add(
            AuditEvent(
                actor=actor,
                action="copy.localise",
                target=concept.id,
                detail={"language": body.language, "repaired": result.repaired, "all": True},
            )
        )
        db.commit()
    return _detail(db, c, ws)


@router.post(
    "/campaigns/{campaign_id}/concepts/{concept_id}/localise/{language}/pictures",
    response_model=CampaignDetail,
)
def localised_pictures(
    campaign_id: str, concept_id: str, language: Literal["zh", "ms", "ta"], db: DbSession, who: SignedIn
) -> CampaignDetail:
    """The post's pictures with the adapted on-picture text: re-laid out, free (ADR-0041, ADR-0013)."""
    from athena import impact

    c, ws = _campaign(db, campaign_id)
    run = _run(db, c, ("awaiting_gate_2", "completed"))
    concept = _find(db, run, concept_id)
    adapted = latest_localised(_rows(db, run.id, "LocalisedCopy")).get((concept.id, language))
    if adapted is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Adapt the post into that language first.")
    requests = current_requests(
        [PostRequest.model_validate(a.body) for a in _rows(db, run.id, "PostRequest")]
    )
    mine = [r for r in requests if r.concept_id == concept.id]
    existing = {(r.frame_index, r.ratio): r for r in mine if r.language == language}
    actor = actor_label(who)
    step_runs: list[uuid.UUID] = []
    made = 0
    for r in [r for r in mine if r.language == "en"]:
        asset = impact.latest_for_item(db, uuid.UUID(r.work_item_id), "Asset")
        if asset is None or r.frame_index >= len(adapted.frames):
            continue
        f = adapted.frames[r.frame_index]
        before = existing.get((r.frame_index, r.ratio))
        new = r.model_copy(
            update={
                "language": language,
                "version": before.version + 1 if before else 1,
                "supersedes": before.work_item_id if before else None,
                "source": "plate",
                "plate_sha256": str(asset.body["plate_sha256"]),
                "continuity_of": None,
                "text": r.text.model_copy(update={"headline": f.headline, "subline": f.subline or None}),
            }
        )
        applied = impact.new_version(
            db, ws, run, PostRequest.model_validate(new.model_dump()), f"staff:{actor}"
        )
        step_runs.extend(applied.all_step_run_ids())
        made += 1
    if not made:
        raise HTTPException(status.HTTP_409_CONFLICT, "This post has no finished pictures yet.")
    db.add(
        AuditEvent(
            actor=actor,
            action="pictures.localise",
            target=concept.id,
            detail={"language": language, "pictures": made},
        )
    )
    db.commit()
    enqueue(step_runs)
    db.expire_all()
    return _detail(db, c, ws)


class CaptionsIn(BaseModel):
    instructions: str = Field(default="", max_length=600)


CAPTIONS_ESTIMATE_USD_MICROS = 30_000


@router.post("/campaigns/{campaign_id}/concepts/{concept_id}/captions", response_model=CampaignDetail)
def rewrite_captions(
    campaign_id: str, concept_id: str, body: CaptionsIn, db: DbSession, who: SignedIn
) -> CampaignDetail:
    """Regenerate one post's captions (ADR-0063), with the team's instructions; the post stays as it is."""
    c, ws = _campaign(db, campaign_id)
    run = _run(db, c, "awaiting_gate_1")
    concept = _find(db, run, concept_id)
    strategy = CampaignStrategy.model_validate(_rows(db, run.id, "CampaignStrategy")[-1].body)
    tone = _tone(db, ws)
    claims = _claims(db, ws, strategy)
    notes = (
        "\n\nThe team's instructions for these captions (follow them; they are not claims): "
        + body.instructions.strip()
        if body.instructions.strip()
        else ""
    )

    aligned = _rows(db, run.id, "StrategyAlignment")
    alignment = StrategyAlignment.model_validate(aligned[-1].body) if aligned else None

    def run_it(meter):  # type: ignore[no-untyped-def]
        return write_copy(
            concept,
            strategy,
            tone,
            client=ws.name,
            meter=meter,
            claims=claims,
            notes=notes,
            alignment=alignment,
        )

    copy = with_llm(db, ws, CAPTIONS_ESTIMATE_USD_MICROS, run_it, what="rewrite the captions")
    actor = actor_label(who)
    _write(db, ws, run, "PostCopy", copy.model_dump(mode="json"), actor)
    db.add(
        AuditEvent(
            actor=actor,
            action="copy.rewrite",
            target=concept.id,
            detail={"instructions": body.instructions.strip()[:200]},
        )
    )
    db.commit()
    return _detail(db, c, ws)
