"""The public API, read only (ADR-0018): runs and artifacts, with an API key.

It is the same data the internal API holds, under ``/api/v1`` so that it travels the same route to
the backend. Keys carry scopes and may be limited to one client (ADR-0019); every key has a
requests-per-minute limit. Lists use opaque cursors, newest first. There is no write endpoint:
creating briefs and runs, deciding gates and exporting stay with the app, and the assistant's
confirmations (ADR-0035), until the owner decides otherwise. Off until the owner switches it on.
"""

from __future__ import annotations

import base64
import binascii
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import Select, select, tuple_

from athena import api_keys
from athena.api.deps import DbSession
from athena.db.tables import ApiKey, Artifact, PipelineRun
from athena.schemas.integrations import (
    PublicArtifact,
    PublicArtifactFull,
    PublicArtifactPage,
    PublicRun,
    PublicRunPage,
)

router = APIRouter(prefix="/api/v1", tags=["public"])


def _presented(authorization: str | None, x_api_key: str | None) -> str:
    if x_api_key:
        return x_api_key.strip()
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return ""


def key_with(scope: str):  # type: ignore[no-untyped-def]
    """A dependency: the live API key for this request, holding ``scope``, within its rate limit."""

    def dependency(
        db: DbSession,
        response: Response,
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ) -> ApiKey:
        if not api_keys.enabled(db):
            raise HTTPException(
                # 403, not 503: App Platform rewrites an upstream 503 into its own 504 page.
                status.HTTP_403_FORBIDDEN,
                "The public API is switched off. An admin can switch it on in Settings, Integrations.",
            )
        presented = _presented(authorization, x_api_key)
        key = api_keys.authenticate(db, presented) if presented else None
        if key is None:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "Send a valid API key as 'Authorization: Bearer <key>' or 'X-API-Key: <key>'.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if scope not in key.scopes:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"This key does not have the {scope!r} scope.")
        wait = api_keys.hit(key.id, key.rate_limit_per_min)
        if wait:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                f"This key is limited to {key.rate_limit_per_min} requests a minute. Try again in {wait} s.",
                headers={"Retry-After": str(wait)},
            )
        response.headers["X-RateLimit-Limit"] = str(key.rate_limit_per_min)
        return key

    return dependency


RunsKey = Annotated[ApiKey, Depends(key_with("runs:read"))]
ArtifactsKey = Annotated[ApiKey, Depends(key_with("artifacts:read"))]
Limit = Annotated[int, Query(ge=1, le=100)]


def encode_cursor(at: datetime, row_id: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(f"{at.isoformat()}|{row_id}".encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        at, row_id = raw.split("|", 1)
        return datetime.fromisoformat(at), uuid.UUID(row_id)
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "That cursor is not one this API gave. Start again without it."
        ) from exc


def _run(r: PipelineRun) -> PublicRun:
    return PublicRun(
        id=r.id,
        workspace_id=r.workspace_id,
        kind=r.kind,
        state=r.state,
        created_at=r.created_at,
        updated_at=r.updated_at,
    )


def _meta(a: Artifact) -> PublicArtifact:
    return PublicArtifact(
        id=a.artifact_id,
        workspace_id=a.workspace_id,
        run_id=a.run_id,
        kind=a.kind,
        schema_version=a.schema_version,
        version=a.version,
        lineage_id=a.lineage_id,
        created_at=a.created_at,
    )


def _runs_for(key: ApiKey) -> Select[PipelineRun]:
    q = select(PipelineRun).where(PipelineRun.workspace_id.is_not(None))
    return q.where(PipelineRun.workspace_id == key.workspace_id) if key.workspace_id else q


def _artifacts_for(key: ApiKey) -> Select[Artifact]:
    q = select(Artifact).where(Artifact.workspace_id.is_not(None))
    return q.where(Artifact.workspace_id == key.workspace_id) if key.workspace_id else q


@router.get("/runs", response_model=PublicRunPage)
def list_runs(
    db: DbSession,
    key: RunsKey,
    workspace_id: uuid.UUID | None = None,
    state: str | None = None,
    limit: Limit = 25,
    cursor: str | None = None,
) -> PublicRunPage:
    q = _runs_for(key)
    if workspace_id:
        q = q.where(PipelineRun.workspace_id == workspace_id)
    if state:
        q = q.where(PipelineRun.state == state)
    if cursor:
        at, row_id = decode_cursor(cursor)
        q = q.where(tuple_(PipelineRun.created_at, PipelineRun.id) < tuple_(at, row_id))
    rows = list(db.scalars(q.order_by(PipelineRun.created_at.desc(), PipelineRun.id.desc()).limit(limit + 1)))
    more = rows[limit:]
    rows = rows[:limit]
    return PublicRunPage(
        data=[_run(r) for r in rows],
        next_cursor=encode_cursor(rows[-1].created_at, rows[-1].id) if more and rows else None,
    )


@router.get("/runs/{run_id}", response_model=PublicRun)
def get_run(run_id: uuid.UUID, db: DbSession, key: RunsKey) -> PublicRun:
    run = db.scalars(_runs_for(key).where(PipelineRun.id == run_id)).first()
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "There is no run with that id for this key.")
    return _run(run)


@router.get("/artifacts", response_model=PublicArtifactPage)
def list_artifacts(
    db: DbSession,
    key: ArtifactsKey,
    run_id: uuid.UUID | None = None,
    kind: str | None = None,
    limit: Limit = 25,
    cursor: str | None = None,
) -> PublicArtifactPage:
    q = _artifacts_for(key)
    if run_id:
        q = q.where(Artifact.run_id == run_id)
    if kind:
        q = q.where(Artifact.kind == kind)
    if cursor:
        at, row_id = decode_cursor(cursor)
        q = q.where(tuple_(Artifact.created_at, Artifact.artifact_id) < tuple_(at, row_id))
    rows = list(
        db.scalars(q.order_by(Artifact.created_at.desc(), Artifact.artifact_id.desc()).limit(limit + 1))
    )
    more = rows[limit:]
    rows = rows[:limit]
    return PublicArtifactPage(
        data=[_meta(a) for a in rows],
        next_cursor=encode_cursor(rows[-1].created_at, rows[-1].artifact_id) if more and rows else None,
    )


@router.get("/artifacts/{artifact_id}", response_model=PublicArtifactFull)
def get_artifact(artifact_id: uuid.UUID, db: DbSession, key: ArtifactsKey) -> PublicArtifactFull:
    a = db.scalars(_artifacts_for(key).where(Artifact.artifact_id == artifact_id)).first()
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "There is no artifact with that id for this key.")
    return PublicArtifactFull(**_meta(a).model_dump(), body=a.body)
