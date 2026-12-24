"""Change propagation (ADR-0031): which made pictures a brand library change leaves out of date.

Every picture's PromptSpec records the brand tokens and constraints it was made with (ADR-0012), so the
analysis is a comparison against the same values computed from the current library, field by field,
under the rules in ``config/impact_rules.yaml``. A picture re-laid out from an earlier plate is traced
back to the spec that generated that plate.

Free changes (template colours, fonts, the logo) are re-laid out automatically as new versions. Changes
that need generation are only marked: a person sees the cost, then regenerates selected items or all of
them, or keeps them as they are with a reason. Nothing is overwritten (ADR-0005).
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.artifacts import NewArtifact, write_artifact
from athena.config import find_upwards
from athena.db.tables import (
    Artifact,
    BrandLibrary,
    Campaign,
    PipelineRun,
    Provenance,
    StepRun,
    WorkItem,
    Workspace,
)
from athena.orchestration import engine
from athena.schemas.brand import BrandKit
from athena.schemas.production import (
    BrandConstraints,
    BrandTokens,
    PostRequest,
    PromptSpec,
    current_requests,
)

Action = Literal["relayout", "regenerate"]
MADE = ("ready", "needs_attention")


class Rule(BaseModel):
    key: str
    label: str
    applies_to: Literal["all", "generated"]
    action: Action
    compare: list[str]


class Rules(BaseModel):
    version: int
    rules: list[Rule]


@lru_cache
def impact_rules() -> Rules:
    path = Path(os.environ.get("ATHENA_IMPACT_RULES") or find_upwards("config/impact_rules.yaml"))
    return Rules.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


@dataclass
class ItemImpact:
    run: PipelineRun
    item: WorkItem
    request: PostRequest
    causes: list[Rule]
    origin: PromptSpec | None  # the spec that generated this picture's plate, if a model made it
    campaign: Campaign | None = None
    kept: bool = False

    @property
    def paid(self) -> bool:
        return any(r.action == "regenerate" for r in self.causes)

    @property
    def free_only(self) -> bool:
        return bool(self.causes) and not self.paid


@dataclass
class Analysis:
    library_version: int | None
    items: list[ItemImpact] = field(default_factory=list[ItemImpact])

    def open(self) -> list[ItemImpact]:
        return [i for i in self.items if i.causes and not i.kept]

    def by_item(self) -> dict[str, list[str]]:
        return {str(i.item.id): [r.label for r in i.causes] for i in self.open()}


def _normal(value: Any) -> str:
    """A comparable form: lists compare as sets, so reordering a palette changes nothing."""
    if isinstance(value, list):
        return json.dumps(sorted(json.dumps(v, sort_keys=True) for v in value))  # type: ignore[misc]
    return json.dumps(value, sort_keys=True)


def _value(path: str, brand: BrandTokens, constraints: BrandConstraints | None) -> Any:
    root, _, name = path.partition(".")
    source: BaseModel | None = brand if root == "brand" else constraints
    if source is None:
        return None
    raw = source.model_dump(mode="json").get(name)
    if name == "palette" and isinstance(raw, list):
        return [e.get("hex") for e in raw]  # type: ignore[union-attr]
    return raw


def causes_for(
    spec: PromptSpec,
    origin: PromptSpec | None,
    now_brand: BrandTokens,
    now_constraints: BrandConstraints,
    rules: Iterable[Rule],
) -> list[Rule]:
    """The rules a picture breaks against the current library. Pure: the tests drive it directly."""
    out: list[Rule] = []
    for rule in rules:
        if rule.applies_to == "generated":
            if origin is None or origin.brand_constraints is None:
                continue
            then = [_value(p, origin.brand, origin.brand_constraints) for p in rule.compare]
        else:
            then = [_value(p, spec.brand, spec.brand_constraints) for p in rule.compare]
        now = [_value(p, now_brand, now_constraints) for p in rule.compare]
        if any(_normal(a) != _normal(b) for a, b in zip(then, now, strict=True)):
            out.append(rule)
    return out


def latest_for_item(db: Session, item_id: uuid.UUID, kind: str) -> Artifact | None:
    return db.scalars(
        select(Artifact)
        .join(Provenance, Provenance.artifact_id == Artifact.artifact_id)
        .join(StepRun, StepRun.id == Provenance.step_run_id)
        .where(StepRun.work_item_id == item_id, Artifact.kind == kind)
        .order_by(Artifact.created_at.desc())
        .limit(1)
    ).first()


def origin_spec(db: Session, ws: Workspace, spec: PromptSpec, depth: int = 0) -> PromptSpec | None:
    """The spec that generated the plate under this picture; None for the client's own photos.

    A re-laid-out picture's plate reference is the plate of the picture it replaced (re-encoded each
    time), so the chain is followed back one Asset at a time until a generated or uploaded plate.
    """
    if spec.media_source == "generated":
        return spec
    plate = next((r for r in spec.references if r.role == "plate"), None)
    if plate is None or plate.note != "derived" or depth >= 20:
        return None
    before = db.scalars(
        select(Artifact)
        .where(
            Artifact.workspace_id == ws.id,
            Artifact.kind == "Asset",
            Artifact.body["plate_sha256"].astext == plate.blob_sha256,
        )
        .order_by(Artifact.created_at)
        .limit(1)
    ).first()
    if before is None:
        return None
    step_run = db.scalars(
        select(StepRun)
        .join(Provenance, Provenance.step_run_id == StepRun.id)
        .where(Provenance.artifact_id == before.artifact_id)
    ).first()
    if step_run is None or step_run.work_item_id is None:
        return None
    made_from = latest_for_item(db, step_run.work_item_id, "PromptSpec")
    if made_from is None:
        return None
    return origin_spec(db, ws, PromptSpec.model_validate(made_from.body), depth + 1)


def _current_kit(db: Session, ws: Workspace) -> tuple[BrandKit | None, int | None]:
    row = db.get(BrandLibrary, ws.id)
    if row is None:
        return None, None
    return BrandKit.model_validate(db.get_one(Artifact, row.brand_kit_id).body), row.version


def kept_items(db: Session, ws: Workspace, library_version: int | None) -> set[str]:
    """Items someone chose to keep as they are against this library version."""
    out: set[str] = set()
    for a in db.scalars(
        select(Artifact).where(Artifact.workspace_id == ws.id, Artifact.kind == "ImpactDecision")
    ):
        if a.body.get("action") == "keep" and a.body.get("library_version") == library_version:
            out.update(str(i) for i in a.body.get("work_item_ids", []))
    return out


def analyse(db: Session, ws: Workspace, run_id: uuid.UUID | None = None) -> Analysis:
    """Every current made picture of the client (or of one run) with what it is out of date for."""
    from athena.steps.production import brand_constraints, brand_tokens

    kit, version = _current_kit(db, ws)
    result = Analysis(library_version=version)
    if kit is None:
        return result
    now_brand, now_constraints = brand_tokens(kit), brand_constraints(kit)
    rules = impact_rules().rules
    kept = kept_items(db, ws, version)
    runs = db.scalars(
        select(PipelineRun).where(
            PipelineRun.workspace_id == ws.id,
            PipelineRun.kind.in_(("campaign", "post_set")),
            PipelineRun.state.not_in(("cancelled", "failed")),
            *([PipelineRun.id == run_id] if run_id is not None else []),
        )
    ).all()
    for run in runs:
        campaign = db.scalars(select(Campaign).where(Campaign.run_id == run.id)).first()
        requests = [
            PostRequest.model_validate(a.body)
            for a in db.scalars(
                select(Artifact).where(Artifact.run_id == run.id, Artifact.kind == "PostRequest")
            )
        ]
        for req in current_requests(requests):
            if not req.work_item_id:
                continue
            wi = db.get(WorkItem, uuid.UUID(req.work_item_id))
            if wi is None or wi.state not in MADE:
                continue
            spec_art = latest_for_item(db, wi.id, "PromptSpec")
            if spec_art is None:
                continue
            spec = PromptSpec.model_validate(spec_art.body)
            origin = origin_spec(db, ws, spec)
            result.items.append(
                ItemImpact(
                    run=run,
                    item=wi,
                    request=req,
                    causes=causes_for(spec, origin, now_brand, now_constraints, rules),
                    origin=origin,
                    campaign=campaign,
                    kept=str(wi.id) in kept,
                )
            )
    return result


def new_version(
    db: Session, ws: Workspace, run: PipelineRun, new: PostRequest, producer: str
) -> engine.Applied:
    """A new version of a picture as a new work item in the same run (ADR-0054); not committed."""
    item_id, applied = engine.create_work_item(db, run.id, "work_item.image")
    new.work_item_id = str(item_id)
    write_artifact(
        db,
        NewArtifact(kind="PostRequest", body=new.model_dump(mode="json")),
        tenant_id=ws.tenant_id,
        producer=producer,
        workspace_id=ws.id,
        run_id=run.id,
    )
    return applied


def relayout_request(i: ItemImpact, plate_sha256: str) -> PostRequest:
    """Free: the same plate and text, composited again with the current tokens."""
    new = i.request.model_copy(
        update={
            "version": i.request.version + 1,
            "supersedes": str(i.item.id),
            "source": "plate",
            "plate_sha256": plate_sha256,
            "continuity_of": None,
        }
    )
    return PostRequest.model_validate(new.model_dump())


def regenerate_request(i: ItemImpact) -> PostRequest:
    """Paid: the same idea, text and template, generated again under the current brand constraints."""
    idea = i.request.idea or (i.origin.idea if i.origin else "") or i.request.text.headline
    new = i.request.model_copy(
        update={
            "version": i.request.version + 1,
            "supersedes": str(i.item.id),
            "source": "generate",
            "idea": idea[:600],
            "plate_sha256": None,
            "edit_instruction": "",
            "file_id": None,
            "continuity_of": None,
        }
    )
    return PostRequest.model_validate(new.model_dump())


def apply_free_updates(db: Session, ws: Workspace, actor: str) -> tuple[int, list[uuid.UUID]]:
    """Re-lay out every picture whose template colours, fonts or logo changed (free, ADR-0031).

    Returns how many were queued and the step runs to enqueue once the caller commits.
    """
    step_runs: list[uuid.UUID] = []
    count = 0
    for i in analyse(db, ws).items:
        if not any(r.action == "relayout" for r in i.causes):
            continue
        asset = latest_for_item(db, i.item.id, "Asset")
        if asset is None:
            continue
        applied = new_version(
            db, ws, i.run, relayout_request(i, str(asset.body["plate_sha256"])), f"staff:{actor}"
        )
        step_runs.extend(applied.all_step_run_ids())
        count += 1
    return count, step_runs
