"""Higgsfield preset and batch routes as steps (ADR-0048).

``generate_preset`` is called by ``image.generate`` when a spec carries a preset: one Marketing Studio
Image request makes the plate, which then goes through compositing, QA and the claims check like any
plate. ``preset.batch`` is a work item of its own: one Ads Studio request returns up to eight
candidate plates, kept as a PresetBatch; choosing one starts an ordinary picture from it. Both are
priced by Higgsfield's estimate endpoint, pass the budget checks first and are metered after the
outputs arrive (failed and moderated requests are not charged). Brand values, product photos and copy
are Athena's own; Higgsfield's brand kit and copy are never read.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from athena.artifacts import NewArtifact
from athena.db.tables import Campaign
from athena.generation import generation_config
from athena.llm.providers import ProviderFault
from athena.metering.ledger import check_campaign, check_workspace_month, month_key
from athena.orchestration.steps import StepContext, StepOutput, step
from athena.preset_routes import ads_brief, preset_config, render_batch, render_preset, renderer_name
from athena.scheduling import image_url
from athena.schemas.production import (
    BatchRequest,
    GenerationRecord,
    PostRequest,
    PresetBatch,
    PromptSpec,
)
from athena.storage import put_blob
from athena.tools import higgsfield_preset as hp


class PresetError(Exception):
    """A preset or batch stopped; the message says what to do and whether anything was charged."""


def _prompt(spec: PromptSpec) -> str:
    """The idea plus Athena's brand constraints, injected mechanically (ADR-0012)."""
    bc = spec.brand_constraints
    parts = [spec.idea or spec.subject]
    if bc is not None:
        if bc.palette:
            parts.append(
                "Brand colours: " + ", ".join(f"{p.name or p.role} {p.hex}" for p in bc.palette[:5]) + "."
            )
        if bc.visual_style:
            parts.append(bc.visual_style)
        parts += [f"Avoid: {d}" for d in bc.donts[:4]]
    parts.append("No text and no logos in the image; they are added afterwards.")
    if spec.safe_zones:
        parts.append("Keep clear: " + "; ".join(spec.safe_zones))
    return " ".join(p for p in parts if p)


def _guard(ctx: StepContext, estimate: int, ceiling: int | None, what: str) -> None:
    if ceiling is not None and estimate > ceiling:
        raise PresetError(
            f"{what} would cost about US${estimate / 1e6:.2f}, above the "
            f"US${ceiling / 1e6:.2f} ceiling. Nothing was made."
        )
    with ctx.sessions() as s:
        check = check_workspace_month(s, ctx.workspace_id, month_key(datetime.now(UTC)), estimate)  # type: ignore[arg-type]
        if not check.ok:
            raise PresetError(
                check.refusal() + f" {what} was not made; an admin can raise it in the console."
            )
        camp = s.scalars(select(Campaign).where(Campaign.run_id == ctx.run_id)).first()
        if camp is not None and not check_campaign(s, camp.workspace_id, camp.id, ctx.run_id, estimate).ok:
            raise PresetError(f"The campaign's budget is used up, so {what.lower()} was not made.")


def generate_preset(ctx: StepContext, spec: PromptSpec) -> tuple[GenerationRecord, bytes]:
    """One Marketing Studio Image request. Returns the record and the generated image's bytes."""
    block = spec.preset
    if block is None or not preset_config().enabled:
        raise PresetError("Templates are switched off, so nothing was made.")
    provider = hp.PRESET_PROVIDERS["higgsfield"]
    fam = preset_config().families[block.family]
    urls = [image_url(ctx.tenant_id, r.blob_sha256) for r in spec.references if r.role == "product"]
    body = render_preset(block, prompt=_prompt(spec), image_urls=urls)
    try:
        estimate = provider.estimate(fam.endpoint, dict(body))
    except ProviderFault as exc:
        raise PresetError(f"Higgsfield could not price this template ({exc}). Nothing was made.") from exc
    _guard(ctx, estimate, generation_config().ceilings.usd_micros(spec.purpose), "This template picture")
    started = time.monotonic()
    try:
        result = provider.run(fam.endpoint, body, ctx.call_key(f"preset:{spec.attempt}"))
    except hp.PresetRefused as exc:
        raise PresetError(f"{exc} Change the idea and try again. Nothing was charged.") from exc
    except ProviderFault as exc:
        raise PresetError(
            f"Higgsfield could not make this picture: {exc}. Nothing was charged. Try again."
        ) from exc
    ctx.meter(
        call_key=ctx.call_key(f"preset-cost:{spec.attempt}"),
        provider="higgsfield",
        endpoint=f"image/{fam.endpoint}",
        units=1,
        unit_type="image",
        cost_usd_micros=estimate,
        funding_source=spec.funding_source,
    )
    record = GenerationRecord(
        provider="higgsfield",
        model_id=f"preset:{block.preset_id}",
        renderer=renderer_name(),
        prompt=str(body[preset_config().families[block.family].fields["prompt"]]),
        size=block.ratio,
        quality="preset",
        references=len(urls),
        input_tokens=0,
        output_tokens=0,
        cost_usd_micros=estimate,
        funding_source=spec.funding_source,
        duration_ms=round((time.monotonic() - started) * 1000),
        attempt=spec.attempt,
        ai_persona=block.ai_persona,
    )
    return record, result.images[0]


@step("preset.batch", on_success="batch_ready", timeout_s=600)
def batch_step(ctx: StepContext) -> StepOutput:
    from athena.steps.production import _latest_for_item, prepare_plate  # pyright: ignore[reportPrivateUsage]

    mine = [
        a for a in ctx.run_artifacts("BatchRequest") if a.body.get("work_item_id") == str(ctx.work_item_id)
    ]
    if not mine:
        raise PresetError("The batch's request was not found.")
    req = BatchRequest.model_validate(mine[-1].body)
    if not preset_config().enabled:
        raise PresetError("Batches are switched off, so nothing was made.")
    src_id = uuid.UUID(req.source_item_id)
    spec_body = _latest_for_item(ctx, src_id, "PromptSpec")
    post = next(
        (
            PostRequest.model_validate(a.body)
            for a in ctx.run_artifacts("PostRequest")
            if a.body.get("work_item_id") == req.source_item_id
        ),
        None,
    )
    if spec_body is None or post is None:
        raise PresetError("The picture this batch is for was not found.")
    spec = PromptSpec.model_validate(spec_body)
    brief = ads_brief(
        idea=post.idea or post.text.headline,
        headline=post.text.headline,
        brand=spec.brand,
        brand_name=req.brand_name,
        audience=req.audience,
        offering=post.offering or "",
    )
    refs = [image_url(ctx.tenant_id, r.blob_sha256) for r in spec.references if r.role == "product"]
    body = render_batch(brief, count=req.count, image_urls=refs)
    fam = preset_config().families["ads_studio"]
    provider = hp.PRESET_PROVIDERS["higgsfield"]
    try:
        estimate = provider.estimate(fam.endpoint, dict(body))
    except ProviderFault as exc:
        raise PresetError(f"Higgsfield could not price this batch ({exc}). Nothing was made.") from exc
    _guard(ctx, estimate, None, "This batch")
    try:
        result = provider.run(fam.endpoint, body, ctx.call_key("batch"))
    except hp.PresetRefused as exc:
        raise PresetError(f"{exc} Change the idea and try again. Nothing was charged.") from exc
    except ProviderFault as exc:
        raise PresetError(
            f"Higgsfield could not make this batch: {exc}. Nothing was charged. Try again."
        ) from exc
    ctx.meter(
        call_key=ctx.call_key("batch-cost"),
        provider="higgsfield",
        endpoint=f"image/{fam.endpoint}",
        units=len(result.images),
        unit_type="image",
        cost_usd_micros=estimate,
        funding_source="agency",
    )
    shas: list[str] = []
    for data in result.images:
        plate_bytes, plate = prepare_plate(data, req.ratio, source="generated")
        with ctx.sessions.begin() as s:
            blob = put_blob(
                s, plate_bytes, "image/jpeg", tenant_id=ctx.tenant_id, width=plate.width, height=plate.height
            )
        shas.append(blob.hex)
    batch = PresetBatch(
        request_id=result.request_id,
        brief=brief,
        candidates=shas,
        cost_usd_micros=estimate,
        renderer=renderer_name(),
        source_item_id=req.source_item_id,
    )
    return StepOutput([NewArtifact(kind="PresetBatch", body=batch.model_dump(mode="json"))])
