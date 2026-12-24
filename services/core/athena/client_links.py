"""The signed client review link (ADR-0042, ADR-0016, ADR-0080).

A client reviewer gets one gate of one run through a link: signed, expiring and revocable, with no
login. The link shows only posts the team approved at the internal stage, never a rejected or an
unapproved one, and lets the client approve or reject each with a comment. Their decisions are
recorded with ``stage = client`` and ``channel = link``; a rejection also sends the post back to the
internal stage with the comment. Auto mode (ADR-0034) never writes a client decision.

The links are OFF until an admin switches them on in Settings (or ATHENA_CLIENT_LINKS_ENABLED is set).
Every staff member signs in with their own account (ADR-0080), so the record shows who cleared what.

The token is ``<link id>.<expiry>.<signature>``. The signature is an HMAC-SHA256 under a key derived
from ATHENA_SECRETS_KEY (nothing is stored), over the tenant, the link id and the expiry. The row
holds the rest (run, gate, revoked) so a forged or altered token reaches nothing, and revoking is
one update. The token is rebuilt from the row, so staff can copy a live link again. Changing the
master key ends every link. Every public request is rate limited per address and per link.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from athena import app_settings, rate_limit
from athena.config import get_settings
from athena.db.tables import Artifact, Campaign, ClientReviewLink, PipelineRun, Upload, Workspace
from athena.schemas.planning import Concept, GateDecision, PostCopy
from athena.schemas.review import (
    LinkStatus,
    ReviewCopy,
    ReviewFrame,
    ReviewItem,
    ReviewLinkOut,
    ReviewPage,
    ReviewPicture,
)
from athena.secrets.crypto import SecretsUnavailable
from athena.secrets.providers import master_key
from athena.steps.export import latest_decisions, needs_client, review_depth
from athena.steps.planning import latest_concepts
from athena.storage import get_store
from athena.storage.blobs import blob_key

ENABLED_KEY: Final = "client_links.enabled"
GATE_STATES: Final = {1: "awaiting_gate_1", 2: "awaiting_gate_2"}
STAGE_TITLE: Final = {1: "Concepts", 2: "Finished posts"}
MAX_ACTIVE_PER_RUN: Final = 10
TOUCH_EVERY: Final = timedelta(minutes=1)

# --- messages: plain words, each with an entry in apps/web/src/lib/fixes.ts (ADR-0070) ---------------

OFF = (
    "Client review links are switched off. An admin can switch them on in Settings, Client review links, "
    "when the agency is ready to send them."
)
NO_KEY = "Athena cannot sign review links yet: the server's encryption key (ATHENA_SECRETS_KEY) is not set."
BAD_LINK = "This review link is not valid. Ask the agency for a new one."
EXPIRED = "This review link has expired. Ask the agency for a new one."
REVOKED = "The agency has switched this review link off. Ask them for a new one."
CLOSED = "This review is closed: the agency has moved the campaign on. You can still see your decisions."
TOO_FAST = "Too many requests from this device. Wait a minute and try again."


# --- the switch -----------------------------------------------------------------------------------


def switched_on(db: Session) -> bool:
    row = app_settings.saved(db, ENABLED_KEY)
    return bool(row.value) if row is not None else get_settings().client_links_enabled


def can_sign() -> bool:
    try:
        master_key()
    except SecretsUnavailable:
        return False
    return True


def refusal(db: Session) -> str | None:
    """Why links cannot be made or used right now, in plain words; None when they can."""
    if not switched_on(db):
        return OFF
    if not can_sign():
        return NO_KEY
    return None


# --- tokens ---------------------------------------------------------------------------------------


class BadToken(Exception):
    """The token is not one Athena signed (or was altered)."""


def _key() -> bytes:
    return hmac.new(master_key(), b"athena:client-review-link:v1", hashlib.sha256).digest()


def _signature(tenant_id: uuid.UUID, link_id: uuid.UUID, expires: int) -> str:
    mac = hmac.new(_key(), f"v1|{tenant_id}|{link_id}|{expires}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def token_for(link: ClientReviewLink) -> str:
    expires = int(link.expires_at.timestamp())
    return f"{link.id.hex}.{expires}.{_signature(link.tenant_id, link.id, expires)}"


def parse_token(token: str) -> tuple[uuid.UUID, int]:
    """The link id and expiry inside a token whose signature is right. Raises BadToken otherwise."""
    parts = token.strip().split(".")
    if len(parts) != 3 or len(token) > 200:
        raise BadToken
    try:
        link_id = uuid.UUID(hex=parts[0])
        expires = int(parts[1])
    except ValueError:
        raise BadToken from None
    tenant = uuid.UUID(get_settings().tenant_id)
    # Bytes, not str: compare_digest raises TypeError on non-ASCII text, which would be a 500.
    if not hmac.compare_digest(_signature(tenant, link_id, expires).encode(), parts[2].encode()):
        raise BadToken
    return link_id, expires


def link_url(link: ClientReviewLink) -> str:
    """The address to send: the page's path with the token in the fragment, which browsers never
    send to a server, so it stays out of access logs and referrers."""
    return f"{get_settings().public_url.rstrip('/')}/review/#t={token_for(link)}"


# --- rate limits ----------------------------------------------------------------------------------


def hit(bucket: str, limit: int, *, now: datetime | None = None) -> int:
    """Count one request in a bucket, shared by every container. Returns 0 when allowed, else the
    seconds to wait."""
    return rate_limit.hit(f"review:{bucket}", limit, now=now)


def reset_limits() -> None:
    rate_limit.reset_limits()


# --- links ----------------------------------------------------------------------------------------


def status_of(db: Session, link: ClientReviewLink, *, now: datetime | None = None) -> LinkStatus:
    now = now or datetime.now(UTC)
    if link.revoked_at is not None:
        return "revoked"
    if link.expires_at <= now:
        return "expired"
    campaign = db.get(Campaign, link.campaign_id)
    if campaign is None or campaign.deleted_at is not None:
        return "closed"  # the campaign was deleted: nothing to show, and staff listing must not fail
    run = db.get(PipelineRun, link.run_id)
    if run is None or run.state != GATE_STATES[link.gate]:  # type: ignore[index]
        return "closed"
    return "active"


def create_link(
    db: Session,
    c: Campaign,
    ws: Workspace,
    run: PipelineRun,
    gate: int,
    *,
    label: str,
    email: str | None,
    days: int,
    created_by: str,
) -> ClientReviewLink:
    link = ClientReviewLink(
        tenant_id=ws.tenant_id,
        workspace_id=ws.id,
        campaign_id=c.id,
        run_id=run.id,
        gate=gate,
        label=label.strip(),
        reviewer_email=(email or "").strip() or None,
        expires_at=datetime.now(UTC) + timedelta(days=days),
        created_by=created_by,
    )
    db.add(link)
    db.flush()
    return link


def active_count(db: Session, run_id: uuid.UUID) -> int:
    rows = db.scalars(select(ClientReviewLink).where(ClientReviewLink.run_id == run_id))
    return sum(1 for r in rows if status_of(db, r) == "active")


def link_out(db: Session, link: ClientReviewLink) -> ReviewLinkOut:
    status = status_of(db, link)
    items, decided = 0, 0
    if status == "active":
        try:
            page = build_page(db, link)
        except LookupError:  # gone between the status check and the build: list it as closed
            status = "closed"
        else:
            items, decided = len(page.items), len(page.items) - page.waiting
    return ReviewLinkOut(
        id=str(link.id),
        gate=link.gate,  # type: ignore[arg-type]
        label=link.label,
        email=link.reviewer_email,
        status=status,
        created_by=link.created_by,
        created_at=link.created_at,
        expires_at=link.expires_at,
        revoked_at=link.revoked_at,
        last_viewed_at=link.last_viewed_at,
        views=link.views,
        items=items,
        decided=decided,
        url=link_url(link) if status == "active" and can_sign() else None,
    )


def gate_is_reviewed(c: Campaign, ws: Workspace, gate: int) -> bool:
    return needs_client(review_depth(c, ws), gate)


def touch(db: Session, link: ClientReviewLink, *, now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    link.views += 1
    if link.last_viewed_at is None or now - link.last_viewed_at >= TOUCH_EVERY:
        link.last_viewed_at = now
    db.flush()


# --- what the client sees -------------------------------------------------------------------------


@dataclass
class Standing:
    """Where one post stands at a gate: the team's latest word and the client's current one."""

    internal: str | None = None
    client: GateDecision | None = None


def standings(rows: list[Artifact], gate: int) -> dict[str, Standing]:
    """Walk the decisions in order. The client's decision stands until the team takes the post back
    (anything but an approval after it), so a post the client rejected comes back undecided once the
    team has fixed and approved it again."""
    out: dict[str, Standing] = {}
    for a in rows:
        d = GateDecision.model_validate(a.body)
        if d.gate != gate:
            continue
        s = out.setdefault(d.concept_id, Standing())
        if d.stage == "internal":
            s.internal = d.action
            if d.action != "approve":
                s.client = None
        else:
            s.client = d
    return out


def _decision_rows(db: Session, run_id: uuid.UUID) -> list[Artifact]:
    return list(
        db.scalars(
            select(Artifact)
            .where(Artifact.run_id == run_id, Artifact.kind == "GateDecision")
            .order_by(Artifact.created_at)
        )
    )


def cleared_ids(db: Session, link: ClientReviewLink) -> list[str]:
    """The posts on the link: approved at the internal stage and nothing else (ADR-0042)."""
    internal = latest_decisions(_decision_rows(db, link.run_id), link.gate)
    return [cid for cid, d in internal.items() if d.action == "approve"]


def build_page(db: Session, link: ClientReviewLink) -> ReviewPage:
    ws = db.get(Workspace, link.workspace_id)
    c = db.get(Campaign, link.campaign_id)
    run = db.get(PipelineRun, link.run_id)
    if ws is None or c is None or run is None or c.deleted_at is not None:
        raise LookupError("The campaign behind this link is gone.")
    decisions = _decision_rows(db, run.id)
    internal = latest_decisions(decisions, link.gate)
    stand = standings(decisions, link.gate)
    concepts = [
        x
        for x in latest_concepts(
            list(
                db.scalars(
                    select(Artifact)
                    .where(Artifact.run_id == run.id, Artifact.kind == "Concept")
                    .order_by(Artifact.created_at)
                )
            )
        )
        if x.id in internal and internal[x.id].action == "approve"
    ]
    copies: dict[str, PostCopy] = {}
    for a in db.scalars(
        select(Artifact)
        .where(Artifact.run_id == run.id, Artifact.kind == "PostCopy")
        .order_by(Artifact.created_at)
    ):
        p = PostCopy.model_validate(a.body)
        copies[p.concept_id] = p
    pictures = _pictures(db, run.id, ws, {x.id for x in concepts}) if link.gate == 2 else {}
    photos = _photos(db, ws, concepts)
    items: list[ReviewItem] = []
    for x in concepts:
        decided = stand[x.id].client if x.id in stand else None
        pc = copies.get(x.id)
        items.append(
            ReviewItem(
                id=x.id,
                date=x.date,
                channel=x.channel,
                hook=x.hook,
                format=x.format,
                frames=[
                    ReviewFrame(
                        headline=f.headline,
                        subline=f.subline,
                        photo_url=photos.get(f.photo_id) if f.photo_id else None,
                        to_film=f.visual_note if f.media == "film" else None,
                    )
                    for f in x.frames
                ],
                copy=[
                    ReviewCopy(placement=p.placement, caption=p.caption, hashtags=p.hashtags)
                    for p in (pc.placements if pc else [])
                ],
                pictures=pictures.get(x.id, []),
                decision=decided.action if decided and decided.action in ("approve", "reject") else None,  # type: ignore[arg-type]
                comment=decided.comment if decided else "",
            )
        )
    items.sort(key=lambda i: (i.date, i.id))
    return ReviewPage(
        client_name=ws.name,
        campaign_name=c.name,
        gate=link.gate,  # type: ignore[arg-type]
        stage_title=STAGE_TITLE[link.gate],
        reviewer=link.label,
        expires_at=link.expires_at,
        open=status_of(db, link) == "active",
        items=items,
        waiting=sum(1 for i in items if i.decision is None),
    )


def _photos(db: Session, ws: Workspace, concepts: list[Concept]) -> dict[str, str]:
    ids: list[uuid.UUID] = []
    for x in concepts:
        for f in x.frames:
            if f.photo_id:
                try:
                    ids.append(uuid.UUID(f.photo_id))
                except ValueError:
                    continue
    if not ids:
        return {}
    return {
        str(u.id): get_store().signed_url(blob_key(ws.tenant_id, u.blob_sha256.hex()), seconds=900)
        for u in db.scalars(select(Upload).where(Upload.id.in_(ids), Upload.workspace_id == ws.id))
    }


def _pictures(
    db: Session, run_id: uuid.UUID, ws: Workspace, concept_ids: set[str]
) -> dict[str, list[ReviewPicture]]:
    """The finished pictures of the posts on the link: ready ones only, signed for a few minutes."""
    from athena.api.plan_view import _items  # pyright: ignore[reportPrivateUsage]

    out: dict[str, list[ReviewPicture]] = {}
    for cid, items in _items(db, run_id, ws).items():
        if cid not in concept_ids:
            continue
        out[cid] = [
            ReviewPicture(ratio=i.ratio, frame_index=i.frame_index, url=i.url, language=i.language)
            for i in items
            if i.state == "ready" and i.url
        ]
    return out
