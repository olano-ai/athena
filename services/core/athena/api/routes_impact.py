"""Out-of-date pictures after a brand library change (ADR-0031).

``GET`` lists them grouped by cause, with per-item and total estimates split by funding source.
``regenerate`` takes the selection (or none, for "Regenerate all") and the total the person saw; the
server recomputes it, refuses if it changed, checks the budgets once, writes the confirmation record and
queues every new version. ``keep`` records "keep as is" with a reason, which clears the badge until the
library changes again. Nothing is overwritten: each regeneration is a new version (ADR-0005).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.orm import Session

from athena import impact
from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.routes_clients import find_client
from athena.api.routes_posts import generation_info
from athena.artifacts import NewArtifact, write_artifact
from athena.db.tables import AuditEvent, Workspace
from athena.generation import generation_config
from athena.metering.ledger import check_campaign, check_workspace_month, month_key
from athena.schemas.api import (
    KeepRequest,
    OutOfDateCause,
    OutOfDateGroup,
    OutOfDateItem,
    OutOfDateView,
    RegenerateRequest,
    RegenerateResult,
)
from athena.storage import get_store
from athena.storage.blobs import blob_key

router = APIRouter(prefix="/api", tags=["impact"])


def _enqueue(ids: Iterable[uuid.UUID]) -> None:
    from athena.orchestration.queue import enqueue_step

    enqueue_step(ids)


enqueue: Callable[[Iterable[uuid.UUID]], None] = _enqueue  # tests replace this


def regenerate_cost_usd(db: Session) -> float:
    info = generation_info(db)
    return info.final_usd if info.final_usd is not None else generation_config().ceilings.final_usd


def _cost(i: impact.ItemImpact, unit: float) -> float:
    """One picture's estimate, rounded once so the list, the totals and the confirmation agree."""
    return round(unit, 3) if i.paid else 0.0


def _view(db: Session, ws: Workspace, analysis: impact.Analysis) -> OutOfDateView:
    unit = regenerate_cost_usd(db)
    items: list[OutOfDateItem] = []
    groups: dict[str, OutOfDateGroup] = {}
    by_funding: dict[str, float] = defaultdict(float)
    for i in analysis.open():
        cost = _cost(i, unit)
        asset = impact.latest_for_item(db, i.item.id, "Asset")
        url = (
            get_store().signed_url(blob_key(ws.tenant_id, str(asset.body["blob_sha256"])), seconds=900)
            if asset is not None
            else None
        )
        items.append(
            OutOfDateItem(
                work_item_id=str(i.item.id),
                run_id=str(i.run.id),
                campaign_id=str(i.campaign.id) if i.campaign else None,
                campaign_name=i.campaign.name if i.campaign else None,
                post_set_id=str(i.run.id) if i.run.kind == "post_set" else None,
                label=i.request.text.headline or i.request.idea[:80] or "A post",
                ratio=i.request.ratio,
                frame_index=i.request.frame_index,
                url=url,
                causes=[OutOfDateCause(key=r.key, label=r.label, action=r.action) for r in i.causes],
                cost_usd=cost,
                funding_source=i.request.funding_source,
            )
        )
        by_funding[i.request.funding_source] += cost
        for r in i.causes:
            g = groups.setdefault(r.key, OutOfDateGroup(key=r.key, label=r.label, count=0, cost_usd=0.0))
            g.count += 1
            g.cost_usd = round(g.cost_usd + (cost if r.action == "regenerate" else 0.0), 3)
    return OutOfDateView(
        client_id=str(ws.id),
        library_version=analysis.library_version,
        items=items,
        groups=list(groups.values()),
        total_usd=round(sum(i.cost_usd for i in items), 2),
        by_funding={k: round(v, 2) for k, v in by_funding.items()},
        kept=sum(1 for i in analysis.items if i.causes and i.kept),
    )


@router.get("/clients/{client_id}/out-of-date", response_model=OutOfDateView)
def out_of_date(client_id: str, db: DbSession, _: SignedIn) -> OutOfDateView:
    ws = find_client(db, client_id)
    return _view(db, ws, impact.analyse(db, ws))


def _selected(analysis: impact.Analysis, ids: list[str] | None) -> list[impact.ItemImpact]:
    open_items = analysis.open()
    if ids is None:
        return open_items
    wanted = set(ids)
    chosen = [i for i in open_items if str(i.item.id) in wanted]
    if len(chosen) != len(wanted):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Some pictures are no longer out of date. Refresh the list."
        )
    return chosen


@router.post(
    "/clients/{client_id}/out-of-date/regenerate",
    response_model=RegenerateResult,
    status_code=status.HTTP_202_ACCEPTED,
)
def regenerate(client_id: str, body: RegenerateRequest, db: DbSession, who: SignedIn) -> RegenerateResult:
    ws = find_client(db, client_id)
    actor = actor_label(who)
    analysis = impact.analyse(db, ws)
    chosen = _selected(analysis, body.work_item_ids)
    if not chosen:
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing is out of date.")
    unit = regenerate_cost_usd(db)
    total = round(sum(_cost(i, unit) for i in chosen), 2)
    if abs(total - round(body.confirm_total_usd, 2)) > 0.005:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"The cost changed to about US${total:.2f}. Check it and confirm again.",
        )
    step_runs = regenerate_chosen(db, ws, analysis, chosen, actor, every=body.work_item_ids is None)
    enqueue(step_runs)
    return RegenerateResult(
        queued=len(chosen), total_usd=total, work_item_ids=[str(i.item.id) for i in chosen]
    )


@router.post("/clients/{client_id}/out-of-date/keep", response_model=OutOfDateView)
def keep(client_id: str, body: KeepRequest, db: DbSession, who: SignedIn) -> OutOfDateView:
    ws = find_client(db, client_id)
    actor = actor_label(who)
    analysis = impact.analyse(db, ws)
    chosen = _selected(analysis, body.work_item_ids)
    write_artifact(
        db,
        NewArtifact(
            kind="ImpactDecision",
            body={
                "action": "keep",
                "work_item_ids": [str(i.item.id) for i in chosen],
                "library_version": analysis.library_version,
                "reason": body.reason.strip(),
                "by": actor,
            },
        ),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
    )
    db.add(
        AuditEvent(
            actor=actor,
            action="impact.keep",
            target=str(ws.id),
            detail={"items": len(chosen), "reason": body.reason.strip()},
        )
    )
    db.commit()
    return _view(db, ws, impact.analyse(db, ws))


def regenerate_chosen(
    db: Session,
    ws: Workspace,
    analysis: impact.Analysis,
    chosen: list[impact.ItemImpact],
    actor: str,
    *,
    every: bool,
) -> list[uuid.UUID]:
    """Budget checks once, the confirmation record first, then new versions (ADR-0031). Shared by the
    screen and auto mode (ADR-0034). Commits; returns the step runs to enqueue."""
    unit = regenerate_cost_usd(db)
    total = round(sum(_cost(i, unit) for i in chosen), 2)
    producer = actor if actor.startswith("auto:") else f"staff:{actor}"
    micros = round(total * 1_000_000)
    month_check = check_workspace_month(db, ws.id, month_key(datetime.now(UTC)), micros) if micros else None
    if month_check is not None and not month_check.ok:
        raise HTTPException(status.HTTP_409_CONFLICT, month_check.refusal(ws.name))
    per_campaign: dict[uuid.UUID, tuple[uuid.UUID, int]] = {}
    for i in chosen:
        if i.campaign is not None and i.paid:
            run_id, spent = per_campaign.get(i.campaign.id, (i.run.id, 0))
            per_campaign[i.campaign.id] = (run_id, spent + round(unit * 1_000_000))
    for camp_id, (run_id, amount) in per_campaign.items():
        if not check_campaign(db, ws.id, camp_id, run_id, amount).ok:
            raise HTTPException(status.HTTP_409_CONFLICT, "A campaign's budget is used up.")
    # The confirmation record comes first: no paid regeneration without one (ADR-0031).
    write_artifact(
        db,
        NewArtifact(
            kind="ImpactDecision",
            body={
                "action": "regenerate",
                "work_item_ids": [str(i.item.id) for i in chosen],
                "all": every,
                "library_version": analysis.library_version,
                "total_usd": total,
                "by": actor,
            },
        ),
        tenant_id=ws.tenant_id,
        producer=producer,
        workspace_id=ws.id,
    )
    step_runs: list[uuid.UUID] = []
    for i in chosen:
        if i.paid:
            new = impact.regenerate_request(i)
        else:
            asset = impact.latest_for_item(db, i.item.id, "Asset")
            if asset is None:
                continue
            new = impact.relayout_request(i, str(asset.body["plate_sha256"]))
        step_runs.extend(impact.new_version(db, ws, i.run, new, producer).all_step_run_ids())
    db.add(
        AuditEvent(
            actor=actor,
            action="impact.regenerate",
            target=str(ws.id),
            detail={"items": len(chosen), "total_usd": total, "all": every, "client": str(ws.id)},
        )
    )
    db.commit()
    return step_runs
