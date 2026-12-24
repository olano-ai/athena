"""Writing artifacts with provenance (ADR-0001, ADR-0005). Rows are insert-only."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from athena.db.tables import Artifact, ArtifactInput, Provenance


@dataclass(frozen=True)
class NewArtifact:
    kind: str
    body: dict[str, Any]
    schema_version: int = 1
    lineage_id: uuid.UUID | None = None  # set to add a version to an existing lineage
    inputs: dict[uuid.UUID, str] = field(default_factory=dict[uuid.UUID, str])  # artifact id -> role
    prompt_name: str | None = None
    prompt_version: str | None = None
    model_provider: str | None = None
    model_id: str | None = None
    cost_usd_micros: int = 0
    duration_ms: int | None = None


def content_hash(body: dict[str, Any]) -> bytes:
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).digest()


def write_artifact(
    session: Session,
    new: NewArtifact,
    *,
    tenant_id: uuid.UUID,
    producer: str,
    workspace_id: uuid.UUID | None = None,
    run_id: uuid.UUID | None = None,
    step: str | None = None,
    step_run_id: uuid.UUID | None = None,
    attempt: int = 0,
) -> uuid.UUID:
    lineage_id = new.lineage_id or uuid.uuid4()
    version = 1
    if new.lineage_id is not None:
        latest = session.scalar(select(func.max(Artifact.version)).where(Artifact.lineage_id == lineage_id))
        version = (latest or 0) + 1
    artifact = Artifact(
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        run_id=run_id,
        kind=new.kind,
        schema_version=new.schema_version,
        lineage_id=lineage_id,
        version=version,
        body=new.body,
        content_hash=content_hash(new.body),
        producer=producer,
    )
    session.add(artifact)
    session.flush()
    session.add_all(
        ArtifactInput(artifact_id=artifact.artifact_id, input_artifact_id=i, role=role)
        for i, role in new.inputs.items()
    )
    session.add(
        Provenance(
            artifact_id=artifact.artifact_id,
            step=step,
            step_run_id=step_run_id,
            prompt_name=new.prompt_name,
            prompt_version=new.prompt_version,
            model_provider=new.model_provider,
            model_id=new.model_id,
            cost_usd_micros=new.cost_usd_micros,
            duration_ms=new.duration_ms,
            attempt=attempt,
        )
    )
    session.flush()
    return artifact.artifact_id
