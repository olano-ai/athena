"""Staff, their accounts and the clients they work on (ADR-0032, ADR-0080). Admins only; admins
themselves see every client."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select

from athena.access import assigned
from athena.api.deps import Admin, AppSettings, DbSession, SignedIn, actor_label
from athena.api.routes_clients import find_client
from athena.auth import accounts
from athena.db.tables import AppUser, AuditEvent, StaffAssignment, StaffSession

router = APIRouter(prefix="/api", tags=["team"])


class TeamMember(BaseModel):
    id: str
    username: str
    display_name: str
    role: str
    active: bool
    sees_all: bool  # admins see every client
    has_password: bool = False  # has chosen a password; without one they can only use their link or Google
    client_ids: list[str] = Field(default_factory=list[str])


Role = Literal["admin", "approver", "producer"]


class NewMember(BaseModel):
    email: str = Field(min_length=3, max_length=80, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    display_name: str = Field(min_length=1, max_length=120)
    role: Role = "producer"


class MemberChange(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    role: Role | None = None
    active: bool | None = None


class MemberLink(BaseModel):
    """A one-time link for the person to choose a password, shown once to the admin who made it."""

    member: TeamMember
    one_time_link: str = Field(
        description="The invite or reset link, shown once. A credential: never logged or shown to a model."
    )
    purpose: Literal["invite", "reset"]
    expires_in_days: int


class Assignment(BaseModel):
    client_ids: list[str] = Field(max_length=500)


def _member(db: DbSession, u: AppUser) -> TeamMember:
    return TeamMember(
        id=str(u.id),
        username=u.username,
        display_name=u.display_name,
        role=u.role,
        active=u.is_active,
        sees_all=u.role == "admin",
        has_password=bool(u.password_hash),
        client_ids=sorted(str(w) for w in assigned(db, u.id)),
    )


@router.get("/team", response_model=list[TeamMember])
def team(db: DbSession, _: Admin) -> list[TeamMember]:
    return [_member(db, u) for u in db.scalars(select(AppUser).order_by(AppUser.display_name))]


class Person(BaseModel):
    """Who can hold a review stage (ADR-0042): names only, for any signed-in member of staff."""

    id: str
    display_name: str


@router.get("/team/people", response_model=list[Person])
def people(db: DbSession, _: SignedIn) -> list[Person]:
    rows = db.scalars(select(AppUser).where(AppUser.is_active.is_(True)).order_by(AppUser.display_name))
    return [Person(id=str(u.id), display_name=u.display_name or u.username) for u in rows]


@router.put("/team/{user_id}/clients", response_model=TeamMember)
def assign(user_id: str, body: Assignment, db: DbSession, who: Admin) -> TeamMember:
    try:
        user = db.get(AppUser, uuid.UUID(user_id))
    except ValueError:
        user = None
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such person.")
    clients = {find_client(db, cid).id for cid in body.client_ids}
    actor = actor_label(who)
    db.execute(delete(StaffAssignment).where(StaffAssignment.user_id == user.id))
    for wid in sorted(clients):
        db.add(StaffAssignment(user_id=user.id, workspace_id=wid, created_by=actor))
    db.add(
        AuditEvent(
            actor=actor,
            action="team.assign",
            target=str(user.id),
            detail={"clients": sorted(str(c) for c in clients)},
        )
    )
    db.flush()
    return _member(db, user)


def _person(db: DbSession, user_id: str) -> AppUser:
    try:
        user = db.get(AppUser, uuid.UUID(user_id))
    except ValueError:
        user = None
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such person.")
    return user


def _link(
    db: DbSession, user: AppUser, purpose: Literal["invite", "reset"], actor: str, settings: AppSettings
) -> MemberLink:
    token = accounts.make_link(db, user, purpose, actor, settings)
    db.add(AuditEvent(actor=actor, action=f"team.{purpose}_link", target=str(user.id), detail={}))
    return MemberLink(
        member=_member(db, user),
        one_time_link=accounts.link_url(token, settings),
        purpose=purpose,
        expires_in_days=settings.account_link_days,
    )


@router.post("/team", response_model=MemberLink, status_code=status.HTTP_201_CREATED)
def add_member(body: NewMember, db: DbSession, who: Admin, settings: AppSettings) -> MemberLink:
    """Add a person; the answer carries their invite link, to send them yourself (ADR-0080)."""
    email = accounts.normalise_email(body.email)
    if db.scalar(select(AppUser).where(func.lower(AppUser.username) == email)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{email} is already on the team.")
    user = AppUser(username=email, display_name=body.display_name.strip(), role=body.role, is_active=True)
    db.add(user)
    db.flush()
    actor = actor_label(who)
    db.add(AuditEvent(actor=actor, action="team.add", target=str(user.id), detail={"role": body.role}))
    return _link(db, user, "invite", actor, settings)


def _other_active_admins(db: DbSession, user: AppUser) -> int:
    return (
        db.scalar(
            select(func.count()).where(
                AppUser.role == "admin", AppUser.is_active.is_(True), AppUser.id != user.id
            )
        )
        or 0
    )


@router.patch("/team/{user_id}", response_model=TeamMember)
def change_member(user_id: str, body: MemberChange, db: DbSession, who: Admin) -> TeamMember:
    """Rename a person, change their role, or switch their account off or on."""
    user = _person(db, user_id)
    losing_admin = user.role == "admin" and (body.role not in (None, "admin") or body.active is False)
    if losing_admin and _other_active_admins(db, user) == 0:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Athena needs at least one active admin. Make someone else admin first."
        )
    if body.display_name is not None:
        user.display_name = body.display_name.strip()
    if body.role is not None:
        user.role = body.role
    if body.active is not None:
        user.is_active = body.active
        if not body.active:
            db.execute(delete(StaffSession).where(StaffSession.user_id == user.id))  # signed out at once
    db.add(
        AuditEvent(
            actor=actor_label(who),
            action="team.change",
            target=str(user.id),
            detail=body.model_dump(exclude_none=True),
        )
    )
    db.flush()
    return _member(db, user)


@router.post("/team/{user_id}/link", response_model=MemberLink)
def new_link(user_id: str, db: DbSession, who: Admin, settings: AppSettings) -> MemberLink:
    """A fresh invite link (no password yet) or reset link (has one); earlier links stop working."""
    user = _person(db, user_id)
    if not user.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "Switch the account on first.")
    return _link(db, user, "reset" if user.password_hash else "invite", actor_label(who), settings)
