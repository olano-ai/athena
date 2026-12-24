"""Settings: which model serves each task type (ADR-0053). Admin only."""

from __future__ import annotations

import uuid
from typing import cast

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena.api.deps import Admin, DbSession, actor_label
from athena.config import get_settings
from athena.db.tables import AuditEvent, ModelRoutingVersion, ProviderCredential
from athena.llm import routing as r
from athena.schemas.api import ModelOption, ModelSettings, RoutingVersionInfo, SaveModelsRequest, TaskRoute
from athena.secrets import providers as creds

router = APIRouter(prefix="/api/settings/models", tags=["settings"])


def available_providers(db: Session) -> set[str]:
    """Providers that can be called now: a key in DigitalOcean, or a working key or login here."""
    tenant = uuid.UUID(get_settings().tenant_id)
    stored = {
        row.provider
        for row in db.scalars(select(ProviderCredential).where(ProviderCredential.tenant_id == tenant))
        if row.last_checked_ok is not False
    }
    return stored | {p for p in creds.provider_catalogue() if creds.env_value(p)}


def _info(v: ModelRoutingVersion) -> RoutingVersionInfo:
    return RoutingVersionInfo(id=v.id, saved_by=v.saved_by, created_at=v.created_at, note=v.note)


def _settings(db: Session) -> ModelSettings:
    mf = r.models_file()
    available = available_providers(db)
    saved, _ = r.saved_refs(db)
    effective = {**mf.defaults, **saved}
    versions = list(db.scalars(select(ModelRoutingVersion).order_by(ModelRoutingVersion.id.desc()).limit(20)))
    return ModelSettings(
        catalogue=[
            ModelOption(
                ref=m.ref,
                provider=m.provider,
                label=m.label or m.model_id,
                family=m.family,
                usd_per_mtok_in=m.usd_per_mtok_in,
                usd_per_mtok_out=m.usd_per_mtok_out,
                checked=m.checked.isoformat(),
                capabilities=list(m.capabilities),
                available=m.provider in available,
                reasoning=list(m.reasoning),
            )
            for m in mf.catalogue
        ],
        tasks=[
            TaskRoute(
                task=t,
                label=r.TASK_LABELS[t][0],
                description=r.TASK_LABELS[t][1],
                needs=sorted(r.TASK_NEEDS[t]),
                primary=effective[t].primary,
                fallbacks=list(effective[t].fallbacks),
                reasoning=effective[t].reasoning,
                source="saved" if t in saved else "default",
            )
            for t in r.TASK_TYPES
            if t in effective
        ],
        current=_info(versions[0]) if versions else None,
        history=[_info(v) for v in versions],
    )


def _save(db: Session, routes: dict[r.TaskType, r.RouteRefs], actor: str, note: str | None) -> ModelSettings:
    mf = r.models_file()
    merged: dict[r.TaskType, r.RouteRefs] = {**mf.defaults, **r.saved_refs(db)[0], **routes}
    catalogue = mf.by_ref()
    every_provider = {m.provider for m in mf.catalogue}
    # What is being changed must be usable now; the critic rule is checked on the whole result.
    found = r.problems(routes, catalogue, available_providers(db))
    found += [p for p in r.problems(merged, catalogue, every_provider) if "same family" in p]
    if found:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, " ".join(dict.fromkeys(found)))
    version = ModelRoutingVersion(
        routes={k: v.model_dump() for k, v in merged.items()}, saved_by=actor, note=note
    )
    db.add(version)
    db.flush()
    db.add(
        AuditEvent(
            actor=actor, action="model_routing.save", target=f"version {version.id}", detail={"note": note}
        )
    )
    db.flush()
    return _settings(db)


@router.get("", response_model=ModelSettings)
def get_models(db: DbSession, _admin: Admin) -> ModelSettings:
    return _settings(db)


@router.put("", response_model=ModelSettings)
def save_models(body: SaveModelsRequest, db: DbSession, admin: Admin) -> ModelSettings:
    routes: dict[r.TaskType, r.RouteRefs] = {
        t: r.RouteRefs(primary=c.primary, fallbacks=c.fallbacks, reasoning=c.reasoning)
        for t, c in body.routes.items()
    }
    return _save(db, routes, actor_label(admin), body.note)


@router.post("/restore/{version_id}", response_model=ModelSettings)
def restore(version_id: int, db: DbSession, admin: Admin) -> ModelSettings:
    old = db.get(ModelRoutingVersion, version_id)
    if old is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such version.")
    routes = cast(
        dict[r.TaskType, r.RouteRefs],
        {
            k: r.models_file().current(r.RouteRefs.model_validate(v))
            for k, v in old.routes.items()
            if k in r.TASK_TYPES
        },
    )
    return _save(db, routes, actor_label(admin), f"Restored version {version_id}")
