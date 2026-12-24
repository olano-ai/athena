"""Pictures and videos made outside a post (ADR-0058): from the assistant or the studio API.

    job = make_image(db, user, actor, prompt=..., ratio="4:5", purpose="draft", spend=Attribution(...))
    job = start_video(db, user, actor, image_id=..., prompt=..., duration=5, spend=...)
    job = refresh_video(db, job)   # one look at Higgsfield; stores the clip when it is ready
    price = price_video(db, user, image_id=..., prompt=..., duration=5)  # Higgsfield's own price

Spend is the agency's own by default; staff may attribute it to a client or a client's campaign, which
is only a label for tracking plus that client's (or campaign's) budget, if one is set. The agency's own
monthly cap, if set, applies to everything. Results are kept as assistant attachments, so the panel
shows them. Every provider call is metered with its attribution (ADR-0020). Video prices come from
Higgsfield's estimate for the exact request, never from a table of ours (ADR-0064).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from athena.config import get_settings
from athena.db.tables import AppUser, AssistantAttachment, Campaign, StudioJob, Upload, Workspace
from athena.llm.providers import ProviderFault
from athena.llm.routing import ModelRef, get_routing, models_file
from athena.metering.ledger import (
    BudgetCheck,
    Usage,
    capture,
    check_agency_month,
    check_campaign,
    check_workspace_month,
    month_key,
)
from athena.renderers.image_prompts import ImageRequest, Unrenderable, render_studio
from athena.storage.blobs import BlobMissing, blob_key, get_store, put_blob
from athena.tools import image_gen, video_gen

MAX_REFERENCES = 5


class StudioError(Exception):
    """Something staff can act on; the message says what and whether anything was spent."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Attribution:
    """Whose work this spend is for: the agency (both None), a client, or a client's campaign."""

    workspace: Workspace | None = None
    campaign: Campaign | None = None

    @property
    def label(self) -> str:
        if self.campaign is not None and self.workspace is not None:
            return f"{self.workspace.name}, {self.campaign.name}"
        return self.workspace.name if self.workspace is not None else "the agency"


def _tenant() -> uuid.UUID:
    return uuid.UUID(get_settings().tenant_id)


def check_budget(db: Session, spend: Attribution, estimate: int) -> BudgetCheck:
    """The client's month (and the campaign's budget) when attributed, the agency's cap always."""
    month = month_key(datetime.now(UTC))
    if spend.workspace is None:
        return check_agency_month(db, month, estimate)
    check = check_workspace_month(db, spend.workspace.id, month, estimate)
    if check.ok and spend.campaign is not None:
        camp = check_campaign(db, spend.workspace.id, spend.campaign.id, spend.campaign.run_id, estimate)
        if not camp.ok:
            return camp
    return check


def _references(db: Session, user: AppUser, ids: list[str]) -> list[tuple[bytes, str]]:
    """Reference pictures: the user's attachments or generated pictures, or a client's image files."""
    out: list[tuple[bytes, str]] = []
    for raw in dict.fromkeys(ids):
        try:
            rid = uuid.UUID(raw)
        except ValueError:
            raise StudioError(f"{raw} is not a picture id.") from None
        att = db.get(AssistantAttachment, rid)
        if att is not None and att.user_id == user.id and att.kind == "image":
            sha, mime = att.blob_sha256.hex(), att.mime
        else:
            up = db.get(Upload, rid)
            if up is None or up.kind != "image":
                raise StudioError(
                    "A reference is not a picture Athena has. Attach it, or pick one of the client's photos."
                )
            sha, mime = up.blob_sha256.hex(), up.mime
        try:
            out.append((get_store().get(blob_key(_tenant(), sha)), mime))
        except BlobMissing:
            raise StudioError(
                "A reference picture is missing from file storage (probably uploaded before storage was set "
                "up). Upload it again. Nothing was spent."
            ) from None
    return out


def image_models(db: Session) -> list[ModelRef]:
    """The image route's models, in order (Settings, Models)."""
    del db
    return get_routing().route("studio.image", "IMAGE").models


def _keep(
    db: Session, user: AppUser, data: bytes, mime: str, filename: str, kind: str
) -> AssistantAttachment:
    blob = put_blob(db, data, mime, tenant_id=_tenant())
    row = AssistantAttachment(
        tenant_id=_tenant(),
        user_id=user.id,
        blob_sha256=blob.sha256,
        filename=filename,
        kind=kind,
        mime=mime,
        size=blob.size,
        text=None,
    )
    db.add(row)
    db.flush()
    return row


def _meter(db: Session, job: StudioJob, provider: str, endpoint: str, unit_type: str, cost: int) -> None:
    capture(
        db,
        Usage(
            idempotency_key=f"studio:{job.id}",
            tenant_id=_tenant(),
            provider=provider,
            endpoint=endpoint,
            units=1,
            unit_type=unit_type,
            cost_usd_micros=cost,
            funding_source="agency",
            workspace_id=job.workspace_id,
            campaign_id=job.campaign_id,
        ),
    )


def make_image(
    db: Session,
    user: AppUser,
    actor: str,
    *,
    prompt: str,
    ratio: str,
    purpose: str,
    spend: Attribution,
    reference_ids: list[str] | None = None,
    model_ref: str | None = None,
) -> StudioJob:
    """Generate one picture now, through the image route's models in order (a fault moves on)."""
    if len(reference_ids or []) > MAX_REFERENCES:
        raise StudioError(f"Use at most {MAX_REFERENCES} reference pictures.")
    references = _references(db, user, reference_ids or [])
    models = image_models(db)
    if model_ref:
        models = [
            m for m in models_file().catalogue if m.ref == model_ref and "image_generation" in m.capabilities
        ]
        if not models:
            raise StudioError(f"{model_ref} is not an image model in the catalogue.")
    plans: list[tuple[ModelRef, ImageRequest]] = []
    for m in models:
        try:
            plans.append(
                (m, render_studio(prompt, m, ratio=ratio, purpose=purpose, reference_count=len(references)))
            )
        except Unrenderable:
            continue
    if not plans:
        raise StudioError("No image model in Settings, Models can make this picture.", 424)
    estimate = max(req.estimate_usd_micros(m) for m, req in plans)
    check = check_budget(db, spend, estimate)
    if not check.ok:
        raise StudioError(check.refusal(spend.workspace.name if spend.workspace else "The agency"), 409)
    job = StudioJob(
        tenant_id=_tenant(),
        user_id=user.id,
        kind="image",
        status="running",
        prompt=prompt,
        model_ref=plans[0][0].ref,
        params={"ratio": ratio, "purpose": purpose, "references": len(references)},
        workspace_id=spend.workspace.id if spend.workspace else None,
        campaign_id=spend.campaign.id if spend.campaign else None,
        estimate_usd_micros=estimate,
        created_by=actor,
    )
    db.add(job)
    db.flush()
    if not image_gen.IMAGE_PROVIDERS:
        image_gen.register_defaults()
    faults: list[str] = []
    for model, req in plans:
        provider = image_gen.IMAGE_PROVIDERS.get(model.provider)
        if provider is None:
            faults.append(f"{model.label}: no transport")
            continue
        try:
            result = provider.generate(req, references)
        except ProviderFault as exc:
            faults.append(f"{model.label}: {exc}")
            continue
        except image_gen.ImageRefused as exc:
            job.status, job.error, job.finished_at = "failed", str(exc), datetime.now(UTC)
            raise StudioError(f"{exc} Change the prompt and try again. Nothing was charged.") from exc
        cost = model.cost_usd_micros(result.input_tokens, result.output_tokens, result.image_input_tokens)
        job.model_ref, job.cost_usd_micros = model.ref, cost
        _meter(db, job, model.provider, f"image/{model.model_id}", "image", cost)
        ext = "jpg" if result.mime == "image/jpeg" else "png"
        att = _keep(db, user, result.data, result.mime, f"picture-{str(job.id)[:8]}.{ext}", "image")
        job.result_id, job.status, job.finished_at = att.id, "done", datetime.now(UTC)
        db.flush()
        return job
    job.status, job.error, job.finished_at = "failed", "; ".join(faults)[:2000], datetime.now(UTC)
    db.flush()
    raise StudioError("No image model could make this picture: " + "; ".join(faults), 424)


@dataclass(frozen=True)
class VideoPlan:
    model: video_gen.VideoModel
    body: dict[str, object]
    seconds: int
    usd_micros: int  # Higgsfield's price for exactly this body


def video_model(purpose: str, model_ref: str | None = None) -> video_gen.VideoModel:
    cfg = video_gen.video_config()
    ref = model_ref or (cfg.final if purpose == "final" else cfg.draft)
    try:
        return cfg.model(ref)
    except StopIteration:
        raise StudioError(f"{ref} is not a video model in config/video_generation.yaml.") from None


def higgsfield_price(model: video_gen.VideoModel, body: dict[str, object]) -> int:
    """Ask Higgsfield what this request costs; StudioError (nothing spent) if it cannot say."""
    try:
        return video_gen.VIDEO_PROVIDERS["higgsfield"].estimate(model.endpoint, dict(body))
    except ProviderFault as exc:
        raise StudioError(
            f"Higgsfield could not price this video ({exc}), so nothing was started or spent.", 424
        ) from exc


def _start_picture(db: Session, user: AppUser, image_id: str) -> AssistantAttachment:
    try:
        start = db.get(AssistantAttachment, uuid.UUID(image_id))
    except ValueError:
        start = None
    if start is None or start.user_id != user.id or start.kind != "image":
        raise StudioError("The video starts from one of your pictures: make or attach one first.")
    return start


def plan_video(
    db: Session,
    user: AppUser,
    *,
    image_id: str,
    prompt: str,
    duration: int,
    purpose: str,
    sound: bool = False,
    model_ref: str | None = None,
) -> VideoPlan:
    """The exact Higgsfield request for a clip, priced by Higgsfield. Nothing is spent."""
    from athena.scheduling import image_url

    model = video_model(purpose, model_ref)
    start = _start_picture(db, user, image_id)
    body = video_gen.render_higgsfield(
        model,
        prompt=prompt,
        image_url=image_url(_tenant(), start.blob_sha256.hex()),
        duration=duration,
        ratio="",
        sound=sound,
    )
    return VideoPlan(model, body, int(body["duration"]), higgsfield_price(model, body))


def start_video(
    db: Session,
    user: AppUser,
    actor: str,
    *,
    image_id: str,
    prompt: str,
    duration: int,
    purpose: str,
    spend: Attribution,
    sound: bool = False,
    model_ref: str | None = None,
) -> StudioJob:
    """Start an image-to-video clip on Higgsfield; ``refresh_video`` collects it (ADR-0008)."""
    plan = plan_video(
        db,
        user,
        image_id=image_id,
        prompt=prompt,
        duration=duration,
        purpose=purpose,
        sound=sound,
        model_ref=model_ref,
    )
    model, seconds, estimate = plan.model, plan.seconds, plan.usd_micros
    check = check_budget(db, spend, estimate)
    if not check.ok:
        raise StudioError(check.refusal(spend.workspace.name if spend.workspace else "The agency"), 409)
    job = StudioJob(
        tenant_id=_tenant(),
        user_id=user.id,
        kind="video",
        status="running",
        prompt=prompt,
        model_ref=model.ref,
        params={"duration": seconds, "image_id": image_id, "purpose": purpose, "sound": sound},
        workspace_id=spend.workspace.id if spend.workspace else None,
        campaign_id=spend.campaign.id if spend.campaign else None,
        estimate_usd_micros=estimate,
        created_by=actor,
    )
    db.add(job)
    db.flush()
    provider = video_gen.VIDEO_PROVIDERS["higgsfield"]
    try:
        job.request_id, job.status_url = provider.submit(model.endpoint, dict(plan.body), f"studio:{job.id}")
    except ProviderFault as exc:
        job.status, job.error, job.finished_at = "failed", str(exc), datetime.now(UTC)
        db.flush()
        raise StudioError(f"Higgsfield did not take the video: {exc}. Nothing was spent.", 424) from exc
    db.flush()
    return job


def refresh_video(db: Session, job: StudioJob) -> StudioJob:
    """One look at a running video. When ready: keep the clip and meter its cost.

    The cost is Higgsfield's price for the request that was sent (its estimate before submitting):
    Higgsfield's status answer carries no price, and it charges only requests that finish.
    """
    if job.kind != "video" or job.status != "running" or not job.status_url:
        return job
    cfg = video_gen.video_config()
    if datetime.now(UTC) - job.created_at > timedelta(seconds=cfg.timeout_seconds):
        job.status, job.error, job.finished_at = (
            "failed",
            "Higgsfield did not finish in time.",
            datetime.now(UTC),
        )
        return job
    provider = video_gen.VIDEO_PROVIDERS["higgsfield"]
    try:
        status = provider.check(job.status_url)
    except ProviderFault:
        return job  # a hiccup: look again next time
    if status.state == "failed":
        job.status, job.error, job.finished_at = "failed", status.reason, datetime.now(UTC)
    elif status.state == "completed" and status.data:
        model = cfg.model(job.model_ref)
        user = db.get_one(AppUser, job.user_id)
        att = _keep(db, user, status.data, "video/mp4", f"video-{str(job.id)[:8]}.mp4", "video")
        cost = job.estimate_usd_micros
        job.cost_usd_micros, job.result_id = cost, att.id
        _meter(db, job, "higgsfield", f"video/{model.endpoint}", "video", cost)
        job.status, job.finished_at = "done", datetime.now(UTC)
    db.flush()
    return job


def wait_seconds() -> int:
    """How often the panel should look again at a running video."""
    return video_gen.video_config().poll_seconds


__all__ = ["Attribution", "StudioError", "make_image", "plan_video", "refresh_video", "start_video"]
