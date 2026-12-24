"""What a client still needs, worked out from its state by rules, never by a model (ADR-0073).

Each open step has a stable ``key``, a sentence for people, and the message the assistant receives
when someone says "Yes, help me". The companion notification shows the first one that this person
has not put off or turned off; the assistant can read them all with ``get_next_steps``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.db.tables import Artifact, AssistantPreference, BrandLibrary, Campaign, PipelineRun, Workspace

Kind = Literal["next", "stopped", "waiting"]
STALE_COMPETITORS = timedelta(days=60)
_WAITING = {
    "awaiting_alignment": "confirm the alignment (brand, audience, feelings and message)",
    "awaiting_strategy_pick": "pick a creative direction",
    "awaiting_gate_1": "check the planned posts at Gate 1",
    "awaiting_gate_2": "check the finished posts at Gate 2",
}


class NextStep(BaseModel):
    key: str
    kind: Kind
    title: str
    detail: str = ""
    message: str  # what the assistant is asked when the person says yes
    href: str | None = None


def _latest_run(db: Session, ws: Workspace, kind: str) -> PipelineRun | None:
    return db.scalars(
        select(PipelineRun)
        .where(PipelineRun.workspace_id == ws.id, PipelineRun.kind == kind)
        .order_by(PipelineRun.created_at.desc())
        .limit(1)
    ).first()


def _why(db: Session, run: PipelineRun) -> str:
    from athena.db.tables import StepRun

    sr = db.scalars(
        select(StepRun)
        .where(StepRun.run_id == run.id, StepRun.status == "failed")
        .order_by(StepRun.created_at)
    ).first()
    msg = str((sr.error or {}).get("message", "")) if sr is not None and sr.error else ""
    return msg[:200] or "It stopped before finishing."


def open_steps(db: Session, ws: Workspace) -> list[NextStep]:
    """Every open next step for this client, most useful first."""
    name, cid = ws.name, str(ws.id)
    client_href = f"/clients/view/?id={cid}"
    competitors_href = f"{client_href}#competitors"  # the section itself, not the top of the page
    out: list[NextStep] = []
    if not (ws.website_url or ws.instagram or ws.facebook or ws.links):
        out.append(
            NextStep(
                key="client.links",
                kind="next",
                title=f"Add {name}'s website and social pages",
                detail="They feed the brand library and the competitor search. I can look them up for you.",
                message=f"Help me find {name}'s website and social pages, and add them.",
                href=f"{client_href}#details",
            )
        )
    brand = _latest_run(db, ws, "brand_library")
    has_library = db.get(BrandLibrary, ws.id) is not None
    if brand is not None and brand.state == "failed":
        out.append(
            NextStep(
                key="brand.failed",
                kind="stopped",
                title="The brand library stopped",
                detail=_why(db, brand),
                message=f"The brand library for {name} stopped. Tell me why and what to do next.",
                href=f"/clients/brand/?id={cid}",
            )
        )
    elif brand is not None and brand.state == "awaiting_review":
        out.append(
            NextStep(
                key="brand.review",
                kind="waiting",
                title="The brand library is ready to check",
                detail="Check the colours, fonts, logo and company profile, then confirm.",
                message=f"Walk me through checking {name}'s brand library.",
                href=f"/clients/brand/?id={cid}",
            )
        )
    elif brand is None and not has_library and ws.website_url:
        out.append(
            NextStep(
                key="brand.build",
                kind="next",
                title="Build the brand library",
                detail="Athena reads the website and social pages and drafts the brand kit (under US$0.20).",
                message=f"Build the brand library for {name}.",
                href=f"/clients/brand/?id={cid}",
            )
        )
    comp_set = db.scalars(
        select(Artifact)
        .where(Artifact.workspace_id == ws.id, Artifact.kind == "CompetitorSet")
        .order_by(Artifact.created_at.desc())
        .limit(1)
    ).first()
    listed = bool(comp_set and (comp_set.body or {}).get("competitors"))
    comp_run = _latest_run(db, ws, "competitors")
    if not listed:
        out.append(
            NextStep(
                key="competitors.find",
                kind="next",
                title="Find the competitors",
                detail="I can search for them; you keep the ones that matter and add your own notes.",
                message=f"Find {name}'s main competitors in Singapore and suggest them to me.",
                href=competitors_href,
            )
        )
    elif comp_run is not None and comp_run.state == "failed":
        out.append(
            NextStep(
                key="competitors.failed",
                kind="stopped",
                title="Reading the competitors stopped",
                detail=_why(db, comp_run),
                message=f"Reading {name}'s competitors stopped. Tell me why and what to do next.",
                href=competitors_href,
            )
        )
    elif comp_run is None or (
        comp_run.state == "ready" and datetime.now(UTC) - comp_run.updated_at > STALE_COMPETITORS
    ):
        fresh = comp_run is None
        out.append(
            NextStep(
                key="competitors.read" if fresh else "competitors.refresh",
                kind="next",
                title="Read the competitors' posts" if fresh else "Read the competitors again",
                detail="Study their best posts and find what nobody owns (a few cents)."
                if fresh
                else "It has been two months; their content has likely moved on.",
                message=f"Read {name}'s competitors and tell me what stands out.",
                href=competitors_href,
            )
        )
    for c in db.scalars(
        select(Campaign).where(
            Campaign.workspace_id == ws.id, Campaign.run_id.is_not(None), Campaign.deleted_at.is_(None)
        )
    ):
        run = db.get(PipelineRun, c.run_id)
        if run is None:
            continue
        href = f"/campaigns/view/?id={c.id}"
        waiting_href = f"{href}#plan-output"  # the plan, where the step waiting for a person is
        if run.state == "failed":
            out.append(
                NextStep(
                    key=f"campaign.{c.id}.failed",
                    kind="stopped",
                    title=f"{c.name} stopped",
                    detail=_why(db, run),
                    message=f"The plan for {c.name} stopped. Tell me why and help me get it going again.",
                    href=href,
                )
            )
        elif run.state in _WAITING:
            out.append(
                NextStep(
                    key=f"campaign.{c.id}.{run.state}",
                    kind="waiting",
                    title=f"{c.name} is waiting for you",
                    detail=f"Next: {_WAITING[run.state]}.",
                    message=f"Walk me through what {c.name} needs now: {_WAITING[run.state]}.",
                    href=waiting_href,
                )
            )
    order = {"stopped": 0, "waiting": 1, "next": 2}
    return sorted(out, key=lambda s: order[s.kind])


def for_person(db: Session, ws: Workspace, user_id: uuid.UUID, now: datetime | None = None) -> list[NextStep]:
    """The open steps this person has not put off for now or turned off."""
    now = now or datetime.now(UTC)
    prefs = list(db.scalars(select(AssistantPreference).where(AssistantPreference.user_id == user_id)))
    never = {p.key for p in prefs if p.never}
    later = {
        p.key
        for p in prefs
        if p.snooze_until is not None and p.snooze_until > now and p.client_id in (None, ws.id)
    }
    return [s for s in open_steps(db, ws) if s.key not in never and s.key not in later]
