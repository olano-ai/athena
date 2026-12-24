"""Who holds a campaign's review stage right now (ADR-0042).

Each client can name the staff who hold its internal review and who chase the client's review. A
gate's internal stage comes first; once the team has decided every concept and approved some,
what is left waits on the client (when the client reviews that gate). No one named means anyone
at the agency.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.db.tables import AppUser, Artifact, Campaign, PipelineRun, Workspace
from athena.steps.export import latest_decisions, needs_client, review_depth

Stage = Literal["internal", "client"]
ANYONE = "Anyone at the agency"
_GATES = {"awaiting_gate_1": 1, "awaiting_gate_2": 2}


@dataclass(frozen=True)
class Holder:
    stage: Stage
    users: list[AppUser]

    @property
    def label(self) -> str:
        names = [u.display_name or u.username for u in self.users]
        return ", ".join(names) if names else ANYONE


def assigned(db: Session, ws: Workspace, stage: Stage) -> list[AppUser]:
    out: list[AppUser] = []
    for i in (ws.stage_assignees or {}).get(stage, []):
        try:
            u = db.get(AppUser, uuid.UUID(i))
        except ValueError:
            continue
        if u is not None and u.is_active:
            out.append(u)
    return out


def stage_of(db: Session, ws: Workspace, run: PipelineRun) -> Stage:
    gate = _GATES.get(run.state)
    camp = db.scalars(select(Campaign).where(Campaign.run_id == run.id)).first()
    if gate is None or not needs_client(review_depth(camp, ws), gate):
        return "internal"
    concepts = {
        str(a.body.get("id"))
        for a in db.scalars(select(Artifact).where(Artifact.run_id == run.id, Artifact.kind == "Concept"))
    }
    rows = list(
        db.scalars(
            select(Artifact)
            .where(Artifact.run_id == run.id, Artifact.kind == "GateDecision")
            .order_by(Artifact.created_at)
        )
    )
    internal = latest_decisions(rows, gate)
    if not concepts or not concepts <= set(internal):
        return "internal"
    approved = {cid for cid, d in internal.items() if d.action == "approve"}
    return "client" if approved else "internal"


def holder(db: Session, ws: Workspace, run: PipelineRun) -> Holder:
    stage = stage_of(db, ws, run)
    return Holder(stage, assigned(db, ws, stage))
