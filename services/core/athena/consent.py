"""People in client photos (ADR-0024): no AI edit or animation of them without their consent.

A client photo marked "shows people" may be posted as it is, cropped and laid out. It may only go to
a generator (as an Edit with AI base, a product reference or a video's first frame) when someone has
recorded that the people shown agreed. The check runs before any model is called.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import select, true
from sqlalchemy.orm import Session

from athena.db.tables import Artifact, Provenance, StepRun, Upload

MAX_CHAIN = 20


def source_shas(session: Session, workspace_id: uuid.UUID | None, shas: Iterable[str]) -> list[str]:
    """The blobs a spec's references really come from, for the consent check.

    A re-laid-out or restored picture starts from a *derived* plate (re-encoded, so it has its own
    sha and no Upload row). The chain is followed back, one picture at a time, to the client's own
    photo, so consent recorded on that photo still applies to every version made from it.
    """
    found: list[str] = []
    todo = [(str(x), 0) for x in shas]
    seen: set[str] = set()
    while todo:
        sha, depth = todo.pop()
        if not sha or sha in seen:
            continue
        seen.add(sha)
        found.append(sha)
        if depth >= MAX_CHAIN:
            continue
        made = session.scalars(
            select(Artifact)
            .where(
                (Artifact.workspace_id == workspace_id) if workspace_id else true(),
                Artifact.kind == "Asset",
                Artifact.body["plate_sha256"].astext == sha,
            )
            .order_by(Artifact.created_at)
            .limit(1)
        ).first()
        if made is None:
            continue
        item_id = session.scalar(
            select(StepRun.work_item_id)
            .join(Provenance, Provenance.step_run_id == StepRun.id)
            .where(Provenance.artifact_id == made.artifact_id)
            .limit(1)
        )
        if item_id is None:
            continue
        spec = session.scalars(
            select(Artifact)
            .join(Provenance, Provenance.artifact_id == Artifact.artifact_id)
            .join(StepRun, StepRun.id == Provenance.step_run_id)
            .where(StepRun.work_item_id == item_id, Artifact.kind == "PromptSpec")
            .order_by(Artifact.created_at.desc())
            .limit(1)
        ).first()
        if spec is not None:
            todo += [(str(r.get("blob_sha256") or ""), depth + 1) for r in spec.body.get("references", [])]
    return found


def photos_without_consent(
    session: Session, workspace_id: uuid.UUID | None, shas: Iterable[str]
) -> list[str]:
    """Filenames among these blobs that show people with no consent on record (any client if None)."""
    blobs: list[bytes] = []
    for s in source_shas(session, workspace_id, shas):
        try:
            blobs.append(bytes.fromhex(s))
        except ValueError:
            continue
    if not blobs:
        return []
    rows = session.scalars(
        select(Upload).where(
            (Upload.workspace_id == workspace_id) if workspace_id else true(),
            Upload.blob_sha256.in_(blobs),
            Upload.shows_people.is_(True),
            Upload.people_consent.is_(False),
        )
    ).all()
    return sorted({u.filename for u in rows})


def message(names: list[str], doing: str) -> str:
    return (
        f"{names[0]} shows people, and their consent to {doing} is not on record. Tick "
        '"The people shown agreed" on the photo in the media library, or use another photo.'
    )
