"""The signed client review link (ADR-0042): staff make, copy and revoke it; the client uses it.

Staff routes need the signed-in staff account and the campaign's client. The public routes under
``/api/review`` need only the link's token, sent as ``X-Review-Token`` (the page reads it from the
address fragment, which no server or log ever sees). They hold nothing but that link's gate of that
run, are rate limited per address and per link, and answer the same plain 404 for any token that is
not one Athena signed. Everything is refused while the links are off (ADR-0045).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy import select

from athena import app_settings, client_links
from athena.api.deps import Admin, DbSession, SignedIn, actor_label, client_ip
from athena.api.routes_campaigns import _campaign  # pyright: ignore[reportPrivateUsage]
from athena.artifacts import NewArtifact, write_artifact
from athena.db.tables import AuditEvent, Campaign, ClientReviewLink, PipelineRun
from athena.schemas.planning import GateDecision
from athena.schemas.review import (
    ClientLinksIn,
    ClientLinksSettings,
    ReviewDecisionIn,
    ReviewLinkIn,
    ReviewLinkOut,
    ReviewLinks,
    ReviewPage,
)

router = APIRouter(prefix="/api", tags=["review"])

IP_LIMIT = 60  # public requests a minute per address
BAD_LIMIT = 10  # unsigned or unknown tokens a minute per address
LINK_LIMIT = 120  # requests a minute per link
DECIDE_LIMIT = 30  # decisions a minute per link


# --- the switch (Settings) --------------------------------------------------------------------------


def _settings(db: DbSession) -> ClientLinksSettings:
    row = app_settings.saved(db, client_links.ENABLED_KEY)
    on = client_links.switched_on(db)
    why = client_links.refusal(db)
    return ClientLinksSettings(
        enabled=on,
        usable=why is None,
        can_sign=client_links.can_sign(),
        note=why
        or "Client review links are on. Staff can make a link for one gate of one run from the campaign.",
        updated_by=row.updated_by if row else None,
    )


@router.get("/settings/client-links", response_model=ClientLinksSettings)
def get_client_links(db: DbSession, _admin: Admin) -> ClientLinksSettings:
    return _settings(db)


@router.put("/settings/client-links", response_model=ClientLinksSettings)
def set_client_links(body: ClientLinksIn, db: DbSession, admin: Admin) -> ClientLinksSettings:
    """Switch client review links on or off."""
    if body.enabled and not client_links.can_sign():
        raise HTTPException(status.HTTP_409_CONFLICT, client_links.NO_KEY)
    actor = actor_label(admin)
    app_settings.save(db, client_links.ENABLED_KEY, body.enabled, actor)
    db.add(
        AuditEvent(
            actor=actor,
            action="settings.client_links",
            target=client_links.ENABLED_KEY,
            detail={"enabled": body.enabled},
        )
    )
    db.flush()
    return _settings(db)


# --- staff: the gate screen -------------------------------------------------------------------------


def _gate_of(run: PipelineRun | None) -> int | None:
    if run is None:
        return None
    return {"awaiting_gate_1": 1, "awaiting_gate_2": 2}.get(run.state)


@router.get("/campaigns/{campaign_id}/review-links", response_model=ReviewLinks)
def list_review_links(campaign_id: str, db: DbSession, _: SignedIn) -> ReviewLinks:
    c, ws = _campaign(db, campaign_id)
    run = db.get(PipelineRun, c.run_id) if c.run_id else None
    gate = _gate_of(run)
    why = client_links.refusal(db)
    can = why is None
    if can and gate is None:
        can, why = False, "Links are made while the campaign waits at Gate 1 or Gate 2."
    elif can and gate is not None and not client_links.gate_is_reviewed(c, ws, gate):
        can, why = (
            False,
            f"{ws.name} does not review Gate {gate}. "
            "Change what the client reviews on the campaign to make a link.",
        )
    elif can and run is not None and client_links.active_count(db, run.id) >= client_links.MAX_ACTIVE_PER_RUN:
        can, why = (
            False,
            f"This run already has {client_links.MAX_ACTIVE_PER_RUN} live links. Revoke one first.",
        )
    rows = db.scalars(
        select(ClientReviewLink)
        .where(ClientReviewLink.campaign_id == c.id)
        .order_by(ClientReviewLink.created_at.desc())
        .limit(50)
    )
    return ReviewLinks(
        enabled=client_links.switched_on(db),
        can_create=can,
        note=why or "",
        gate=gate,  # type: ignore[arg-type]
        links=[client_links.link_out(db, r) for r in rows],
    )


@router.post("/campaigns/{campaign_id}/review-links", response_model=ReviewLinkOut, status_code=201)
def create_review_link(campaign_id: str, body: ReviewLinkIn, db: DbSession, who: SignedIn) -> ReviewLinkOut:
    c, ws = _campaign(db, campaign_id)
    why = client_links.refusal(db)
    if why:
        raise HTTPException(status.HTTP_409_CONFLICT, why)
    run = db.get(PipelineRun, c.run_id) if c.run_id else None
    gate = _gate_of(run)
    if run is None or gate is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Links are made while the campaign waits at Gate 1 or Gate 2."
        )
    if not client_links.gate_is_reviewed(c, ws, gate):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{ws.name} does not review Gate {gate}. "
            "Change what the client reviews on the campaign to make a link.",
        )
    if client_links.active_count(db, run.id) >= client_links.MAX_ACTIVE_PER_RUN:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This run already has {client_links.MAX_ACTIVE_PER_RUN} live links. Revoke one first.",
        )
    actor = actor_label(who)
    link = client_links.create_link(
        db, c, ws, run, gate, label=body.label, email=body.email, days=body.days, created_by=actor
    )
    db.add(
        AuditEvent(
            actor=actor,
            action="review_link.create",
            target=str(link.id),
            detail={"campaign": str(c.id), "gate": gate, "days": body.days},
        )
    )
    db.flush()
    return client_links.link_out(db, link)


@router.post("/review-links/{link_id}/revoke", response_model=ReviewLinkOut)
def revoke_review_link(link_id: str, db: DbSession, who: SignedIn) -> ReviewLinkOut:
    try:
        lid = uuid.UUID(link_id)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such review link.") from None
    link = db.get(ClientReviewLink, lid)
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such review link.")
    _campaign(db, str(link.campaign_id))  # 404 unless this person may see the client
    if link.revoked_at is None:
        actor = actor_label(who)
        link.revoked_at, link.revoked_by = datetime.now(UTC), actor
        db.add(AuditEvent(actor=actor, action="review_link.revoke", target=str(link.id), detail={}))
        db.flush()
    return client_links.link_out(db, link)


# --- the client: no login, the token is the key ----------------------------------------------------


def review_link(
    request: Request,
    response: Response,
    db: DbSession,
    x_review_token: Annotated[str | None, Header()] = None,
) -> ClientReviewLink:
    """The live link behind the token, within its rate limits. Everything else is refused in words."""
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    ip = client_ip(request)
    wait = client_links.hit(f"ip:{ip}", IP_LIMIT)
    if wait:
        raise _too_fast(wait)
    why = client_links.refusal(db)
    if why is not None:
        # 403, not 503: App Platform's edge replaces a 503 with its own page, hiding the message.
        raise HTTPException(status.HTTP_403_FORBIDDEN, why)
    link: ClientReviewLink | None = None
    expires = 0
    try:
        link_id, expires = client_links.parse_token(x_review_token or "")
        link = db.get(ClientReviewLink, link_id)
    except client_links.BadToken:
        link = None
    if link is None:
        wait = client_links.hit(f"bad:{ip}", BAD_LIMIT)
        if wait:
            raise _too_fast(wait)
        raise HTTPException(status.HTTP_404_NOT_FOUND, client_links.BAD_LINK)
    wait = client_links.hit(f"link:{link.id}", LINK_LIMIT)
    if wait:
        raise _too_fast(wait)
    if link.revoked_at is not None:
        raise HTTPException(status.HTTP_410_GONE, client_links.REVOKED)
    if link.expires_at <= datetime.now(UTC) or expires <= datetime.now(UTC).timestamp():
        raise HTTPException(status.HTTP_410_GONE, client_links.EXPIRED)
    return link


def _too_fast(wait: int) -> HTTPException:
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS, client_links.TOO_FAST, headers={"Retry-After": str(wait)}
    )


LiveLink = Annotated[ClientReviewLink, Depends(review_link)]


@router.get("/review/page", response_model=ReviewPage)
def review_page(link: LiveLink, db: DbSession) -> ReviewPage:
    """What this link shows: the posts the team approved at its gate, and the client's own decisions."""
    try:
        page = client_links.build_page(db, link)
    except LookupError:
        raise HTTPException(status.HTTP_410_GONE, client_links.REVOKED) from None
    client_links.touch(db, link)
    return page


@router.post("/review/items/{concept_id}/decision", response_model=ReviewPage)
def review_decide(concept_id: str, body: ReviewDecisionIn, link: LiveLink, db: DbSession) -> ReviewPage:
    """The client approves or rejects one post. A rejection goes back to the team with the comment."""
    wait = client_links.hit(f"decide:{link.id}", DECIDE_LIMIT)
    if wait:
        raise _too_fast(wait)
    camp = db.get(Campaign, link.campaign_id)
    if camp is None or camp.deleted_at is not None:  # as review_page: gone, and nothing is written
        raise HTTPException(status.HTTP_410_GONE, client_links.REVOKED)
    if client_links.status_of(db, link) != "active":
        raise HTTPException(status.HTTP_409_CONFLICT, client_links.CLOSED)
    comment = body.comment.strip()
    if body.action == "reject" and not comment:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Say what should change, so the agency can fix it."
        )
    if concept_id not in client_links.cleared_ids(db, link):
        # Not on this link: never confirm whether the post exists, was rejected or is unapproved.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That post is not on this link.")
    who = f"client reviewer {link.label} (link {link.id.hex[:8]})"
    producer = f"client-link:{link.id}"

    def write(body_: GateDecision) -> None:
        write_artifact(
            db,
            NewArtifact(kind="GateDecision", body=body_.model_dump(mode="json")),
            tenant_id=link.tenant_id,
            producer=producer,
            workspace_id=link.workspace_id,
            run_id=link.run_id,
        )

    write(
        GateDecision(
            gate=link.gate,  # type: ignore[arg-type]
            concept_id=concept_id,
            action=body.action,
            stage="client",
            channel="link",
            quote=comment,
            comment=comment,
            by=who,
        )
    )
    db.add(
        AuditEvent(
            actor=who,
            action=f"gate{link.gate}.client.{body.action}",
            target=concept_id,
            detail={"channel": "link", "link": str(link.id)},
        )
    )
    if body.action == "reject":
        # Its own transaction, so the team's answer is recorded after the client's, never at the same instant.
        db.commit()
        write(
            GateDecision(
                gate=link.gate,  # type: ignore[arg-type]
                concept_id=concept_id,
                action="request_changes",
                stage="internal",
                by=who,
                comment=f"The client rejected this on the review link: {comment}"[:2000],
            )
        )
    db.flush()
    return client_links.build_page(db, link)
