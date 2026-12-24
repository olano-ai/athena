"""Short clips from finished pictures (ADR-0008): price, submit, wait at the provider, then store.

The first frame is the picture's plate (the client's photo or a generated plate), so on-screen
text and logos are never generated (ADR-0013). ``video.submit`` asks Higgsfield for the exact
request's price (ADR-0064), checks the budgets against it and starts the request; the work item
then waits in ``rendering`` without holding a worker. Higgsfield's webhook tells us when it is done,
and the reconciler (athena.video_jobs, every minute) is the fallback. When the clip is done,
``video.store`` downloads it, meters it at that price and stores it as an immutable VideoAsset (ADR-0005).
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select

from athena import video_hooks
from athena.artifacts import NewArtifact
from athena.db.tables import Campaign
from athena.llm.providers import ProviderFault
from athena.metering.ledger import check_campaign, check_workspace_month, month_key
from athena.orchestration.steps import StepContext, StepOutput, step
from athena.scheduling import image_url
from athena.schemas.production import VideoAsset, VideoJob, VideoRequest
from athena.storage import put_blob
from athena.tools import video_gen


class VideoError(Exception):
    pass


def _request(ctx: StepContext) -> VideoRequest:
    mine = [
        a for a in ctx.run_artifacts("VideoRequest") if a.body.get("work_item_id") == str(ctx.work_item_id)
    ]
    rows = mine or ctx.run_artifacts("VideoRequest")
    return VideoRequest.model_validate(rows[-1].body)


@step("video.submit", on_success="video_submitted", timeout_s=120)
def submit_step(ctx: StepContext) -> StepOutput:
    req = _request(ctx)
    cfg = video_gen.video_config()
    model = cfg.model(cfg.final if req.purpose == "final" else cfg.draft)
    body = video_gen.render_higgsfield(
        model,
        prompt=req.motion,
        image_url=image_url(ctx.tenant_id, req.keyframe_sha256),
        duration=req.duration,
        ratio=req.ratio,
        sound=req.sound,
    )
    provider = video_gen.VIDEO_PROVIDERS["higgsfield"]
    try:
        estimate = provider.estimate(model.endpoint, dict(body))  # Higgsfield's price, not ours
    except ProviderFault as exc:
        raise VideoError(f"Higgsfield could not price this video ({exc}). No video was made.") from exc
    with ctx.sessions() as s:
        month_check = check_workspace_month(s, ctx.workspace_id, month_key(datetime.now(UTC)), estimate)  # type: ignore[arg-type]
        if not month_check.ok:
            raise VideoError(month_check.refusal() + " No video was made.")
        camp = s.scalars(select(Campaign).where(Campaign.run_id == ctx.run_id)).first()
        if camp is not None and not check_campaign(s, camp.workspace_id, camp.id, ctx.run_id, estimate).ok:
            raise VideoError("The campaign's budget is used up, so no video was made.")
    # ADR-0008: Higgsfield tells us when it is done; the reconciler still looks every minute.
    webhook = video_hooks.hook_url(ctx.work_item_id) if ctx.work_item_id else None
    request_id, status_url = provider.submit(model.endpoint, body, ctx.call_key("video"), webhook)
    job = VideoJob(
        request_id=request_id,
        status_url=status_url,
        model=model.label,
        endpoint=model.endpoint,
        seconds=int(body["duration"]),
        cost_usd_micros=estimate,
        submitted_at=datetime.now(UTC),
    )
    return StepOutput([NewArtifact(kind="VideoJob", body=job.model_dump(mode="json"))])


@step("video.store", on_success="video_ready", timeout_s=600)
def store_step(ctx: StepContext) -> StepOutput:
    from athena.impact import latest_for_item

    req = _request(ctx)
    with ctx.sessions() as s:
        art = latest_for_item(s, ctx.work_item_id, "VideoJob")  # type: ignore[arg-type]
    if art is None:
        raise VideoError("the video request was not found")
    job = VideoJob.model_validate(art.body)
    status = video_gen.VIDEO_PROVIDERS["higgsfield"].check(job.status_url)
    if status.state != "completed" or not status.data:
        raise VideoError(status.reason or "the clip is not ready yet")
    cost = job.cost_usd_micros  # Higgsfield's status carries no price; it charges finished requests at this
    ctx.meter(
        call_key=f"video:{job.request_id}",
        provider="higgsfield",
        endpoint=f"video/{job.endpoint}",
        units=job.seconds,
        unit_type="seconds",
        cost_usd_micros=cost,
        funding_source=req.funding_source,
    )
    with ctx.sessions.begin() as s:
        blob = put_blob(s, status.data, "video/mp4", tenant_id=ctx.tenant_id)
    asset = VideoAsset(
        blob_sha256=blob.hex,
        mime="video/mp4",
        duration=job.seconds,
        ratio=req.ratio,
        keyframe_sha256=req.keyframe_sha256,
        model=job.model,
        request_id=job.request_id,
        cost_usd=round(cost / 1e6, 4),
    )
    return StepOutput([NewArtifact(kind="VideoAsset", body=asset.model_dump(mode="json"))])
