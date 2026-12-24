"""The AI assistant's API (ADR-0035): each staff member's conversations (ADR-0066); bounded, metered turns."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, File, HTTPException, Request, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from athena.api.deps import DbSession, SignedIn
from athena.api.llm_help import with_llm
from athena.api.routes_clients import find_client, tenant_uuid
from athena.assistant import api_access
from athena.assistant import attachments as att
from athena.assistant.loop import HISTORY_MESSAGES, run_turn
from athena.auth.sessions import COOKIE_NAME
from athena.db.tables import (
    AppUser,
    AssistantAttachment,
    AssistantMessage,
    AssistantThread,
    AuditEvent,
    UsageEvent,
    Workspace,
)
from athena.llm.gateway import Meter
from athena.metering.ledger import month_key
from athena.schemas.assistant import (
    ALWAYS_CONFIRM,
    ChatAttachment,
    ChatMessage,
    ChatRequest,
    Choice,
    ContextUse,
    Proposal,
    ProposalOutcome,
    Thread,
    ThreadPatch,
    ThreadSummary,
    ToolRun,
)
from athena.storage.blobs import BlobTooLarge, blob_key, get_store, put_blob

router = APIRouter(prefix="/api/assistant", tags=["assistant"])

TURN_ESTIMATE_USD_MICROS = 250_000


def _mine(db: Session, user: AppUser):  # noqa: ANN202 (a select)
    return select(AssistantThread).where(
        AssistantThread.user_id == user.id,
        AssistantThread.tenant_id == tenant_uuid(),
        AssistantThread.deleted_at.is_(None),
    )


def _new_thread(db: Session, user: AppUser) -> AssistantThread:
    thread = AssistantThread(tenant_id=tenant_uuid(), user_id=user.id, workspace_id=None)
    db.add(thread)
    db.flush()
    return thread


def _thread(
    db: Session, user: AppUser, client_id: str | None, thread_id: str | None = None
) -> tuple[AssistantThread, Workspace | None]:
    """The conversation asked for, else the user's latest one, which follows them across pages
    (ADR-0056, ADR-0066). The client on screen still decides whose budget a turn is checked against,
    and goes to the model as page context."""
    ws = find_client(db, client_id) if client_id else None
    if thread_id:
        try:
            thread = db.get(AssistantThread, uuid.UUID(thread_id))
        except ValueError:
            thread = None
        if thread is None or thread.user_id != user.id or thread.deleted_at is not None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such conversation.")
        return thread, ws
    thread = db.scalars(_mine(db, user).order_by(AssistantThread.updated_at.desc()).limit(1)).first()
    return thread or _new_thread(db, user), ws


def _title(db: Session, thread: AssistantThread) -> str:
    """The user's title, else the start of the first question, else "New chat"."""
    if thread.title:
        return thread.title
    first = db.scalars(
        select(AssistantMessage.text)
        .where(
            AssistantMessage.thread_id == thread.id,
            AssistantMessage.role == "user",
            AssistantMessage.automatic.is_(False),
        )
        .order_by(AssistantMessage.created_at)
        .limit(1)
    ).first()
    if not first:
        return "New chat"
    words = " ".join(first.split())
    return words if len(words) <= 60 else words[:57].rsplit(" ", 1)[0] + "…"


def _attachment(a: dict[str, Any], tenant: uuid.UUID) -> ChatAttachment:
    url = None
    if a.get("sha256"):
        url = get_store().signed_url(blob_key(tenant, a["sha256"]), seconds=3600, filename=a["filename"])
    return ChatAttachment(
        id=a["id"],
        filename=a["filename"],
        kind=a["kind"],
        mime=a["mime"],
        size=a["size"],
        url=url,
        readable=bool(a.get("readable")),
    )


def _snapshot(f: AssistantAttachment) -> dict[str, Any]:
    return {
        "id": str(f.id),
        "filename": f.filename,
        "kind": f.kind,
        "mime": f.mime,
        "size": f.size,
        "sha256": f.blob_sha256.hex(),
        "readable": f.kind == "image" or bool(f.text),
    }


def _outcome_media(db: Session, m: AssistantMessage, tenant: uuid.UUID) -> list[ChatAttachment]:
    ids = (m.proposal or {}).get("outcome", {}).get("media_ids") or []
    out: list[ChatAttachment] = []
    for raw in ids[:10]:
        try:
            row = db.get(AssistantAttachment, uuid.UUID(str(raw)))
        except ValueError:
            row = None
        if row is not None and row.tenant_id == tenant:
            out.append(_attachment(_snapshot(row), tenant))
    return out


def _message(m: AssistantMessage, db: Session | None = None) -> ChatMessage:
    tenant = tenant_uuid()
    return ChatMessage(
        id=str(m.id),
        role=m.role,  # type: ignore[arg-type]
        text=m.text,
        tools=[ToolRun.model_validate(t) for t in m.tools or []],
        proposal=Proposal.model_validate(m.proposal) if m.proposal else None,
        attachments=[_attachment(a, tenant) for a in m.attachments or []],
        automatic=m.automatic,
        auto_apply=bool(m.proposal and m.proposal.get("auto_apply")),
        outcome=ProposalOutcome.model_validate(m.proposal["outcome"])
        if m.proposal and m.proposal.get("outcome")
        else None,
        outcome_media=_outcome_media(db, m, tenant) if db is not None else [],
        cost_usd=round(m.cost_usd_micros / 1_000_000, 4),
        input_tokens=m.input_tokens,
        choices=[Choice.model_validate(c) for c in m.choices or []],
        created_at=m.created_at.isoformat(),
    )


def _view(db: Session, thread: AssistantThread) -> Thread:
    rows = list(
        db.scalars(
            select(AssistantMessage)
            .where(AssistantMessage.thread_id == thread.id)
            .order_by(AssistantMessage.created_at)
            .limit(200)
        )
    )
    last = next((m.input_tokens for m in reversed(rows) if m.role == "assistant" and m.input_tokens), None)
    return Thread(
        id=str(thread.id),
        client_id=str(thread.workspace_id) if thread.workspace_id else None,
        title=_title(db, thread),
        messages=[_message(m, db) for m in rows],
        context=ContextUse(
            last_input_tokens=last,
            history_messages=HISTORY_MESSAGES,
            messages=len(rows),
            remembered=min(len(rows), HISTORY_MESSAGES),
        ),
    )


def _summary(db: Session, thread: AssistantThread, count: int, preview: str) -> ThreadSummary:
    words = " ".join(preview.split())
    return ThreadSummary(
        id=str(thread.id),
        title=_title(db, thread),
        messages=count,
        preview=words[:120],
        updated_at=thread.updated_at.isoformat(),
        created_at=thread.created_at.isoformat(),
    )


@router.get("/thread", response_model=Thread)
def get_thread(
    db: DbSession, who: SignedIn, client_id: str | None = None, thread_id: str | None = None
) -> Thread:
    """A conversation: the one asked for, else the latest (a new one if there is none)."""
    user, _ = who
    thread, _ws = _thread(db, user, client_id, thread_id)
    return _view(db, thread)


@router.delete("/thread", status_code=status.HTTP_204_NO_CONTENT)
def clear_thread(
    db: DbSession, who: SignedIn, client_id: str | None = None, thread_id: str | None = None
) -> None:
    """Empty a conversation, keeping it in the list."""
    user, _ = who
    thread, _ws = _thread(db, user, client_id, thread_id)
    for m in db.scalars(select(AssistantMessage).where(AssistantMessage.thread_id == thread.id)):
        db.delete(m)


@router.get("/threads", response_model=list[ThreadSummary])
def list_threads(db: DbSession, who: SignedIn) -> list[ThreadSummary]:
    """The user's conversations, most recent first (ADR-0066)."""
    user, _ = who
    threads = list(db.scalars(_mine(db, user).order_by(AssistantThread.updated_at.desc()).limit(100)))
    if not threads:
        return []
    ids = [t.id for t in threads]
    counts = dict(
        db.execute(
            select(AssistantMessage.thread_id, func.count())
            .where(AssistantMessage.thread_id.in_(ids))
            .group_by(AssistantMessage.thread_id)
        ).all()
    )
    last: dict[uuid.UUID, str] = {}
    for tid, text in db.execute(
        select(AssistantMessage.thread_id, AssistantMessage.text)
        .where(AssistantMessage.thread_id.in_(ids))
        .order_by(AssistantMessage.created_at)
    ).all():
        last[tid] = text
    return [_summary(db, t, int(counts.get(t.id, 0)), last.get(t.id, "")) for t in threads]


@router.post("/threads", response_model=Thread, status_code=status.HTTP_201_CREATED)
def new_thread(db: DbSession, who: SignedIn) -> Thread:
    """Start a new conversation. An empty latest one is reused rather than piling up empty chats."""
    user, _ = who
    latest = db.scalars(_mine(db, user).order_by(AssistantThread.updated_at.desc()).limit(1)).first()
    if latest is not None and latest.title is None:
        has = db.scalars(
            select(AssistantMessage.id).where(AssistantMessage.thread_id == latest.id).limit(1)
        ).first()
        if has is None:
            return _view(db, latest)
    return _view(db, _new_thread(db, user))


@router.patch("/threads/{thread_id}", response_model=ThreadSummary)
def rename_thread(thread_id: str, body: ThreadPatch, db: DbSession, who: SignedIn) -> ThreadSummary:
    user, _ = who
    thread, _ws = _thread(db, user, None, thread_id)
    thread.title = " ".join(body.title.split())[:120]
    db.flush()
    count = db.scalar(select(func.count()).where(AssistantMessage.thread_id == thread.id)) or 0
    return _summary(db, thread, int(count), "")


@router.delete("/threads/{thread_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_thread(thread_id: str, db: DbSession, who: SignedIn) -> None:
    """Delete a conversation: its messages go; the audit log keeps what was done."""
    user, _ = who
    thread, _ws = _thread(db, user, None, thread_id)
    for m in db.scalars(select(AssistantMessage).where(AssistantMessage.thread_id == thread.id)):
        db.delete(m)
    thread.deleted_at = datetime.now(UTC)


@router.put("/messages/{message_id}/outcome", response_model=ChatMessage)
def record_outcome(message_id: str, body: ProposalOutcome, db: DbSession, who: SignedIn) -> ChatMessage:
    """What became of a proposal: applied, cancelled or failed. Only the panel's owner records it."""
    user, _session = who
    try:
        m = db.get(AssistantMessage, uuid.UUID(message_id))
    except ValueError:
        m = None
    thread = db.get(AssistantThread, m.thread_id) if m else None
    if m is None or thread is None or thread.user_id != user.id or not m.proposal:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such proposal.")
    proposal = {**m.proposal, "outcome": body.model_dump()}
    m.proposal = proposal
    db.add(
        AuditEvent(
            actor=user.username,
            action=f"assistant.proposal.{body.status}",
            target=str(m.id),
            detail={"action": proposal.get("action"), "automatic": body.automatic},
        )
    )
    db.flush()
    return _message(m, db)


@router.post("/attachments", response_model=ChatAttachment, status_code=status.HTTP_201_CREATED)
def upload_attachment(db: DbSession, who: SignedIn, file: Annotated[UploadFile, File()]) -> ChatAttachment:
    """Keep a file for the next message. Any type; what Athena can read goes to the model as data."""
    user, _session = who
    data = file.file.read()
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "This file is empty.")
    name = (file.filename or "attachment").split("/")[-1].split("\\")[-1][:255]
    kind, mime, data, text = att.classify(data, name, file.content_type or "")
    try:
        blob = put_blob(db, data, mime, tenant_id=tenant_uuid())
    except BlobTooLarge as exc:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, str(exc).capitalize() + ".") from exc
    row = AssistantAttachment(
        tenant_id=tenant_uuid(),
        user_id=user.id,
        blob_sha256=blob.sha256,
        filename=name,
        kind=kind,
        mime=mime,
        size=blob.size,
        text=text,
    )
    db.add(row)
    db.flush()
    return _attachment(_snapshot(row), tenant_uuid())


def _attachments(db: Session, user: AppUser, ids: list[str]) -> list[AssistantAttachment]:
    out: list[AssistantAttachment] = []
    for i in dict.fromkeys(ids):
        try:
            row = db.get(AssistantAttachment, uuid.UUID(i))
        except ValueError:
            row = None
        if row is None or row.user_id != user.id or row.tenant_id != tenant_uuid():
            raise HTTPException(status.HTTP_404_NOT_FOUND, "An attachment is missing. Attach it again.")
        out.append(row)
    return out


def _replace_from(db: Session, thread: AssistantThread, message_id: str) -> None:
    """Retry or edit: drop this user message and everything after it in the thread."""
    try:
        mid = uuid.UUID(message_id)
    except ValueError:
        mid = None
    start = db.get(AssistantMessage, mid) if mid else None
    if start is None or start.thread_id != thread.id or start.role != "user":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That message is no longer in this conversation.")
    later = select(AssistantMessage).where(
        AssistantMessage.thread_id == thread.id, AssistantMessage.created_at >= start.created_at
    )
    for m in db.scalars(later):
        db.delete(m)
    db.flush()


def _may_auto_apply(p: Proposal) -> bool:
    """Auto mode (ADR-0056): named actions unless always confirmed; api_call only for harmless paths."""
    if p.action == "api_call":
        return api_access.auto_ok(str(p.args.get("method") or ""), str(p.args.get("path") or ""))
    return p.action not in ALWAYS_CONFIRM


@router.post("/chat", response_model=Thread)
def chat(body: ChatRequest, db: DbSession, who: SignedIn, request: Request) -> Thread:
    user, session = who
    # ADR-0079: api_read sends the person's own session, so their role and clients apply to it.
    cookie = request.cookies.get(COOKIE_NAME)
    thread, ws = _thread(db, user, body.context.client_id, body.thread_id)
    files = _attachments(db, user, body.file_ids)
    if body.replace_from:
        _replace_from(db, thread, body.replace_from)
    asked = AssistantMessage(
        thread_id=thread.id,
        role="user",
        text=body.message,
        attachments=[_snapshot(f) for f in files] or None,
        automatic=body.automatic,
    )
    db.add(asked)
    db.flush()
    thread_id, user_id, asked_id = thread.id, user.id, asked.id
    tenant = tenant_uuid()
    spent = [0]
    read = [0]  # the largest prompt of the turn: the context the answer used

    def counted(meter: Meter) -> Meter:
        def counting(label: str, model, tin: int, tout: int, cost: int) -> None:  # noqa: ANN001
            spent[0] += cost
            read[0] = max(read[0], tin)
            meter(label, model, tin, tout, cost)

        return counting  # type: ignore[return-value]

    def call(meter: Meter):  # noqa: ANN202
        u = db.get_one(AppUser, user_id)
        t = db.get_one(AssistantThread, thread_id)
        return run_turn(
            db,
            u,
            t,
            body.message,
            body.context,
            counted(meter),
            tenant,
            body.mode,
            files,
            asked_id,
            body.autonomy,
            cookie,
        )

    if ws is not None:
        outcome = with_llm(db, ws, TURN_ESTIMATE_USD_MICROS, call, what="answer")
    else:
        # No client on screen: no client budget to check; the call is still metered to the agency.
        from athena.llm.gateway import request_meter

        db.commit()
        meter = request_meter(tenant_id=tenant, workspace_id=None, key_prefix=f"assistant:{uuid.uuid4()}")
        try:
            u = db.get_one(AppUser, user_id)
            t = db.get_one(AssistantThread, thread_id)
            outcome = run_turn(
                db,
                u,
                t,
                body.message,
                body.context,
                counted(meter),
                tenant,
                body.mode,
                files,
                asked_id,
                body.autonomy,
                cookie,
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                status.HTTP_424_FAILED_DEPENDENCY, f"The assistant could not answer: {exc}"
            ) from exc
    thread = db.get_one(AssistantThread, thread_id)
    db.add(
        AssistantMessage(
            thread_id=thread.id,
            role="assistant",
            text=outcome.reply,
            tools=[t.model_dump() for t in outcome.tools] or None,
            proposal=(
                outcome.proposal.model_dump()
                | {"auto_apply": body.autonomy == "auto" and _may_auto_apply(outcome.proposal)}
                if outcome.proposal
                else None
            ),
            cost_usd_micros=spent[0],
            input_tokens=read[0] or None,
            choices=[c.model_dump() for c in outcome.choices] or None,
        )
    )
    thread.updated_at = datetime.now(UTC)
    db.add(
        AuditEvent(
            actor=f"{user.username} ({session.actor_note})" if session.actor_note else user.username,
            action="assistant.turn",
            target=str(thread.id),
            detail={
                "tools": [t.name for t in outcome.tools],
                "proposal": outcome.proposal.action if outcome.proposal else None,
            },
        )
    )
    db.flush()
    return _view(db, thread)


@router.get("/spend")
def assistant_spend(db: DbSession, _: SignedIn) -> dict[str, float]:
    """This month's assistant spend, for the panel's footer."""
    from sqlalchemy import func

    start = datetime.strptime(month_key(datetime.now(UTC)), "%Y-%m").replace(tzinfo=UTC)
    total = db.scalar(
        select(func.coalesce(func.sum(UsageEvent.cost_usd_micros), 0)).where(
            UsageEvent.endpoint.like("llm/%"), UsageEvent.at >= start, UsageEvent.idempotency_key.is_not(None)
        )
    )
    return {"month_usd": round(int(total or 0) / 1_000_000, 2)}
