"""Which clients a signed-in person may see (ADR-0032, ADR-0019).

Admins see every client. Anyone else sees only the clients they are assigned to. The rule is set
on the request's database session when the person is identified, and applied to every ORM query
of client data through ``with_loader_criteria``, so no endpoint has to remember it: a client that
is not assigned simply is not found. Background steps have no person and are not restricted;
row-level security keeps the organisation boundary underneath.
"""

from __future__ import annotations

import uuid

from sqlalchemy import event, or_, select
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from athena.db.tables import AppUser, Artifact, Campaign, PipelineRun, StaffAssignment, Upload, Workspace

KEY = "athena.visible_workspaces"


def assigned(db: Session, user_id: uuid.UUID) -> set[uuid.UUID]:
    return set(db.scalars(select(StaffAssignment.workspace_id).where(StaffAssignment.user_id == user_id)))


def restrict(db: Session, user: AppUser) -> None:
    """Set the rule for this request's session. Call before any client data is read."""
    if user.role == "admin":
        db.info.pop(KEY, None)
    else:
        db.info[KEY] = frozenset(assigned(db, user.id))


def visible(db: Session) -> frozenset[uuid.UUID] | None:
    """The client ids this session may see, or None for all."""
    return db.info.get(KEY)


@event.listens_for(Session, "do_orm_execute")
def _only_assigned_clients(state: ORMExecuteState) -> None:
    ids = state.session.info.get(KEY)
    if ids is None or not state.is_select:
        return
    allowed = list(ids)
    state.statement = state.statement.options(
        with_loader_criteria(Workspace, lambda cls: cls.id.in_(allowed), include_aliases=True),
        with_loader_criteria(Campaign, lambda cls: cls.workspace_id.in_(allowed), include_aliases=True),
        with_loader_criteria(Upload, lambda cls: cls.workspace_id.in_(allowed), include_aliases=True),
        with_loader_criteria(
            PipelineRun,
            lambda cls: or_(cls.workspace_id.is_(None), cls.workspace_id.in_(allowed)),
            include_aliases=True,
        ),
        with_loader_criteria(
            Artifact,
            lambda cls: or_(cls.workspace_id.is_(None), cls.workspace_id.in_(allowed)),
            include_aliases=True,
        ),
    )
