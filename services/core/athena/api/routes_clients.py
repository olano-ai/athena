"""Clients (workspaces) and their files (ADR-0032, ADR-0054). Any signed-in staff member."""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.llm_help import with_llm
from athena.config import get_settings
from athena.db.tables import (
    AppUser,
    AuditEvent,
    Blob,
    BrandLibrary,
    Budget,
    Campaign,
    PipelineRun,
    Upload,
    Workspace,
)
from athena.ingest.documents import MIME, UnsupportedFile, read_document
from athena.llm import call_structured, quote_untrusted
from athena.llm.gateway import Meter
from athena.metering.ledger import month_key, workspace_month_spend
from athena.prompts.registry import get_prompt
from athena.schemas.api import (
    Client,
    ClientIn,
    ClientOverview,
    ClientPatch,
    FileInfo,
    FilePatch,
    Overview,
    PastedText,
    SignedUrl,
    StageAssignees,
    TidyRequest,
)
from athena.schemas.brand import SourceLink
from athena.schemas.brief import TidiedText
from athena.storage import get_store, put_blob
from athena.storage.blobs import BlobTooLarge, LocalStore, blob_key, check_local_signature
from athena.suggestions import _WAITING as WAITING_STATES  # pyright: ignore[reportPrivateUsage]

router = APIRouter(prefix="/api", tags=["clients"])

Purpose = Literal["brief", "feedback", "brand", "media"]


def tenant_uuid() -> uuid.UUID:
    return uuid.UUID(get_settings().tenant_id)


def find_client(db: Session, client_id: str) -> Workspace:
    try:
        cid = uuid.UUID(client_id)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such client.") from None
    ws = db.scalars(
        select(Workspace).where(Workspace.id == cid, Workspace.tenant_id == tenant_uuid())
    ).first()
    if ws is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such client.")
    return ws


def _out(db: Session, ws: Workspace) -> Client:
    files = db.scalar(select(func.count()).select_from(Upload).where(Upload.workspace_id == ws.id)) or 0
    return Client(
        id=str(ws.id),
        name=ws.name,
        website_url=ws.website_url,
        instagram=ws.instagram,
        facebook=ws.facebook,
        notes=ws.notes,
        round_allowance=ws.round_allowance,
        round_outcome=ws.round_outcome,  # type: ignore[arg-type]
        client_review=ws.client_review,  # type: ignore[arg-type]
        auto_gate1=ws.auto_gate1,
        auto_gate1_hours=ws.auto_gate1_hours,
        auto_gate2=ws.auto_gate2,
        auto_regenerate=ws.auto_regenerate,
        languages=list(ws.languages or []),  # type: ignore[arg-type]
        links=[SourceLink.model_validate(x) for x in ws.links or []],
        stage_assignees=StageAssignees.model_validate(ws.stage_assignees or {}),
        archived=ws.archived,
        created_by=ws.created_by,
        created_at=ws.created_at,
        files=files,
    )


def file_info(u: Upload, tenant_id: uuid.UUID | None = None) -> FileInfo:
    segs = u.segments or []
    thumb = None
    if tenant_id is not None and u.kind == "image":
        thumb = get_store().signed_url(blob_key(tenant_id, u.blob_sha256.hex()), seconds=900)
    preview = " ".join(s["text"] for s in segs)[:400]
    return FileInfo(
        id=str(u.id),
        filename=u.filename,
        kind=u.kind,  # type: ignore[arg-type]
        mime=u.mime,
        size=u.size,
        purpose=u.purpose,  # type: ignore[arg-type]
        refs=[s["ref"] for s in segs],
        preview=preview,
        rights_attested=u.rights_attested,
        shows_people=u.shows_people,
        people_consent=u.people_consent,
        tags=list(u.tags or []),
        offering=u.offering,
        thumb_url=thumb,
        source_url=u.source_url,
        uploaded_by=u.uploaded_by,
        created_at=u.created_at,
    )


@router.get("/clients", response_model=list[Client])
def list_clients(db: DbSession, _: SignedIn, archived: bool = False) -> list[Client]:
    rows = db.scalars(
        select(Workspace)
        .where(Workspace.tenant_id == tenant_uuid(), Workspace.archived.is_(archived))
        .order_by(Workspace.name)
    )
    return [_out(db, ws) for ws in rows]


@router.post("/clients", response_model=Client, status_code=status.HTTP_201_CREATED)
def create_client(body: ClientIn, db: DbSession, who: SignedIn) -> Client:
    exists = db.scalar(
        select(func.count())
        .select_from(Workspace)
        .where(Workspace.tenant_id == tenant_uuid(), func.lower(Workspace.name) == body.name.strip().lower())
    )
    if exists:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"There is already a client called {body.name.strip()}."
        )
    actor = actor_label(who)
    ws = Workspace(
        tenant_id=tenant_uuid(), created_by=actor, **body.model_dump() | {"name": body.name.strip()}
    )
    db.add(ws)
    db.flush()
    db.add(AuditEvent(actor=actor, action="client.create", target=str(ws.id), detail={"name": ws.name}))
    return _out(db, ws)


def _clean_assignees(db: Session, a: StageAssignees) -> dict[str, list[str]]:
    def ok(ids: list[str]) -> list[str]:
        out: list[str] = []
        for i in ids:
            try:
                u = db.get(AppUser, uuid.UUID(i))
            except ValueError:
                u = None
            if u is None or not u.is_active:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Pick people from the team list.")
            if i not in out:
                out.append(i)
        return out

    return {"internal": ok(a.internal), "client": ok(a.client)}


@router.get("/clients/{client_id}", response_model=Client)
def get_client(client_id: str, db: DbSession, _: SignedIn) -> Client:
    return _out(db, find_client(db, client_id))


@router.patch("/clients/{client_id}", response_model=Client)
def update_client(client_id: str, body: ClientPatch, db: DbSession, who: SignedIn) -> Client:
    ws = find_client(db, client_id)
    changes = body.model_dump(exclude_unset=True)
    for k, v in changes.items():
        if k == "languages":
            v = sorted(set(v or []), key=["zh", "ms", "ta"].index)
        if k == "stage_assignees":  # ADR-0042: only real, active staff
            v = _clean_assignees(db, StageAssignees.model_validate(v or {}))
        if k == "links":  # ADR-0072: full URLs, platform inferred unless chosen
            from athena.api.routes_competitors import tidy_link

            v = [tidy_link(SourceLink.model_validate(x)).model_dump() for x in v or []]
        setattr(ws, k, v.strip() if isinstance(v, str) else v)
    db.add(
        AuditEvent(
            actor=actor_label(who),
            action="client.update",
            target=str(ws.id),
            detail={"fields": sorted(changes)},
        )
    )
    db.flush()
    return _out(db, ws)


MAX_PIXELS = 80_000_000
MAX_SIDE = 6000


def _clean_image(data: bytes) -> tuple[bytes, str, int, int]:
    """Re-encode an image so hidden metadata (location, camera, comments) is dropped (ADR-0023)."""
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as im:
        fmt = (im.format or "PNG").upper()
        if im.width * im.height > MAX_PIXELS:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"This image is {im.width}×{im.height} pixels. Use one under 80 megapixels.",
            )
        if fmt == "GIF":
            return data, "image/gif", im.width, im.height  # keep animation as it is
        im = ImageOps.exif_transpose(im)
        if max(im.size) > MAX_SIDE:  # far beyond any post size; keeps memory and storage in check
            im.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        if fmt in ("JPEG", "MPO"):
            im.convert("RGB").save(out, "JPEG", quality=92, optimize=True)
            return out.getvalue(), "image/jpeg", im.width, im.height
        im.save(out, "PNG", optimize=True)
        return out.getvalue(), "image/png", im.width, im.height


@router.post("/clients/{client_id}/files", response_model=FileInfo, status_code=status.HTTP_201_CREATED)
def upload_file(
    client_id: str,
    db: DbSession,
    who: SignedIn,
    file: Annotated[UploadFile, File()],
    purpose: Annotated[Purpose, Form()],
    rights_attested: Annotated[bool, Form()] = False,
    shows_people: Annotated[bool | None, Form()] = None,
    people_consent: Annotated[bool, Form()] = False,
) -> FileInfo:
    # A plain def, so FastAPI runs it in a worker thread: reading a large PDF or re-encoding a photo
    # must never block the event loop (and with it every other request, health checks included).
    ws = find_client(db, client_id)
    data = file.file.read()
    name = (file.filename or "upload").split("/")[-1].split("\\")[-1][:255]
    try:
        kind, segments = read_document(data, name)
    except UnsupportedFile as exc:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"This is {exc}. Upload a PDF, PowerPoint, Word, email, image or video.",
        ) from exc
    width = height = None
    mime = MIME[kind]
    if kind == "image":
        if purpose == "media" and not rights_attested:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Confirm the client owns or licensed this image before adding it to the media library.",
            )
        data, mime, width, height = _clean_image(data)
        stem, dot, ext = name.rpartition(".")
        if dot and mime == "image/png" and ext.lower() in ("avif", "webp"):
            name = f"{stem}.png"  # stored as PNG, so it downloads and opens as one
    elif kind == "video":
        if purpose == "media" and not rights_attested:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Confirm the client owns or licensed this video before adding it to the media library.",
            )
        ct = file.content_type or ""
        mime = ct if ct.startswith("video/") else "video/mp4"
    try:
        blob = put_blob(db, data, mime, tenant_id=ws.tenant_id, width=width, height=height)
    except BlobTooLarge as exc:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, str(exc).capitalize() + ".") from exc
    actor = actor_label(who)
    up = Upload(
        workspace_id=ws.id,
        blob_sha256=blob.sha256,
        filename=name,
        kind=kind,
        mime=mime,
        size=blob.size,
        purpose=purpose,
        segments=[{"ref": s.ref, "text": s.text} for s in segments] or None,
        rights_attested=rights_attested,
        shows_people=shows_people,
        people_consent=bool(people_consent and shows_people),
        uploaded_by=actor,
    )
    db.add(up)
    db.flush()
    db.add(
        AuditEvent(
            actor=actor,
            action="file.upload",
            target=str(up.id),
            detail={"client": str(ws.id), "kind": kind, "purpose": purpose},
        )
    )
    return file_info(up, ws.tenant_id)


@router.get("/clients/{client_id}/files", response_model=list[FileInfo])
def list_files(client_id: str, db: DbSession, _: SignedIn, purpose: Purpose | None = None) -> list[FileInfo]:
    ws = find_client(db, client_id)
    q = select(Upload).where(Upload.workspace_id == ws.id).order_by(Upload.created_at.desc())
    if purpose:
        q = q.where(Upload.purpose == purpose)
    rows = list(db.scalars(q))
    repair_avif_uploads(db, ws, rows)
    return [file_info(u, ws.tenant_id) for u in rows]


def repair_avif_uploads(db: Session, ws: Workspace, rows: list[Upload]) -> None:
    """Fix, in place and once, any AVIF photo that was filed as a video (see _misfiled_avif)."""
    if any(_misfiled_avif(u) for u in rows):
        for u in rows:
            if _misfiled_avif(u):
                _repair_avif(db, ws, u)
        db.commit()


def _misfiled_avif(u: Upload) -> bool:
    """AVIF photos uploaded before 2026-11-09 were taken for videos (same container as MP4)."""
    return u.kind == "video" and u.filename.lower().endswith((".avif", ".avis"))


def _repair_avif(db: Session, ws: Workspace, u: Upload) -> None:
    """Re-read a misfiled AVIF as the photo it is: stored again as PNG, with its record corrected."""
    from athena.storage.blobs import BlobMissing

    try:
        data = get_store().get(blob_key(ws.tenant_id, u.blob_sha256.hex()))
        png, mime, width, height = _clean_image(data)
        blob = put_blob(db, png, mime, tenant_id=ws.tenant_id, width=width, height=height)
    except (BlobMissing, HTTPException, OSError, ValueError):
        return  # leave it as it was; the person can upload it again
    u.blob_sha256, u.kind, u.mime, u.size = blob.sha256, "image", mime, blob.size
    u.filename = u.filename.rsplit(".", 1)[0] + ".png"
    db.add(
        AuditEvent(actor="athena", action="file.repair_avif", target=str(u.id), detail={"to": "image/png"})
    )


def _upload(db: Session, file_id: str) -> Upload:
    try:
        fid = uuid.UUID(file_id)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such file.") from None
    up = db.get(Upload, fid)
    if up is None or find_client(db, str(up.workspace_id)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such file.")
    return up


@router.get("/blob", include_in_schema=False)
def local_blob(key: str, exp: int, sig: str, db: DbSession, name: str | None = None) -> Response:
    """Serve a file from the local store through a signed, short-lived link (no Spaces key set)."""
    store = get_store()
    if not isinstance(store, LocalStore) or not check_local_signature(key, exp, sig) or ".." in key:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This link has expired. Reload the page.")
    try:
        data = store.get(key)
    except FileNotFoundError:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "This file is gone: files are lost on redeploy until Spaces is set up."
        ) from None
    try:
        sha = bytes.fromhex(key.rsplit("/", 1)[-1])
    except ValueError:
        sha = b""
    mime = db.scalar(select(Blob.mime).where(Blob.sha256 == sha)) or "application/octet-stream"
    headers = {"Cache-Control": "private, max-age=600"}
    if name:
        headers["Content-Disposition"] = f'inline; filename="{name.replace(chr(34), "")}"'
    return Response(content=data, media_type=mime, headers=headers)


@router.patch("/files/{file_id}", response_model=FileInfo)
def update_file(file_id: str, body: FilePatch, db: DbSession, who: SignedIn) -> FileInfo:
    up = _upload(db, file_id)
    changes = body.model_dump(exclude_unset=True)
    if "tags" in changes:
        up.tags = sorted({t.strip().lower() for t in body.tags or [] if t.strip()})[:20]
    if "offering" in changes:
        up.offering = (body.offering or "").strip() or None
    if "shows_people" in changes:
        up.shows_people = body.shows_people
    if "people_consent" in changes:
        up.people_consent = bool(body.people_consent)
    if not up.shows_people:
        up.people_consent = False  # consent belongs to the people shown
    if "rights_attested" in changes:
        if up.purpose == "media" and not body.rights_attested:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Photos and videos in the media library need the rights confirmation. "
                "Delete the file instead.",
            )
        up.rights_attested = bool(body.rights_attested)
    db.add(AuditEvent(actor=actor_label(who), action="file.update", target=file_id, detail=changes))
    db.flush()
    return file_info(up, find_client(db, str(up.workspace_id)).tenant_id)


@router.get("/files/{file_id}/url", response_model=SignedUrl)
def file_url(file_id: str, db: DbSession, _: SignedIn) -> SignedUrl:
    up = _upload(db, file_id)
    ws = find_client(db, str(up.workspace_id))
    key = blob_key(ws.tenant_id, up.blob_sha256.hex())
    return SignedUrl(url=get_store().signed_url(key, seconds=900, filename=up.filename), expires_in=900)


@router.delete("/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_file(file_id: str, db: DbSession, who: SignedIn) -> None:
    up = _upload(db, file_id)
    db.delete(up)
    db.add(
        AuditEvent(
            actor=actor_label(who), action="file.delete", target=file_id, detail={"filename": up.filename}
        )
    )


@router.post("/clients/{client_id}/files/text", response_model=FileInfo, status_code=status.HTTP_201_CREATED)
def add_pasted_text(client_id: str, body: PastedText, db: DbSession, who: SignedIn) -> FileInfo:
    """Keep text copied from anywhere (an email thread, a chat, notes) as one of the client's files."""
    ws = find_client(db, client_id)
    data = body.text.encode("utf-8")
    blob = put_blob(db, data, "text/plain", tenant_id=ws.tenant_id)
    name = body.title.strip().replace("/", "-")[:240]
    up = Upload(
        workspace_id=ws.id,
        blob_sha256=blob.sha256,
        filename=name if name.lower().endswith(".txt") else f"{name}.txt",
        kind="text",
        mime="text/plain",
        size=blob.size,
        purpose=body.purpose,
        segments=[{"ref": "Pasted text", "text": body.text}],
        uploaded_by=actor_label(who),
    )
    db.add(up)
    db.flush()
    db.add(
        AuditEvent(
            actor=actor_label(who), action="file.paste", target=str(up.id), detail={"client": str(ws.id)}
        )
    )
    return file_info(up, ws.tenant_id)


TIDY_ESTIMATE_USD_MICROS = 30_000


@router.post("/clients/{client_id}/tidy", response_model=TidiedText)
def tidy_text(client_id: str, body: TidyRequest, db: DbSession, _: SignedIn) -> TidiedText:
    """Clean up pasted text (signatures, quoted replies, noise) for staff to check before saving."""
    ws = find_client(db, client_id)

    def call(meter: Meter) -> TidiedText:
        return call_structured(
            TidiedText,
            step="brief.tidy",
            prompt=get_prompt("brief.tidy"),
            user=quote_untrusted(body.text, source="Pasted text"),
            meter=meter,
            max_output_tokens=8000,
        ).value

    return with_llm(db, ws, TIDY_ESTIMATE_USD_MICROS, call, what="tidy the text")


@router.get("/overview", response_model=Overview)
def overview(db: DbSession, _: SignedIn) -> Overview:
    """Every client at a glance: what needs the team, campaigns and posts, this month's spend."""
    month = month_key(datetime.now(UTC))
    rows: list[ClientOverview] = []
    briefs_total = posts_total = gates_total = 0
    spend_total = 0
    budget_total: int | None = None
    clients = db.scalars(
        select(Workspace)
        .where(
            Workspace.tenant_id == tenant_uuid(),
            Workspace.archived.is_(False),
            Workspace.created_by.is_not(None),
        )
        .order_by(Workspace.name)
    ).all()
    for ws in clients:
        lib = db.get(BrandLibrary, ws.id)
        lib_run = db.scalars(
            select(PipelineRun.state)
            .where(PipelineRun.workspace_id == ws.id, PipelineRun.kind == "brand_library")
            .order_by(PipelineRun.created_at.desc())
            .limit(1)
        ).first()
        campaigns = db.scalars(
            select(Campaign).where(Campaign.workspace_id == ws.id, Campaign.deleted_at.is_(None))
        ).all()
        briefs = sum(1 for c in campaigns if c.status == "brief_draft")
        posts = (
            db.scalar(
                select(func.count())
                .select_from(PipelineRun)
                .where(
                    PipelineRun.workspace_id == ws.id,
                    PipelineRun.kind == "post_set",
                    PipelineRun.state == "review",
                )
            )
            or 0
        )
        run_ids = [c.run_id for c in campaigns if c.run_id is not None]
        gates = (
            int(
                db.scalar(
                    select(func.count())
                    .select_from(PipelineRun)
                    .where(PipelineRun.id.in_(run_ids), PipelineRun.state.in_(list(WAITING_STATES)))
                )
                or 0
            )
            if run_ids
            else 0
        )
        needs: list[str] = []
        if gates:
            needs.append(f"{gates} campaign{'s' if gates != 1 else ''} waiting for you")
        if lib_run == "awaiting_review":
            needs.append("Check the brand library")
        elif lib is None and lib_run not in ("created", "crawling", "measuring", "interpreting"):
            needs.append("Build the brand library")
        if briefs:
            needs.append(f"{briefs} brief{'s' if briefs != 1 else ''} to check")
        if posts:
            needs.append(f"{posts} post set{'s' if posts != 1 else ''} to review")
        working = lib_run in ("created", "crawling", "measuring", "interpreting")
        tone = "action" if needs else ("waiting" if working else "ok")
        if working:
            needs.append("Building the brand library…")
        spent = workspace_month_spend(db, ws.id, month)
        budget = db.scalar(
            select(Budget.amount_usd_micros).where(
                Budget.workspace_id == ws.id, Budget.scope == "workspace_month", Budget.period == month
            )
        )
        live = len(campaigns)
        rows.append(
            ClientOverview(
                id=str(ws.id),
                name=ws.name,
                website_url=ws.website_url,
                initial=(ws.name.strip()[:1] or "?").upper(),
                needs=needs or ["On track"],
                tone=tone,  # type: ignore[arg-type]
                detail=f"{live} campaign{'s' if live != 1 else ''}"
                + (" · brand library confirmed" if lib else ""),
                month_spend_usd=round(spent / 1_000_000, 2),
                month_budget_usd=round(budget / 1_000_000, 2) if budget is not None else None,
                gates_waiting=gates,
            )
        )
        gates_total += gates
        briefs_total += briefs
        posts_total += posts
        spend_total += spent
        if budget is not None:
            budget_total = (budget_total or 0) + budget
    # Clients that need someone first, then the rest by name.
    rows.sort(key=lambda r: (0 if r.tone == "action" else 1 if r.tone == "waiting" else 2, r.name.lower()))
    return Overview(
        month=month,
        clients=rows,
        need_you=sum(1 for r in rows if r.tone == "action"),
        briefs_to_check=briefs_total,
        posts_to_review=posts_total,
        gates_waiting=gates_total,
        month_spend_usd=round(spend_total / 1_000_000, 2),
        month_budget_usd=round(budget_total / 1_000_000, 2) if budget_total is not None else None,
    )
