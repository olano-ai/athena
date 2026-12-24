"""A client's layout kit (ADR-0040): which template families it uses, its defaults and signature."""

from __future__ import annotations

import contextlib
from collections import Counter
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from athena.api.deps import DbSession, SignedIn, actor_label
from athena.api.routes_clients import find_client
from athena.artifacts import NewArtifact, write_artifact
from athena.db.tables import Artifact, AuditEvent
from athena.layout_kits import MAX_SHARE, allowed, check_css, current_kit, kit_css
from athena.renderers.compose import families
from athena.schemas.api import LayoutFamily
from athena.schemas.brand import LayoutKit

router = APIRouter(prefix="/api", tags=["layouts"])
FORMATS = ("single_image", "carousel", "story_sequence")


class KitFamily(LayoutFamily):
    excluded: bool = False
    used_this_month: int = 0


class LayoutKitView(BaseModel):
    client_id: str
    version: int | None = None
    kit: LayoutKit
    families: list[KitFamily] = Field(default_factory=list[KitFamily])
    max_share: float = MAX_SHARE


def _usage(db: DbSession, workspace_id: object) -> Counter[str]:
    month = datetime.now(UTC).strftime("%Y-%m")
    latest: dict[str, dict[str, object]] = {}
    for a in db.scalars(
        select(Artifact)
        .where(Artifact.workspace_id == workspace_id, Artifact.kind == "Concept")
        .order_by(Artifact.created_at)
    ):
        latest[str(a.body.get("id"))] = a.body
    return Counter(
        str(b.get("template_family")) for b in latest.values() if str(b.get("date", "")).startswith(month)
    )


def _view(db: DbSession, client_id: str) -> LayoutKitView:
    ws = find_client(db, client_id)
    kit, art = current_kit(db, ws.id)
    used = _usage(db, ws.id)
    return LayoutKitView(
        client_id=str(ws.id),
        version=art.version if art else None,
        kit=kit,
        families=[
            KitFamily(
                name=f.name,
                version=f.version,
                label=f.label,
                description=f.description,
                ratios=list(f.ratios),
                excluded=f.name in kit.excluded,
                used_this_month=used.get(f.name, 0),
            )
            for f in families().values()
        ],
    )


@router.get("/clients/{client_id}/layout-kit", response_model=LayoutKitView)
def get_kit(client_id: str, db: DbSession, _: SignedIn) -> LayoutKitView:
    return _view(db, client_id)


@router.put("/clients/{client_id}/layout-kit", response_model=LayoutKitView)
def save_kit(client_id: str, body: LayoutKit, db: DbSession, who: SignedIn) -> LayoutKitView:
    """Save a new version of the client's kit. Posts already made keep their template."""
    ws = find_client(db, client_id)
    fams = families()
    unknown = [
        n
        for n in [*body.excluded, *body.defaults.values(), *([body.signature] if body.signature else [])]
        if n not in fams
    ]
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"No such template: {', '.join(sorted(set(unknown)))}."
        )
    if not allowed(body) or len(body.excluded) >= len(fams):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Keep at least one template.")
    bad = [f for f in [*body.defaults.values(), body.signature] if f and f in body.excluded]
    if bad:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"{bad[0]} is excluded, so it cannot be a default."
        )
    for fam_name, css in body.overrides.items():
        if fam_name not in fams:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"No such template: {fam_name}.")
        problem = check_css(css)
        if problem:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"The CSS for {fams[fam_name].label}: {problem}."
            )
    body = body.model_copy(
        update={"overrides": {k: v.strip() for k, v in body.overrides.items() if v.strip()}}
    )
    if any(k not in FORMATS for k in body.defaults):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Defaults are per format: single_image, carousel or story_sequence.",
        )
    _kit, old = current_kit(db, ws.id)
    actor = actor_label(who)
    write_artifact(
        db,
        NewArtifact(
            kind="LayoutKit", body=body.model_dump(mode="json"), lineage_id=old.lineage_id if old else None
        ),
        tenant_id=ws.tenant_id,
        producer=f"staff:{actor}",
        workspace_id=ws.id,
    )
    db.add(
        AuditEvent(
            actor=actor, action="layout_kit.save", target=str(ws.id), detail=body.model_dump(mode="json")
        )
    )
    db.commit()
    return _view(db, client_id)


# --- live previews (ADR-0040): each template with the client's brand on a neutral plate ---------

_PREVIEWS: dict[str, bytes] = {}  # a small in-process cache; a preview costs a browser render, no model
_PREVIEW_CACHE = 48


def _fixture_plate(w: int, h: int) -> bytes:
    """A soft, neutral gradient standing in for a photo, so the template and brand are what shows."""
    import io

    from PIL import Image, ImageDraw

    im = Image.new("RGB", (w, h), "#d8d2c8")
    draw = ImageDraw.Draw(im)
    for y in range(h):
        t = y / max(h - 1, 1)
        shade = tuple(int(a + (b - a) * t) for a, b in zip((222, 214, 202), (120, 108, 96), strict=True))
        draw.line([(0, y), (w, y)], fill=shade)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=80)
    return out.getvalue()


@router.get(
    "/clients/{client_id}/layout-kit/preview/{family}",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}},
)
def kit_preview(
    client_id: str, family: str, db: DbSession, _: SignedIn, ratio: str = "4:5", css: str | None = None
) -> Response:
    """The template as this client's posts would look: their colours, fonts, logo and kit CSS.

    ``css`` previews unsaved CSS from the kit editor; it is checked like a saved override."""
    import hashlib
    import json

    from athena.db.tables import BrandLibrary
    from athena.renderers.compose import render
    from athena.schemas.brand import BrandKit
    from athena.schemas.production import SIZES, TextLayers
    from athena.steps.production import brand_tokens
    from athena.storage import get_store
    from athena.storage.blobs import blob_key

    ws = find_client(db, client_id)
    fam = families().get(family)
    if fam is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such template.")
    if ratio not in fam.ratios or ratio not in SIZES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{fam.label} has no {ratio} version.")
    library = db.get(BrandLibrary, ws.id)
    kit = BrandKit.model_validate(db.get_one(Artifact, library.brand_kit_id).body) if library else None
    brand = brand_tokens(kit)
    extra = css if css is not None else kit_css(current_kit(db, ws.id)[0], fam.name)
    problem = check_css(extra)
    if problem:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"The CSS: {problem}.")
    text = TextLayers(
        headline=f"{ws.name[:40]}: your headline here",
        subline="A short line that backs it up",
        cta="Find out more",
        badge="New",
    )
    key = hashlib.sha256(
        json.dumps(
            [fam.name, fam.version, ratio, brand.model_dump(mode="json"), text.model_dump(), extra]
        ).encode()
    ).hexdigest()
    stored = f"{ws.tenant_id}/previews/{key}.png"  # rendered once, kept across restarts
    png = _PREVIEWS.get(key)
    if png is None:
        try:
            png = get_store().get(stored)
            _PREVIEWS[key] = png
        except Exception:  # not rendered yet (or the store lost it): render below
            png = None
    if png is None:
        logo = None
        if brand.logo_sha256 and brand.logo_mime:
            try:
                logo = (get_store().get(blob_key(ws.tenant_id, brand.logo_sha256)), brand.logo_mime)
            except Exception:  # a missing logo file (lost on redeploy, or gone from Spaces)
                logo = None  # never blocks a preview: it renders without the logo
        w, h = SIZES[ratio]
        png = render(fam, ratio, text, brand, (_fixture_plate(w, h), "image/jpeg"), logo, "en", extra).png
        if len(_PREVIEWS) >= _PREVIEW_CACHE:
            _PREVIEWS.pop(next(iter(_PREVIEWS)))
        _PREVIEWS[key] = png
        with contextlib.suppress(Exception):  # a store that cannot keep it only costs a re-render
            get_store().put(stored, png, "image/png")
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})
