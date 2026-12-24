"""Producing posts (ADR-0012, ADR-0013, ADR-0014, ADR-0037, ADR-0040, ADR-0047).

Work item path (machine ``work_item.image``):

- supplied photo:  ``spec.compile`` → ``media.prepare`` → ``qa.check``
- generated image: ``spec.compile`` → ``image.generate`` → ``qa.check``, then at most twice
  ``fix.patch`` → ``image.generate`` → ``qa.check``

``spec.compile`` makes a PromptSpec. For a supplied photo there is no model call: the photo is a
``plate`` reference. For a generated image one T2 call (``spec.compile``) decides the scene; brand
constraints, product references and the template's safe zone are merged mechanically afterwards.
``image.generate`` routes to the first image model under the purpose's cost ceiling, renders the spec
with that model's pure renderer, calls the metered transport, then crops and composites exactly as
a supplied plate is. ``qa.check`` runs the deterministic checks; a failing generated plate goes
through ``fix.patch`` (field patches, a switch of provider on the second retry) at most twice.
"""

from __future__ import annotations

import io
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from PIL import Image, ImageFilter, ImageOps, ImageStat
from sqlalchemy import select
from sqlalchemy.orm import Session

from athena import consent
from athena.artifacts import NewArtifact
from athena.db.tables import (
    Artifact,
    BrandLibrary,
    Campaign,
    Provenance,
    StepRun,
    Upload,
    WorkItem,
    Workspace,
)
from athena.generation import generation_config
from athena.llm import call_structured, quote_untrusted, step_meter
from athena.llm.providers import ProviderFault
from athena.llm.routing import ModelRef, get_routing
from athena.metering.ledger import check_campaign, check_workspace_month, month_key
from athena.orchestration import engine
from athena.orchestration.definitions import qa_failure_event
from athena.orchestration.steps import StepContext, StepOutput, step
from athena.prompts.registry import get_prompt
from athena.qa import critic
from athena.qa.palette import delta_e_2000, hex_to_rgb, palette_distance, rgb_to_lab, zone_clutter
from athena.renderers.compose import Family, families, render
from athena.renderers.image_prompts import RENDERERS, ImageRequest, Unrenderable
from athena.scheduling import image_url
from athena.schemas.brand import BrandKit, OfferingKit
from athena.schemas.production import (
    SIZES,
    Asset,
    AssetSet,
    BrandConstraints,
    BrandTokens,
    Defect,
    GenerationRecord,
    PaletteEntry,
    PostRequest,
    PreparedPlate,
    PromptSpec,
    QACheck,
    QAReport,
    Reference,
    SceneSpec,
    SetFrame,
    current_requests,
)
from athena.similarity import dhash
from athena.storage import get_store, put_blob
from athena.storage.blobs import BlobMissing, blob_key
from athena.tools import image_gen

MIN_SCALE = 0.6  # a crop smaller than 60 % of the output size is too soft to post


class ProductionError(Exception):
    pass


# --- reading this work item's artifacts --------------------------------------------------------


def _item_artifacts(ctx: StepContext, kind: str) -> list[Artifact]:
    """Artifacts of this kind written by steps of this work item (or for it, like PostRequest)."""
    with ctx.sessions() as s:
        by_step = list(
            s.scalars(
                select(Artifact)
                .join(Provenance, Provenance.artifact_id == Artifact.artifact_id)
                .join(StepRun, StepRun.id == Provenance.step_run_id)
                .where(
                    Artifact.run_id == ctx.run_id,
                    Artifact.kind == kind,
                    StepRun.work_item_id == ctx.work_item_id,
                )
                .order_by(Artifact.created_at)
            )
        )
        if by_step:
            return by_step
        rows = s.scalars(
            select(Artifact)
            .where(Artifact.run_id == ctx.run_id, Artifact.kind == kind)
            .order_by(Artifact.created_at)
        )
        return [a for a in rows if a.body.get("work_item_id") == str(ctx.work_item_id)]


def _latest_for_item(ctx: StepContext, item_id: uuid.UUID, kind: str) -> dict[str, Any] | None:
    """The newest artifact of a kind written by another work item's steps (a carousel's frame 1)."""
    with ctx.sessions() as s:
        art = s.scalars(
            select(Artifact)
            .join(Provenance, Provenance.artifact_id == Artifact.artifact_id)
            .join(StepRun, StepRun.id == Provenance.step_run_id)
            .where(StepRun.work_item_id == item_id, Artifact.kind == kind)
            .order_by(Artifact.created_at.desc())
            .limit(1)
        ).first()
        return dict(art.body) if art is not None else None


def _one(ctx: StepContext, kind: str) -> dict[str, Any]:
    found = _item_artifacts(ctx, kind)
    if not found:
        raise ProductionError(f"no {kind} for this work item")
    return found[-1].body


def _blob(
    ctx: StepContext, sha_hex: str, what: str = "A stored file", fix: str = "", spent: bool = False
) -> bytes:
    """A stored file's bytes. A file the store no longer has stops the item with a message staff can act
    on, instead of the storage provider's error (e.g. "NoSuchKey")."""
    try:
        return get_store().get(blob_key(ctx.tenant_id, sha_hex))
    except BlobMissing:
        cost = "" if spent else " Nothing was made or spent."
        raise ProductionError(
            f"{what} is missing from file storage.{cost} It was probably uploaded before file storage was "
            f"set up, and lost when the app was redeployed. {fix or 'Upload it again and retry.'}"
        ) from None


LOGO_GONE = (
    "The brand logo's file is missing from file storage (it was stored before file storage was set up "
    "and lost when the app was redeployed), and Athena could not fetch it again from the client's "
    "website. The picture itself was made. To fix it: on the client page, under Files, add the logo "
    'as Brand material with "logo" in its file name, then press Try again on this picture.'
)


def _logo(ctx: StepContext, sha_hex: str, mime: str) -> tuple[bytes, str]:
    """The logo's bytes. When the stored copy is gone, recover it instead of failing the picture: first
    from a logo file staff uploaded since, then from the address the brand library found it at."""
    try:
        return get_store().get(blob_key(ctx.tenant_id, sha_hex)), mime
    except BlobMissing:
        pass
    found = _recover_logo(ctx, sha_hex)
    if found is None:
        raise ProductionError(LOGO_GONE)
    return found


def _recover_logo(ctx: StepContext, sha_hex: str) -> tuple[bytes, str] | None:
    from athena.steps import brand_library as bl
    from athena.tools.fetch import FetchBlocked, FetchFailed

    with ctx.sessions.begin() as s:
        uploads = s.scalars(
            select(Upload)
            .where(Upload.workspace_id == ctx.workspace_id, Upload.purpose == "brand", Upload.kind == "image")
            .order_by(Upload.created_at.desc())
        ).all()
        for u in uploads:
            if "logo" not in u.filename.lower():
                continue
            try:
                return get_store().get(blob_key(ctx.tenant_id, u.blob_sha256.hex())), u.mime
            except BlobMissing:
                continue
        kits = s.scalars(
            select(Artifact)
            .where(Artifact.workspace_id == ctx.workspace_id, Artifact.kind == "BrandKit")
            .order_by(Artifact.created_at.desc())
        ).all()
        sources = [
            str(k.body["logo"]["source_url"])
            for k in kits
            if isinstance(k.body.get("logo"), dict)
            and str(k.body["logo"].get("source_url") or "").startswith(("http://", "https://"))
        ]
        for url in dict.fromkeys(sorted(sources, key=lambda u: 0 if sha_hex in u else 1)):
            try:
                r = bl.fetcher().get(url)
            except (FetchBlocked, FetchFailed):
                continue
            got = r.content_type.split(";")[0].strip().lower()
            if r.status >= 400 or got not in bl.LOGO_MIMES or not r.content:
                continue
            put_blob(s, r.content, got, tenant_id=ctx.tenant_id)  # stored again for the next picture
            return r.content, got
    return None


# --- mechanical brand injection (ADR-0012) ------------------------------------------------------


def brand_tokens(kit: BrandKit | None) -> BrandTokens:
    """BrandKit → template tokens for the compositor. No LLM involved."""
    if kit is None:
        return BrandTokens()
    by_role: dict[str, str] = {}
    for c in kit.colours:
        by_role.setdefault(c.role, c.hex)
    fonts = {f.role: f for f in kit.fonts}
    heading = fonts.get("heading") or fonts.get("body")
    body = fonts.get("body") or fonts.get("heading")
    defaults = BrandTokens()
    return BrandTokens(
        primary=by_role.get("primary", defaults.primary),
        secondary=by_role.get("secondary")
        or by_role.get("neutral")
        or by_role.get("background")
        or "#f4f1ec",
        accent=by_role.get("accent") or by_role.get("secondary") or defaults.accent,
        background=by_role.get("background", "#ffffff"),
        text=by_role.get("text", "#1a1a1a"),
        heading_font=heading.family if heading else defaults.heading_font,
        body_font=body.family if body else defaults.body_font,
        google_fonts=sorted({f.family for f in kit.fonts if f.google_font}),
        logo_sha256=kit.logo.blob_sha256 if kit.logo and kit.logo.blob_sha256 else None,
        logo_mime=kit.logo.mime if kit.logo and kit.logo.blob_sha256 else None,
    )


# Plain names an image model understands better than hex alone. Nearest by CIEDE2000.
COLOUR_NAMES: dict[str, str] = {
    "#ffffff": "white",
    "#000000": "black",
    "#808080": "grey",
    "#f5f0e6": "cream",
    "#c8a165": "sand",
    "#8b5a2b": "brown",
    "#b5452b": "terracotta",
    "#d62828": "red",
    "#f28c28": "orange",
    "#f0c419": "yellow",
    "#2a9d8f": "teal",
    "#1b7f3b": "green",
    "#6b8e23": "olive",
    "#1d3557": "navy",
    "#2e6fd1": "blue",
    "#7b2cbf": "purple",
    "#e75480": "pink",
    "#b76e79": "rose",
}


def colour_name(hex_: str) -> str:
    lab = rgb_to_lab(hex_to_rgb(hex_))
    best = min(COLOUR_NAMES, key=lambda h: delta_e_2000(lab, rgb_to_lab(hex_to_rgb(h))))
    return COLOUR_NAMES[best]


def brand_constraints(kit: BrandKit | None) -> BrandConstraints:
    """BrandKit → the constraints every generated image carries. Deterministic; never LLM-authored."""
    if kit is None:
        return BrandConstraints()
    palette = [
        PaletteEntry(hex=c.hex, role=c.role, name=colour_name(c.hex))
        for c in kit.colours
        if c.role in ("primary", "secondary", "accent")
    ]
    return BrandConstraints(
        palette=palette,
        visual_style=kit.visual_style[:400],
        dos=[d[:120] for d in kit.dos[:12]],
        donts=[d[:120] for d in kit.donts[:12]],
    )


# --- spec.compile -----------------------------------------------------------------------------


def _library(ctx: StepContext) -> tuple[BrandKit | None, list[OfferingKit], int | None]:
    with ctx.sessions() as s:
        library = s.get(BrandLibrary, ctx.workspace_id)
        if library is None:
            return None, [], None
        kit = BrandKit.model_validate(s.get_one(Artifact, library.brand_kit_id).body)
        offerings = [
            OfferingKit.model_validate(s.get_one(Artifact, uuid.UUID(oid)).body)
            for oid in library.offering_ids
        ]
        return kit, offerings, library.version


def _upload(ctx: StepContext, file_id: str, *, what: str) -> Upload:
    with ctx.sessions() as s:
        try:
            upload = s.get(Upload, uuid.UUID(file_id))
        except ValueError:
            upload = None
        if upload is None or upload.workspace_id != ctx.workspace_id or upload.kind != "image":
            raise ProductionError(f"{what} was not found for this client")
        s.expunge(upload)
        return upload


def _layout_css(ctx: StepContext, family: str) -> str:
    """The client's extra CSS for this family from its current kit, pinned into the spec (ADR-0040)."""
    from athena.layout_kits import current_kit, kit_css

    with ctx.sessions() as s:
        return kit_css(current_kit(s, ctx.workspace_id)[0], family)


def _workspace_name(ctx: StepContext) -> str:
    with ctx.sessions() as s:
        ws = s.get(Workspace, ctx.workspace_id)
        return ws.name if ws else "the client"


def compile_context(
    req: PostRequest,
    family: Family,
    kit: BrandKit | None,
    offering: OfferingKit | None,
    styles: int = 0,
) -> str:
    """The user message for spec.compile: staff's words plainly, the client's material quoted."""
    text = req.text
    lines = [
        f"Idea from the agency: {req.idea}",
        f"Format: {req.ratio}. Purpose: {req.purpose}.",
        f"Template: {family.label}. {family.plate_hint}".strip(),
        (
            f"The headline will be placed on {family.keep_clear}; keep that area plain."
            if family.keep_clear
            else "The text sits outside the photo, so the whole picture may carry detail."
        ),
        f"Text that will be placed on the post: headline “{text.headline}”"
        + (f", supporting line “{text.subline}”" if text.subline else "")
        + (f", button “{text.cta}”" if text.cta else "")
        + ".",
    ]
    products = len(req.product_file_ids) - styles
    if products > 0:
        lines.append(
            f"{products} photo(s) of the product are attached as references; the image must "
            "show this product as it is."
        )
    if styles:
        lines.append(
            f"{styles} picture(s) are attached as a style reference (ADR-0060): take their look, light and "
            "composition, not their brand, logo, text or products."
        )
    client_material: list[str] = []
    if kit is not None:
        if kit.visual_style:
            client_material.append(f"Visual style: {kit.visual_style}")
        if kit.dos:
            client_material.append("Does: " + "; ".join(kit.dos))
        if kit.donts:
            client_material.append("Does not: " + "; ".join(kit.donts))
    if offering is not None:
        client_material.append(
            f"Product or service: {offering.name}"
            + (f" ({offering.category})" if offering.category else "")
            + f". {offering.description}"
            + (f" Price as shown: {offering.price}." if offering.price else "")
        )
    elif req.offering:
        client_material.append(f"Product or service named by staff: {req.offering}")
    if client_material:
        lines.append(quote_untrusted("\n".join(client_material), source="brand library"))
    return "\n".join(lines)


@step("spec.compile", on_success=None)
def compile_step(ctx: StepContext) -> StepOutput:
    req = PostRequest.model_validate(_one(ctx, "PostRequest"))
    family = families().get(req.family)
    if family is None or req.ratio not in family.ratios:
        raise ProductionError(f"template {req.family!r} does not offer {req.ratio}")
    kit, offerings, version = _library(ctx)
    common = {
        "aspect_ratio": req.ratio,
        "text_layers": req.text,
        "language": req.language,
        "template_family": family.name,
        "template_version": family.version,
        "brand": brand_tokens(kit),
        "brand_library_version": version,
        "layout_css": _layout_css(ctx, family.name),
    }
    if req.source == "photo":
        if not req.file_id:
            raise ProductionError("no photo was chosen")
        upload = _upload(ctx, req.file_id, what="the photo")
        plate = Reference(blob_sha256=upload.blob_sha256.hex(), mime=upload.mime, role="plate")
        spec = PromptSpec(media_source="supplied", references=[plate], **common)  # type: ignore[arg-type]
        return StepOutput(
            [NewArtifact(kind="PromptSpec", body=spec.model_dump(mode="json"))], event="spec_ready_supplied"
        )

    if req.source == "plate":
        # Re-lay out an existing plate with new text or another template: no model call, no spend.
        if not req.plate_sha256:
            raise ProductionError("no picture to re-lay out")
        plate = Reference(blob_sha256=req.plate_sha256, mime="image/jpeg", role="plate", note="derived")
        spec = PromptSpec(media_source="supplied", references=[plate], **common)  # type: ignore[arg-type]
        return StepOutput(
            [NewArtifact(kind="PromptSpec", body=spec.model_dump(mode="json"))], event="spec_ready_supplied"
        )

    if req.source == "edit":
        # Edit with AI on an image: the previous picture is the base, its art direction is kept, and
        # the instruction is the change (ADR-0054). No compile call; the edit itself is metered.
        if not req.plate_sha256 or not req.supersedes or not req.edit_instruction.strip():
            raise ProductionError("an image edit needs the picture and what to change")
        prev_body = _latest_for_item(ctx, uuid.UUID(req.supersedes), "PromptSpec")
        prev = PromptSpec.model_validate(prev_body) if prev_body else None
        base = Reference(
            blob_sha256=req.plate_sha256, mime="image/jpeg", role="edit", note="the current picture"
        )
        keep = [r for r in (prev.references if prev else []) if r.role == "product"]
        with ctx.sessions() as s:  # ADR-0024: the photo behind this picture may show people
            names = consent.photos_without_consent(
                s, ctx.workspace_id, [r.blob_sha256 for r in (prev.references if prev else [])]
            )
        if names:
            raise ProductionError(consent.message(names, "an AI edit"))
        subject = f"The same picture as image 1, with this change: {req.edit_instruction.strip()}"
        spec = PromptSpec(
            media_source="generated",
            purpose="final",
            references=[base, *keep],
            idea=req.edit_instruction.strip(),
            subject=subject[:300],
            scene=prev.scene if prev else "",
            composition=prev.composition if prev else "",
            lighting=prev.lighting if prev else "",
            style=prev.style if prev else "",
            mood=prev.mood if prev else "",
            avoid=prev.avoid if prev else [],
            safe_zones=[family.keep_clear] if family.keep_clear else [],
            brand_constraints=brand_constraints(kit),
            funding_source=req.funding_source,
            funding_user_id=req.funding_user_id,
            **common,  # type: ignore[arg-type]
        )
        return StepOutput(
            [NewArtifact(kind="PromptSpec", body=spec.model_dump(mode="json"))], event="spec_ready_generated"
        )

    # Generated plate: one typed call decides the scene (ADR-0003); everything else is mechanical.
    offering = next((o for o in offerings if req.offering and o.name.lower() == req.offering.lower()), None)
    refs: list[Reference] = []
    for fid in req.product_file_ids:
        up = _upload(ctx, fid, what="a product photo")
        if up.shows_people and not up.people_consent:
            raise ProductionError(consent.message([up.filename], "an AI-made picture"))
        style = "competitor reference" in up.tags  # ADR-0060: take its look, not its content
        refs.append(
            Reference(
                blob_sha256=up.blob_sha256.hex(),
                mime=up.mime,
                role="style" if style else "product",
                note=(up.offering or ", ".join(up.tags[:3]) or "")[:160],
            )
        )
    if req.preset_id:  # ADR-0048: a template route, asked for by name; no scene call, Athena's own words
        return _preset_spec(ctx, req, refs, family, kit, common)
    lead_spec: PromptSpec | None = None
    if req.continuity_of:
        lead_id = uuid.UUID(req.continuity_of)
        plate = _latest_for_item(ctx, lead_id, "PreparedPlate")
        if plate is not None:
            refs.append(
                Reference(
                    blob_sha256=plate["blob_sha256"],
                    mime=plate.get("mime", "image/jpeg"),
                    role="continuity",
                    note="frame 1 of this carousel",
                )
            )
        lead = _latest_for_item(ctx, lead_id, "PromptSpec")
        lead_spec = PromptSpec.model_validate(lead) if lead is not None else None
    scene = call_structured(
        SceneSpec,
        step="spec.compile",
        prompt=get_prompt("spec.compile"),
        system_values={"client": _workspace_name(ctx)},
        user=compile_context(req, family, kit, offering, styles=sum(r.role == "style" for r in refs)),
        meter=step_meter(ctx),
        max_output_tokens=1500,
    ).value
    # Frames after the first share frame 1's look, injected mechanically (ADR-0038).
    same_look = lead_spec is not None and lead_spec.media_source == "generated"
    spec = PromptSpec(
        media_source="generated",
        purpose=req.purpose,
        references=refs,
        idea=req.idea,
        subject=scene.subject,
        scene=scene.scene,
        composition=scene.composition,
        lighting=lead_spec.lighting if same_look and lead_spec else scene.lighting,
        style=lead_spec.style if same_look and lead_spec else scene.style,
        mood=lead_spec.mood if same_look and lead_spec else scene.mood,
        avoid=scene.avoid,
        safe_zones=[family.keep_clear] if family.keep_clear else [],
        brand_constraints=brand_constraints(kit),
        funding_source=req.funding_source,
        funding_user_id=req.funding_user_id,
        **common,  # type: ignore[arg-type]
    )
    return StepOutput(
        [
            NewArtifact(kind="SceneSpec", body=scene.model_dump(mode="json")),
            NewArtifact(kind="PromptSpec", body=spec.model_dump(mode="json")),
        ],
        event="spec_ready_generated",
    )


def _preset_spec(
    ctx: StepContext,
    req: PostRequest,
    refs: list[Reference],
    family: Any,
    kit: BrandKit | None,
    common: dict[str, Any],
) -> StepOutput:
    from athena.preset_routes import RouteUnavailable, is_testimonial, resolve
    from athena.schemas.production import PresetBlock
    from athena.secrets import providers as creds

    with ctx.sessions() as s:
        key = creds.resolve(s, "higgsfield") is not None
    try:
        route = resolve("preset", req.preset_use, preset_id=req.preset_id, key_available=key)
    except RouteUnavailable as exc:
        raise ProductionError(f"{exc} Nothing was made or spent.") from exc
    assert route.preset is not None
    if req.funding_source != "agency":
        raise ProductionError(
            "Templates run on the agency's Higgsfield balance, not a personal plan. Nothing was spent."
        )
    if route.preset.ai_persona and is_testimonial(
        f"{req.text.headline} {req.text.subline or ''} {req.idea}"
    ):  # ADR-0048, ADR-0024: an AI persona never speaks as a customer
        raise ProductionError(
            "This template shows an AI persona, which cannot carry a customer's testimonial or quote. "
            "Reword the text, or choose another template. Nothing was made or spent."
        )
    spec = PromptSpec(
        media_source="generated",
        purpose=req.purpose,
        references=[r for r in refs if r.role == "product"],
        idea=req.idea,
        subject=req.idea[:300],
        safe_zones=[family.keep_clear] if family.keep_clear else [],
        brand_constraints=brand_constraints(kit),
        funding_source=req.funding_source,
        funding_user_id=req.funding_user_id,
        preset=PresetBlock(
            preset_id=route.preset.id,
            label=route.preset.label,
            use=req.preset_use,
            ratio=req.ratio,
            ai_persona=route.preset.ai_persona,
        ),
        **common,
    )
    return StepOutput(
        [NewArtifact(kind="PromptSpec", body=spec.model_dump(mode="json"))], event="spec_ready_generated"
    )


# --- media.prepare: crop, then composite ------------------------------------------------------


def smart_crop(img: Image.Image, ratio: str) -> tuple[int, int, int, int]:
    """The largest window of the ratio, slid to where the photo has the most detail, near the centre."""
    w, h = img.size
    tw, th = SIZES[ratio]
    target = tw / th
    if w / h > target:
        cw, ch = round(h * target), h
    else:
        cw, ch = w, round(w / target)
    if (cw, ch) == (w, h):
        return 0, 0, w, h
    small = img.convert("L").resize((max(1, w // 8), max(1, h // 8)))
    edges = small.filter(ImageFilter.FIND_EDGES)
    sw, sh = edges.size
    horizontal = cw < w
    span = (w - cw) if horizontal else (h - ch)
    best, best_score = span // 2, -1.0
    for i in range(21):
        off = round(span * i / 20)
        if horizontal:
            box = (off // 8, 0, min(sw, (off + cw) // 8), sh)
        else:
            box = (0, off // 8, sw, min(sh, (off + ch) // 8))
        region = edges.crop(box)
        energy = ImageStat.Stat(region).mean[0]
        centre_bias = 1 - 0.35 * abs(off - span / 2) / max(1, span / 2)
        score = energy * centre_bias
        if score > best_score:
            best, best_score = off, score
    return (best, 0, cw, ch) if horizontal else (0, best, cw, ch)


def prepare_plate(data: bytes, ratio: str, *, source: str = "uploaded") -> tuple[bytes, PreparedPlate]:
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    img = img.convert("RGB")
    x, y, cw, ch = smart_crop(img, ratio)
    tw, th = SIZES[ratio]
    out = img.crop((x, y, x + cw, y + ch)).resize((tw, th), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=92, optimize=True)
    return buf.getvalue(), PreparedPlate(
        blob_sha256="",
        mime="image/jpeg",
        width=tw,
        height=th,
        crop=(x, y, cw, ch),
        source_width=img.size[0],
        source_height=img.size[1],
        upscaled=cw < tw,
        plate_source=source,  # type: ignore[arg-type]
    )


def _composite(
    ctx: StepContext, spec: PromptSpec, plate_bytes: bytes, plate: PreparedPlate
) -> list[NewArtifact]:
    """Store the plate, lay the text and logo over it with the template, store the Asset."""
    logo = None
    if spec.brand.logo_sha256 and spec.brand.logo_mime:
        logo = _logo(ctx, spec.brand.logo_sha256, spec.brand.logo_mime)
    family = families()[spec.template_family]
    rendered = render(
        family,
        spec.aspect_ratio,
        spec.text_layers,
        spec.brand,
        (plate_bytes, "image/jpeg"),
        logo,
        spec.language,
        spec.layout_css,
    )
    with ctx.sessions.begin() as s:
        plate_blob = put_blob(
            s, plate_bytes, "image/jpeg", tenant_id=ctx.tenant_id, width=plate.width, height=plate.height
        )
        asset_blob = put_blob(
            s,
            rendered.png,
            "image/png",
            tenant_id=ctx.tenant_id,
            width=rendered.width,
            height=rendered.height,
        )
    plate.blob_sha256 = plate_blob.hex
    asset = Asset(
        blob_sha256=asset_blob.hex,
        width=rendered.width,
        height=rendered.height,
        aspect_ratio=spec.aspect_ratio,
        plate_source=plate.plate_source,
        plate_sha256=plate_blob.hex,
        template_family=family.name,
        template_version=family.version,
        layers={
            "text": spec.text_layers.model_dump(),
            "font_sizes": rendered.sizes,
            "colours": rendered.colours,
            "contrast": rendered.contrast_pairs,
            "logo": bool(logo),
        },
        overflow=rendered.overflow,
        attempt=spec.attempt,
        image_hash=dhash(rendered.png),
    )
    return [
        NewArtifact(kind="PreparedPlate", body=plate.model_dump(mode="json")),
        NewArtifact(kind="Asset", body=asset.model_dump(mode="json")),
    ]


@step("media.prepare", on_success="prepared", timeout_s=300)
def prepare_step(ctx: StepContext) -> StepOutput:
    spec = PromptSpec.model_validate(_one(ctx, "PromptSpec"))
    plate_ref = next(r for r in spec.references if r.role == "plate")
    source = "derived" if plate_ref.note == "derived" else "uploaded"
    photo = _blob(
        ctx, plate_ref.blob_sha256, "The photo for this post", "Upload the photo again in the client's files."
    )
    plate_bytes, plate = prepare_plate(photo, spec.aspect_ratio, source=source)
    return StepOutput(_composite(ctx, spec, plate_bytes, plate))


# --- image.generate: route → render → provider → crop → composite (ADR-0047, ADR-0012) --------


def _ensure_image_providers() -> None:
    if not image_gen.IMAGE_PROVIDERS:
        image_gen.register_defaults()


def candidate_models(spec: PromptSpec, models: list[ModelRef], *, attempt: int) -> list[ModelRef]:
    """The route's models in order; the second retry starts from the alternate (ADR-0014)."""
    cfg = generation_config().fix_loop
    if attempt >= cfg.switch_provider_on_attempt and len(models) > 1:
        return models[1:] + models[:1]
    return models


def render_for(spec: PromptSpec, model: ModelRef) -> ImageRequest:
    renderer = RENDERERS.get(model.provider)
    if renderer is None:
        raise Unrenderable(f"no renderer for {model.provider}")
    quality = generation_config().quality.get(model.provider)
    return renderer(spec, model, quality=quality) if quality else renderer(spec, model)


def _generate_on_plan(ctx: StepContext, spec: PromptSpec) -> StepOutput:
    """One picture on the signed-in person's own Higgsfield plan. If it fails nothing moves to the
    agency's account by itself (ADR-0028): the picture stops and says how to continue."""
    from athena import funding

    if not spec.funding_user_id:
        raise ProductionError(
            "The picture was set to use a Higgsfield plan, but not whose. Nothing was spent."
        )
    cap = funding.hf.config().plan_generation.max_calls_per_run
    with ctx.sessions() as s:
        used = funding.calls_this_run(s, ctx.run_id)
    if used >= cap:
        raise ProductionError(
            f"This run has already made {used} pictures on your Higgsfield plan, the most it may "
            f"({cap}). Nothing more was spent. Continue with the agency's account, or ask for a higher cap."
        )
    urls = [
        image_url(ctx.tenant_id, r.blob_sha256)
        for r in spec.references
        if r.role in ("product", "continuity")
    ]
    started = time.monotonic()
    try:
        with ctx.sessions.begin() as s:
            data = funding.generate_on_plan(
                s,
                uuid.UUID(spec.funding_user_id),
                prompt=funding.plan_prompt(spec),
                ratio=spec.aspect_ratio,
                image_urls=urls,
            )
    except funding.PlanFailed as exc:
        raise ProductionError(
            f"{exc} Nothing was charged to the agency, and Athena did not switch accounts. "
            "Reconnect or top up your Higgsfield plan and try again, "
            "or press “Continue with the agency's account”."
        ) from exc
    ctx.meter(  # a call on the person's own plan: credits are Higgsfield's unit, so no USD (ADR-0020)
        call_key=ctx.call_key(f"plan:{spec.attempt}"),
        provider="higgsfield_mcp",
        endpoint=f"tools/call:{funding.hf.config().plan_generation.image_tool}"[:120],
        units=1,
        unit_type="calls on the person's own plan",
        cost_usd_micros=0,
        funding_source="person_higgsfield",
    )
    plate_bytes, plate = prepare_plate(data, spec.aspect_ratio, source="generated")
    record = GenerationRecord(
        provider="higgsfield_mcp",
        model_id=funding.hf.config().plan_generation.image_tool,
        renderer="higgsfield_mcp_plan@1",
        prompt=funding.plan_prompt(spec),
        size=spec.aspect_ratio,
        quality="plan",
        references=len(urls),
        input_tokens=0,
        output_tokens=0,
        cost_usd_micros=0,
        funding_source="person_higgsfield",
        duration_ms=round((time.monotonic() - started) * 1000),
        attempt=spec.attempt,
    )
    arts = [NewArtifact(kind="GenerationRecord", body=record.model_dump(mode="json"))]
    return StepOutput(arts + _composite(ctx, spec, plate_bytes, plate))


@step("image.generate", on_success="generated", timeout_s=600)
def generate_step(ctx: StepContext) -> StepOutput:
    _ensure_image_providers()
    spec = PromptSpec.model_validate(_one(ctx, "PromptSpec"))
    if spec.media_source != "generated":
        raise ProductionError("this work item uses a supplied photo")
    if spec.funding_source == "person_higgsfield":  # ADR-0047, ADR-0074: the person's own plan, as chosen
        return _generate_on_plan(ctx, spec)
    if spec.funding_source != "agency":
        raise ProductionError(
            "A client-connected account was asked for, but none is connected yet (ADR-0028). "
            "Nothing was spent. Choose the agency's account."
        )
    if spec.preset is not None:  # ADR-0048: a template, not the model loop
        from athena.steps.preset import generate_preset

        record, data = generate_preset(ctx, spec)
        plate_bytes, plate = prepare_plate(data, spec.aspect_ratio, source="generated")
        arts = [NewArtifact(kind="GenerationRecord", body=record.model_dump(mode="json"))]
        return StepOutput(arts + _composite(ctx, spec, plate_bytes, plate))
    cfg = generation_config()
    ceiling = cfg.ceilings.usd_micros(spec.purpose)
    route = get_routing().route("image.generate", "IMAGE")
    references = [
        (
            _blob(
                ctx,
                r.blob_sha256,
                f"A reference photo ({r.note or r.role})",
                "Upload it again in the client's files, or make the post without it.",
            ),
            r.mime,
        )
        for r in spec.references
        if r.role != "plate"
    ]
    skipped: list[str] = []
    faults: list[str] = []
    result: image_gen.GeneratedImage | None = None
    chosen: tuple[ModelRef, ImageRequest] | None = None
    started = time.monotonic()
    for model in candidate_models(spec, route.models, attempt=spec.attempt):
        label = model.label or model.model_id
        try:
            request = render_for(spec, model)
        except Unrenderable as exc:
            skipped.append(f"{label}: {exc}")
            continue
        estimate = request.estimate_usd_micros(model)
        if estimate > ceiling:
            skipped.append(
                f"{label}: about US${estimate / 1e6:.3f} an image, above the {spec.purpose} ceiling of "
                f"US${ceiling / 1e6:.2f}"
            )
            continue
        with ctx.sessions() as s:
            check = check_workspace_month(s, ctx.workspace_id, month_key(datetime.now(UTC)), estimate)  # type: ignore[arg-type]
        if not check.ok:
            raise ProductionError(
                check.refusal() + " Nothing was generated; an admin can raise it in the console."
            )
        with ctx.sessions() as s:
            camp = s.scalars(select(Campaign).where(Campaign.run_id == ctx.run_id)).first()
            if (
                camp is not None
                and not check_campaign(s, camp.workspace_id, camp.id, ctx.run_id, estimate).ok
            ):
                raise ProductionError(
                    "The campaign's budget is used up, so nothing was generated. "
                    "An admin can raise it on the Spend page."
                )
        provider = image_gen.IMAGE_PROVIDERS.get(model.provider)
        if provider is None:
            skipped.append(f"{label}: no image transport for {model.provider}")
            continue
        try:
            result = provider.generate(request, references)
        except ProviderFault as exc:
            faults.append(f"{label}: {exc}")
            continue
        except image_gen.ImageRefused as exc:
            raise ProductionError(f"{exc} Change the idea and try again. Nothing was charged.") from exc
        chosen = (model, request)
        cost = model.cost_usd_micros(result.input_tokens, result.output_tokens, result.image_input_tokens)
        ctx.meter(
            call_key=ctx.call_key(f"image:{model.provider}/{model.model_id}:attempt{spec.attempt}"),
            provider=model.provider,
            endpoint=f"image/{model.model_id}",
            units=1,
            unit_type="image",
            cost_usd_micros=cost,
            funding_source=spec.funding_source,
        )
        break
    if result is None or chosen is None:
        why = "; ".join(faults + skipped) or "no image model is set up (Settings, Models)"
        raise ProductionError(f"No image model could make this picture: {why}")
    model, request = chosen
    duration_ms = round((time.monotonic() - started) * 1000)
    cost = model.cost_usd_micros(result.input_tokens, result.output_tokens, result.image_input_tokens)
    record = GenerationRecord(
        provider=model.provider,
        model_id=model.model_id,
        renderer=request.renderer,
        prompt=request.prompt,
        size=request.size,
        quality=request.quality,
        references=len(references),
        input_tokens=result.input_tokens + result.image_input_tokens,
        output_tokens=result.output_tokens,
        cost_usd_micros=cost,
        funding_source=spec.funding_source,
        duration_ms=duration_ms,
        attempt=spec.attempt,
        skipped=skipped + faults,
    )
    plate_bytes, plate = prepare_plate(result.data, spec.aspect_ratio, source="generated")
    arts = [NewArtifact(kind="GenerationRecord", body=record.model_dump(mode="json"))]
    arts += _composite(ctx, spec, plate_bytes, plate)
    return StepOutput(arts)


# --- fix.patch: deterministic field patches between retries (ADR-0014) -----------------------


def patch_spec(spec: PromptSpec, report: QAReport) -> PromptSpec:
    """Map defects to spec patches. Pure, so each retry's change is inspectable."""
    data = spec.model_dump()
    notes: list[str] = []
    codes = {d.code for d in report.defects if d.severity in ("major", "blocker")}
    palette = spec.brand_constraints.palette if spec.brand_constraints else []
    if "off_palette" in codes and palette:
        names = ", ".join(f"{c.name} {c.hex}" for c in palette)
        lead = spec.style + "; " if spec.style else ""
        data["style"] = (lead + f"colour-graded towards the brand palette ({names})")[:300]
        data["avoid"] = list(dict.fromkeys([*spec.avoid, "colours that clash with the brand palette"]))
        notes.append("Asked for the brand palette to lead the colour grading.")
    if "cluttered_safe_zone" in codes and spec.safe_zones:
        zone = " and ".join(spec.safe_zones)
        data["composition"] = (
            (spec.composition + " " if spec.composition else "")
            + f"Keep {zone} completely plain: a smooth, even surface or soft background, no objects there."
        )[:400]
        data["avoid"] = list(dict.fromkeys([*data["avoid"], f"any objects or detail in {zone}"]))
        notes.append(f"Moved all detail out of {zone}.")
    if "ai_look" in codes or "anatomy" in codes:
        base = data["style"] or "editorial photograph"
        data["style"] = (base + "; natural, documentary, unretouched")[:300]
        data["avoid"] = list(dict.fromkeys([*data["avoid"], "waxy skin", "warped hands", "over-smoothing"]))
        notes.append("Asked for a more natural, documentary look.")
    if "off_concept" in codes and spec.idea:
        data["subject"] = (spec.subject + f" Keep strictly to the idea: {spec.idea}")[:300]
        notes.append("Brought the picture back to the idea.")
    if "pseudo_logo" in codes or "text_mismatch" in codes:
        data["avoid"] = list(
            dict.fromkeys([*data["avoid"], "any logo, emblem, sign or lettering anywhere in the picture"])
        )
        notes.append("Asked again for no logos or lettering in the picture.")
    if "product_drift" in codes:
        data["avoid"] = list(
            dict.fromkeys([*data["avoid"], "changing the product's shape, label or colours"])
        )
        notes.append("Insisted the product stay as in the reference.")
    if not notes:
        notes.append("Tried again with the same decisions; the second retry switches model.")
    data["attempt"] = spec.attempt + 1
    data["fix_notes"] = [*spec.fix_notes, *notes]
    return PromptSpec.model_validate(data)


@step("fix.patch", on_success="fix_ready")
def fix_step(ctx: StepContext) -> StepOutput:
    spec = PromptSpec.model_validate(_one(ctx, "PromptSpec"))
    report = QAReport.model_validate(_one(ctx, "QAReport"))
    patched = patch_spec(spec, report)
    return StepOutput([NewArtifact(kind="PromptSpec", body=patched.model_dump(mode="json"))])


# --- qa.check (ADR-0014; reduced checks for supplied plates, ADR-0037) ------------------------


def _common_checks(spec: PromptSpec, asset: Asset) -> list[QACheck]:
    checks: list[QACheck] = []
    low = [
        p for p in asset.layers.get("contrast", [])  # type: ignore[union-attr]
        if float(p["ratio"]) < (3.0 if p.get("large") else 4.5)
    ]  # fmt: skip
    checks.append(
        QACheck(
            name="contrast",
            passed=not low,
            detail="Text passes WCAG contrast."
            if not low
            else "Low contrast: " + ", ".join(p["slot"] for p in low),
        )
    )
    checks.append(
        QACheck(
            name="text_fits",
            passed=not asset.overflow,
            detail="All text fits its slot."
            if not asset.overflow
            else f"Too long for this template: {', '.join(asset.overflow)}. "
            "Shorten it or pick another template.",
        )
    )
    checks.append(
        QACheck(
            name="logo",
            passed=True,
            advisory=True,
            detail="The client's logo is placed."
            if asset.layers.get("logo")
            else "No logo: add one to the brand library.",
        )
    )
    checks.append(
        QACheck(
            name="claims",
            passed=True,
            advisory=True,
            detail="Captions and on-picture text are checked against the claims register at Gate 1.",
        )
    )
    return checks


def supplied_qa(spec: PromptSpec, plate: PreparedPlate, asset: Asset, png: bytes) -> QAReport:
    checks: list[QACheck] = []
    tw, th = SIZES[spec.aspect_ratio]
    scale = min(plate.crop[2] / tw, plate.crop[3] / th)
    try:
        with Image.open(io.BytesIO(png)) as im:
            intact = im.size == (tw, th)
    except Exception:  # noqa: BLE001
        intact = False
    used = f"{plate.crop[2]}×{plate.crop[3]} px"
    if not intact:
        detail = "The file is damaged."
    elif scale < MIN_SCALE:
        detail = f"The photo is too small for {spec.aspect_ratio}: {used} used, {tw}×{th} px needed."
    elif scale < 1:
        detail = f"{used} of the photo, enlarged a little."
    else:
        detail = "Sharp enough for this format."
    checks.append(QACheck(name="technical", passed=intact and scale >= MIN_SCALE, detail=detail))
    checks.append(QACheck(name="palette", passed=True, advisory=True, detail="Advisory for supplied photos."))
    checks += _common_checks(spec, asset)
    defects = [
        Defect(code="too_small", severity="major", evidence=detail, fix_hint="escalate")
        for c in checks
        if c.name == "technical" and not c.passed
    ]
    return QAReport(passed=all(c.passed for c in checks if not c.advisory), checks=checks, defects=defects)


def generated_qa(
    spec: PromptSpec, plate: PreparedPlate, asset: Asset, plate_bytes: bytes, png: bytes
) -> QAReport:
    """ADR-0014 checks 1, 2 and 5 deterministically; 6 and 7 are advisory until their steps land."""
    cfg = generation_config().qa
    checks: list[QACheck] = []
    defects: list[Defect] = []
    tw, th = SIZES[spec.aspect_ratio]
    try:
        with Image.open(io.BytesIO(png)) as im:
            intact = im.size == (tw, th)
    except Exception:  # noqa: BLE001
        intact = False
    checks.append(
        QACheck(
            name="technical",
            passed=intact,
            detail=f"{plate.source_width}×{plate.source_height} px from the model, laid out at {tw}×{th}."
            if intact
            else "The file is damaged.",
        )
    )
    # 2. Palette distance, soft threshold.
    hexes = [c.hex for c in (spec.brand_constraints.palette if spec.brand_constraints else [])]
    score = palette_distance(plate_bytes, hexes)
    if score.delta_e is None:
        checks.append(
            QACheck(
                name="palette",
                passed=True,
                advisory=True,
                detail="No brand colours to compare with." if not hexes else "A mostly neutral picture.",
            )
        )
    else:
        far = score.delta_e > cfg.palette_delta_e_soft
        major = score.delta_e > cfg.palette_delta_e_major
        nearest = ", ".join(f"{a}→{b} ΔE {d}" for a, b, d in score.nearest[:3])
        checks.append(
            QACheck(
                name="palette",
                passed=not major,
                advisory=not major,
                score=score.delta_e,
                detail=(
                    f"Mean ΔE {score.delta_e} to the brand palette over "
                    f"{round(score.coloured_share * 100)}% of the picture ({nearest})."
                ),
            )
        )
        if far:
            defects.append(
                Defect(
                    code="off_palette",
                    severity="major" if major else "minor",
                    evidence=f"ΔE {score.delta_e}; nearest {nearest}",
                    fix_hint="spec_patch",
                )
            )
    # 5. Composition safety: the area the text will cover should be calm.
    clutter = zone_clutter(plate_bytes, spec.safe_zones[0]) if spec.safe_zones else None
    if clutter is None:
        checks.append(
            QACheck(
                name="composition", passed=True, advisory=True, detail="The text sits beside the picture."
            )
        )
    else:
        busy = clutter.ratio > cfg.safe_zone_edge_ratio and clutter.zone_edges >= cfg.safe_zone_edge_min
        checks.append(
            QACheck(
                name="composition",
                passed=not busy,
                score=round(clutter.ratio, 2),
                detail=f"Detail in {clutter.zone}: {round(clutter.ratio, 2)}× the picture's average."
                + (" Busy where the headline goes." if busy else " Calm enough for the headline."),
            )
        )
        if busy:
            defects.append(
                Defect(
                    code="cluttered_safe_zone",
                    severity="major",
                    evidence=f"edge density {round(clutter.ratio, 2)}× in {clutter.zone}",
                    fix_hint="spec_patch",
                )
            )
    checks += _common_checks(spec, asset)
    passed = all(c.passed for c in checks if not c.advisory)
    return QAReport(passed=passed, checks=checks, attempt=spec.attempt, defects=defects)


@step("qa.check", on_success=None)
def qa_step(ctx: StepContext) -> StepOutput:
    spec = PromptSpec.model_validate(_one(ctx, "PromptSpec"))
    plate = PreparedPlate.model_validate(_one(ctx, "PreparedPlate"))
    asset = Asset.model_validate(_one(ctx, "Asset"))
    png = _blob(ctx, asset.blob_sha256)
    supplied = spec.media_source == "supplied"
    if supplied:
        report = supplied_qa(spec, plate, asset, png)
    else:
        report = generated_qa(spec, plate, asset, _blob(ctx, plate.blob_sha256), png)
    arts: list[NewArtifact] = []
    if report.passed:  # ADR-0014: stop early on hard fails, so the critic is not paid for
        family = None
        if not supplied:
            gen = _item_artifacts(ctx, "GenerationRecord")
            if gen:
                g = GenerationRecord.model_validate(gen[-1].body)
                family = critic.family_of(g.provider, g.model_id)
        refs = [(_blob(ctx, r.blob_sha256), r.mime) for r in spec.references if r.role == "product"]
        verdict = critic.critique(
            spec, png, refs, client=_workspace_name(ctx), generator_family=family, meter=step_meter(ctx)
        )
        report.checks.append(verdict.check)
        report.defects += verdict.defects
        report.passed = all(c.passed for c in report.checks if not c.advisory)
        if not supplied:
            report.passed = report.passed and not any(
                d.severity in ("major", "blocker") for d in report.defects
            )
        if verdict.report is not None:
            arts.append(NewArtifact(kind="CriticReport", body=verdict.report.model_dump(mode="json")))
    else:
        report.checks.append(
            QACheck(
                name="vision_rubric",
                passed=True,
                advisory=True,
                detail="Not run: the checks above already failed, so the critic was not paid for.",
            )
        )
    blocked = any(d.severity == "blocker" for d in report.defects)
    if report.passed:
        event = "qa_pass"
    elif blocked:
        event = "qa_blocked"
    else:
        event = qa_failure_event(spec.attempt, supplied_plate=supplied)
    arts.insert(0, NewArtifact(kind="QAReport", body=report.model_dump(mode="json")))
    return StepOutput(arts, event=event)


# --- carousels: release later frames, then assemble and check the set (ADR-0038) ----------------


def release_frames(session: Session, item: WorkItem) -> list[uuid.UUID]:
    """When frame 1 settles, the frames waiting for its picture start."""
    if item.kind != "work_item.image":
        return []
    waiting: list[uuid.UUID] = []
    for art in session.scalars(
        select(Artifact).where(Artifact.run_id == item.run_id, Artifact.kind == "PostRequest")
    ):
        if art.body.get("continuity_of") != str(item.id):
            continue
        wid = uuid.UUID(str(art.body["work_item_id"]))
        state = session.scalar(select(WorkItem.state).where(WorkItem.id == wid))
        if state == "waiting":
            waiting.append(wid)
    return waiting


if release_frames not in engine.RELEASE_HOOKS:
    engine.RELEASE_HOOKS.append(release_frames)


def continuity_checks(frames: list[tuple[PostRequest, str, bytes | None]]) -> list[QACheck]:
    """Set-level checks: every frame made, frames close in colour, no repeated hook, one CTA at the end.
    Advisory: an outlier frame is named, the set is not failed (ADR-0038)."""
    from athena.qa.palette import dominant_colours

    checks: list[QACheck] = []
    missing = [str(r.frame_index + 1) for r, state, _ in frames if state != "ready"]
    checks.append(
        QACheck(
            name="all_frames",
            passed=not missing,
            advisory=True,
            detail="Every frame is ready."
            if not missing
            else f"Frame {', '.join(missing)} needs attention; the others are kept.",
        )
    )
    first = next((png for _, _, png in frames if png is not None), None)
    if first is not None:
        anchor = [d.hex for d in dominant_colours(first, count=6) if d.share >= 0.05]
        far: list[str] = []
        worst = 0.0
        for r, _, png in frames[1:]:
            if png is None:
                continue
            score = palette_distance(png, anchor)
            if score.delta_e is not None:
                worst = max(worst, score.delta_e)
                if score.delta_e > generation_config().qa.palette_delta_e_major:
                    far.append(str(r.frame_index + 1))
        checks.append(
            QACheck(
                name="continuity",
                passed=not far,
                advisory=True,
                score=round(worst, 1),
                detail="The frames share a palette."
                if not far
                else f"Frame {', '.join(far)} looks different from frame 1 (ΔE up to {round(worst, 1)}).",
            )
        )
    heads = [r.text.headline.strip().lower() for r, _, _ in frames]
    repeated = sorted({h for h in heads if heads.count(h) > 1})
    ctas = [r.frame_index for r, _, _ in frames if (r.text.cta or "").strip()]
    last = frames[-1][0].frame_index if frames else 0
    notes = []
    if repeated:
        notes.append("the same headline appears on more than one frame")
    if ctas and ctas != [last]:
        notes.append("the button should appear once, on the last frame")
    if not ctas:
        notes.append("no frame has a button; the last frame usually carries it")
    checks.append(
        QACheck(
            name="copy_flow",
            passed=not notes,
            advisory=True,
            detail="Each frame has its own headline and the last one carries the button."
            if not notes
            else "; ".join(notes).capitalize() + ".",
        )
    )
    return checks


@step("set.assemble", on_success="assembled")
def assemble_step(ctx: StepContext) -> StepOutput:
    """One AssetSet per post, ratio and language, frames in order, with the set checks for carousels.

    Never fails the run: a picture file that cannot be read (lost on redeploy) only skips the palette
    comparison for that frame.
    """
    requests = current_requests(
        [PostRequest.model_validate(a.body) for a in ctx.run_artifacts("PostRequest")]
    )
    groups: dict[tuple[str | None, str, str], list[PostRequest]] = {}
    for r in requests:
        groups.setdefault((r.concept_id, r.ratio, r.language), []).append(r)
    arts: list[NewArtifact] = []
    with ctx.sessions() as s:
        for (concept_id, ratio, language), reqs in groups.items():
            reqs.sort(key=lambda r: r.frame_index)
            frames: list[SetFrame] = []
            for_checks: list[tuple[PostRequest, str, bytes | None]] = []
            for r in reqs:
                wid = uuid.UUID(r.work_item_id)
                state = s.scalar(select(WorkItem.state).where(WorkItem.id == wid)) or "missing"
                asset = s.scalars(
                    select(Artifact)
                    .join(Provenance, Provenance.artifact_id == Artifact.artifact_id)
                    .join(StepRun, StepRun.id == Provenance.step_run_id)
                    .where(StepRun.work_item_id == wid, Artifact.kind == "Asset")
                    .order_by(Artifact.created_at.desc())
                    .limit(1)
                ).first()
                frames.append(
                    SetFrame(
                        index=r.frame_index,
                        work_item_id=r.work_item_id,
                        asset_artifact_id=str(asset.artifact_id) if asset is not None else None,
                        state=state,
                    )
                )
                plate = None
                if asset is not None:
                    plate_sha = str(asset.body.get("plate_sha256") or "")
                    try:
                        plate = _blob(ctx, plate_sha) if plate_sha else None
                    except Exception:  # the file is gone; the checks that need pixels skip this frame
                        plate = None
                for_checks.append((r, state, plate))
            carousel = len(reqs) > 1
            body = AssetSet(
                # Several 9:16 frames are a story sequence (ADR-0038); other multi-frame sets swipe.
                format=("story_sequence" if ratio == "9:16" else "carousel") if carousel else "single_image",
                aspect_ratio=ratio,  # type: ignore[arg-type]
                frames=frames,
                concept_id=concept_id,
                language=language,
                continuity=continuity_checks(for_checks) if carousel else [],
            )
            arts.append(NewArtifact(kind="AssetSet", body=body.model_dump(mode="json")))
    return StepOutput(arts)
