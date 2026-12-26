"""export.package: the manual_export publisher (ADR-0043, ADR-0029).

One ZIP with, per approved post: its images (every ratio and frame), a caption file per placement
with hashtags and alt text; plus the calendar as CSV and iCalendar, a provenance sheet that says
which files are AI-made (ADR-0024, ADR-0018) and a README with the platforms' disclosure reminder.
Stored once in the blob store and offered as a short-lived download link. Nothing is posted anywhere.
"""

from __future__ import annotations

import csv
import io
import uuid
import zipfile
from collections.abc import Callable
from datetime import UTC, date, datetime

from sqlalchemy import select

from athena.artifacts import NewArtifact
from athena.competitors import close_matches, close_pictures, latest_posts
from athena.db.tables import Artifact, Campaign, Provenance, StepRun, WorkItem, Workspace
from athena.orchestration.steps import StepContext, StepOutput, step
from athena.publishers.scheduler_csv import (
    buffer_csv,
    hootsuite_csv,
    hootsuite_media,
    hootsuite_takes,
    metricool_csv,
    videos_left_out,
)
from athena.scheduling import channel_of, content_changed, default_time, image_url, scheduling_config
from athena.schemas.planning import Concept, ExportPackage, GateDecision, LocalisedCopy, PostCopy
from athena.schemas.production import Asset, PostRequest, VideoAsset, current_requests
from athena.schemas.publishing import ScheduledImage, ScheduledPost, ScheduledVideo
from athena.steps.planning import latest_concepts, planning_config
from athena.steps.reel import newest_requests
from athena.storage import get_store, put_blob
from athena.storage.blobs import blob_key


def latest_decisions(rows: list[Artifact], gate: int, stage: str = "internal") -> dict[str, GateDecision]:
    """The latest decision of any kind per concept at a gate and stage (rows in creation order)."""
    out: dict[str, GateDecision] = {}
    for a in rows:
        d = GateDecision.model_validate(a.body)
        if d.gate == gate and d.stage == stage:
            out[d.concept_id] = d
    return out


def review_depth(campaign: Campaign | None, ws: Workspace | None) -> str:
    """ADR-0042: what the client reviews: the campaign's own choice, else the client's setting."""
    if campaign is not None and campaign.client_review:
        return campaign.client_review
    return ws.client_review if ws is not None else "gate_2"


def needs_client(client_review: str, gate: int) -> bool:
    """ADR-0042: which gates have a client stage after the internal one."""
    return client_review == "gate_1_and_2" or (gate == 2 and client_review == "gate_2")


def cleared(rows: list[Artifact], gate: int, client_review: str) -> set[str]:
    """Concepts approved at every stage the gate requires."""
    internal = latest_decisions(rows, gate)
    ok = {cid for cid, d in internal.items() if d.action == "approve"}
    if needs_client(client_review, gate):
        client = latest_decisions(rows, gate, "client")
        ok = {cid for cid in ok if cid in client and client[cid].action == "approve"}
    return ok


def _slug(text: str) -> str:
    keep = "".join(ch.lower() if ch.isalnum() else "-" for ch in text)
    return "-".join(p for p in keep.split("-") if p)[:40] or "post"


PROVENANCE_HEADER = [
    "file",
    "post",
    "kind",
    "picture_source",
    "ai_made",
    "made_with",
    "template",
    "artifact_id",
    "competitor_similarity",  # ADR-0060: information, never a block
]
SOURCE_LABEL = {
    "uploaded": "client photo",
    "generated": "AI-generated picture",
    "derived": "re-laid-out picture",
}
DISCLOSURE = (
    "AI disclosure: provenance.csv lists every picture and clip and whether AI made or changed it\n"
    "(ai_made = yes). Platforms have their own AI-label rules (Meta and TikTok, for example, ask for a\n"
    "label on realistic AI-made or AI-altered media); check them when you post a file marked yes.\n"
)


def picture_provenance(a: Asset, generated_plates: set[str]) -> tuple[str, bool]:
    """A picture's source label and whether AI made its plate (a re-laid-out plate keeps its origin)."""
    if a.plate_source == "derived":
        ai = a.plate_sha256 in generated_plates
        return ("re-laid-out AI-generated picture" if ai else "re-laid-out client photo"), ai
    return SOURCE_LABEL[a.plate_source], a.plate_source == "generated"


def ics(events: list[tuple[str, str, str]], client: str) -> str:
    """iCalendar with one all-day event per post: (date, summary, description)."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Athena//Content calendar//EN", "CALSCALE:GREGORIAN"]
    for i, (day, summary, desc) in enumerate(events):
        d = date.fromisoformat(day).strftime("%Y%m%d")
        esc = desc.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
        lines += [
            "BEGIN:VEVENT",
            f"UID:{d}-{i}@athena",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{d}",
            f"SUMMARY:{client}: {summary}".replace(",", "\\,")[:250],
            f"DESCRIPTION:{esc[:1500]}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


@step("export.package", on_success="export_ready", timeout_s=600)
def export_step(ctx: StepContext) -> StepOutput:
    with ctx.sessions() as s:
        ws_row = s.get(Workspace, ctx.workspace_id)
        camp = s.scalars(select(Campaign).where(Campaign.run_id == ctx.run_id)).first()
        review = review_depth(camp, ws_row)
    approved = cleared(ctx.run_artifacts("GateDecision"), 2, review)
    concepts = [c for c in latest_concepts(ctx.run_artifacts("Concept")) if c.id in approved]
    copies = {
        PostCopy.model_validate(a.body).concept_id: PostCopy.model_validate(a.body)
        for a in ctx.run_artifacts("PostCopy")
    }
    requests = current_requests(
        [PostRequest.model_validate(a.body) for a in ctx.run_artifacts("PostRequest")]
    )
    clips: dict[str, list[str]] = {}
    clip_info: dict[str, tuple[VideoAsset, str]] = {}
    reel_shas: set[str] = set()  # the clips that are reels, for the provenance sheet
    videos: dict[str, list[ScheduledVideo]] = {}  # ADR-0043: what a reel or story post goes out with
    with ctx.sessions() as s:
        from athena.impact import latest_for_item

        for rq in newest_requests(ctx.run_artifacts("ReelRequest")):  # ADR-0038: one video per reel
            cid = rq.concept_id  # a shot made again writes a newer version of the same reel: counted once
            made = latest_for_item(s, uuid.UUID(rq.work_item_id), "ReelAsset") if cid else None
            if cid and made is not None:
                sha = str(made.body["blob_sha256"])
                reel_shas.add(sha)
                clips.setdefault(cid, []).append(sha)
                videos.setdefault(cid, []).append(
                    ScheduledVideo(
                        blob_sha256=sha,
                        ratio=str(made.body["ratio"]),
                        duration=float(made.body["duration"]),
                        work_item_id=rq.work_item_id,
                    )
                )
                clip_info[sha] = (
                    VideoAsset(
                        blob_sha256=sha,
                        duration=round(float(made.body["duration"])),
                        ratio=str(made.body["ratio"]),
                        keyframe_sha256="",
                        model=f"Multi-shot reel, {made.body['shots']} shots",
                        request_id=rq.work_item_id,
                        cost_usd=float(made.body["cost_usd"]),
                    ),
                    str(made.artifact_id),
                )
        for a in ctx.run_artifacts("VideoRequest"):
            cid = a.body.get("concept_id")
            if a.body.get("reel_id"):
                continue  # a shot of a reel: the reel is what goes out, not its parts
            done = latest_for_item(s, uuid.UUID(str(a.body["work_item_id"])), "VideoAsset") if cid else None
            if cid and done is not None:
                clips.setdefault(str(cid), []).append(str(done.body["blob_sha256"]))
                videos.setdefault(str(cid), []).append(
                    ScheduledVideo(
                        blob_sha256=str(done.body["blob_sha256"]),
                        ratio=str(done.body["ratio"]),
                        duration=float(done.body["duration"]),
                        work_item_id=str(a.body["work_item_id"]),
                        keyframe_sha256=str(done.body.get("keyframe_sha256") or ""),
                    )
                )
                clip_info[str(done.body["blob_sha256"])] = (
                    VideoAsset.model_validate(done.body),
                    str(done.artifact_id),
                )
    adapted: dict[str, list[LocalisedCopy]] = {}
    latest: dict[tuple[str, str], LocalisedCopy] = {}
    for a in ctx.run_artifacts("LocalisedCopy"):
        lc = LocalisedCopy.model_validate(a.body)
        latest[(lc.concept_id, lc.language)] = lc
    for (cid, _lang), lc in sorted(latest.items()):
        adapted.setdefault(cid, []).append(lc)
    with ctx.sessions() as s:
        ws = s.get(Workspace, ctx.workspace_id)
        client = ws.name if ws else "Client"
        assets: dict[str, Asset] = {}
        asset_ids: dict[str, str] = {}
        personas: set[str] = set()  # ADR-0048: pictures with an AI persona
        for r in requests:
            state = s.scalar(select(WorkItem.state).where(WorkItem.id == uuid.UUID(r.work_item_id)))
            if state != "ready":
                continue
            art = s.scalars(
                select(Artifact)
                .join(Provenance, Provenance.artifact_id == Artifact.artifact_id)
                .join(StepRun, StepRun.id == Provenance.step_run_id)
                .where(StepRun.work_item_id == uuid.UUID(r.work_item_id), Artifact.kind == "Asset")
                .order_by(Artifact.created_at.desc())
                .limit(1)
            ).first()
            if art is not None:
                assets[r.work_item_id] = Asset.model_validate(art.body)
                asset_ids[r.work_item_id] = str(art.artifact_id)
                spec_art = latest_for_item(s, uuid.UUID(r.work_item_id), "PromptSpec")
                if spec_art is not None and (spec_art.body.get("preset") or {}).get("ai_persona"):
                    personas.add(r.work_item_id)
    with ctx.sessions() as s:
        campaign_id = s.scalar(select(Campaign.id).where(Campaign.run_id == ctx.run_id))
        rivals = latest_posts(s, ctx.workspace_id) if ctx.workspace_id else None
    similar: dict[str, str] = {}
    posts, scheduled = schedule_posts(ctx, str(campaign_id), concepts, copies, requests, assets, videos)
    buf = io.BytesIO()
    files: list[str] = []
    rows: list[list[str]] = []
    events: list[tuple[str, str, str]] = []
    provenance: list[list[str]] = []
    generated_plates = {
        str(a.body.get("plate_sha256"))
        for a in ctx.run_artifacts("Asset")
        if a.body.get("plate_source") == "generated"
    }
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, c in enumerate(concepts, start=1):
            folder = f"{c.date}-{n:02d}-{_slug(c.hook)}"
            pc = copies.get(c.id)
            if any(f.media == "film" for f in c.frames):
                name = f"{folder}/shot-list.txt"
                z.writestr(name, shot_list(c, pc))
                files.append(name)
            texts = [
                c.hook,
                *(f.headline for f in c.frames),
                *((p.caption for p in pc.placements) if pc else ()),
            ]
            hashes = [
                a.image_hash
                for r in requests
                if r.concept_id == c.id and (a := assets.get(r.work_item_id)) is not None and a.image_hash
            ]
            similar[folder] = "; ".join(
                [
                    f"Close to a {m.name} post" + (f" ({m.url})" if m.url else "")
                    for m in close_matches(texts, rivals)
                ]
                + [
                    f"Picture close to a {m.name} post" + (f" ({m.url})" if m.url else "")
                    for m in close_pictures(hashes, rivals)
                ]
            )
            for r in sorted(
                (r for r in requests if r.concept_id == c.id), key=lambda r: (r.ratio, r.frame_index)
            ):
                a = assets.get(r.work_item_id)
                if a is None:
                    continue
                lang = "" if r.language == "en" else f".{r.language}"
                name = f"{folder}/{r.ratio.replace(':', 'x')}-frame{r.frame_index + 1}{lang}.png"
                z.writestr(name, get_store().get(blob_key(ctx.tenant_id, a.blob_sha256)))
                files.append(name)
                source, ai = picture_provenance(a, generated_plates)
                if r.work_item_id in personas:  # ADR-0048: labelled "AI persona" in the provenance sheet
                    source += " (AI persona)"
                provenance.append(
                    [
                        name,
                        folder,
                        "image",
                        source,
                        "yes" if ai else "no",
                        "",
                        f"{a.template_family}@{a.template_version}",
                        asset_ids[r.work_item_id],
                    ]
                )
            for n_clip, sha in enumerate(clips.get(c.id, []), start=1):  # ADR-0008: the post's clips
                name = f"{folder}/video-{n_clip}.mp4"
                z.writestr(name, get_store().get(blob_key(ctx.tenant_id, sha)))
                files.append(name)
                video, vid = clip_info[sha]
                provenance.append(
                    [
                        name,
                        folder,
                        "video",
                        "AI-animated from the post's pictures, cut together as one reel"
                        if sha in reel_shas
                        else "AI-animated from the post's picture",
                        "yes",
                        video.model,
                        "",
                        vid,
                    ]
                )
            for lc in adapted.get(c.id, []):  # ADR-0041: each other language's captions beside the English
                for p in lc.placements:
                    name = f"{folder}/caption-{p.placement}.{lc.language}.txt"
                    z.writestr(
                        name,
                        p.caption
                        + ("\n\n" + " ".join(p.hashtags) if p.hashtags else "")
                        + f"\n\nAlt text: {p.alt_text}\n",
                    )
                    files.append(name)
            copy = copies.get(c.id)
            for p in copy.placements if copy else []:
                text = (
                    p.caption
                    + ("\n\n" + " ".join(p.hashtags) if p.hashtags else "")
                    + f"\n\nAlt text: {p.alt_text}\n"
                )
                name = f"{folder}/caption-{p.placement}.txt"
                z.writestr(name, text)
                files.append(name)
                rows.append(
                    [
                        c.date,
                        p.placement,
                        c.format,
                        c.hook,
                        p.caption,
                        " ".join(p.hashtags),
                        p.alt_text,
                        folder,
                    ]
                )
                events.append((c.date, c.hook, f"{p.placement}: {p.caption}"))
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["date", "placement", "format", "hook", "caption", "hashtags", "alt_text", "folder"])
        w.writerows(rows)
        z.writestr("calendar.csv", out.getvalue())
        z.writestr("calendar.ics", ics(events, client))
        due = [sp for sp in posts if sp.state in ("ready", "needs_republish")]
        sched = _scheduler_files(z, due, lambda sha: image_url(ctx.tenant_id, sha))
        out = io.StringIO()
        csv.writer(out).writerows([PROVENANCE_HEADER, *([*r, similar.get(r[1], "")] for r in provenance)])
        z.writestr("provenance.csv", out.getvalue())
        z.writestr(
            "README.txt",
            f"{client}: approved posts exported by Athena on {datetime.now(UTC).date().isoformat()}.\n"
            "Each folder is one post: its images per format and frame, and a caption file per placement.\n"
            "A post the client films has shot-list.txt instead of pictures for those frames.\n"
            "calendar.csv and calendar.ics list the posting dates. Nothing has been published.\n"
            "scheduler/ holds import files for Buffer and Hootsuite (one per network) and Metricool.\n"
            "Hootsuite's take no pictures: the hootsuite-media notes list what to add. The picture links\n"
            f"stop working after {scheduling_config().link_days} days; download fresh files from the "
            "campaign page after that.\n\n" + DISCLOSURE,
        )
        files += ["calendar.csv", "calendar.ics", *sched, "provenance.csv", "README.txt"]
    data = buf.getvalue()
    with ctx.sessions.begin() as s:
        blob = put_blob(s, data, "application/zip", tenant_id=ctx.tenant_id)
    pkg = ExportPackage(
        blob_sha256=blob.hex, filename=f"{_slug(client)}-posts.zip", posts=len(concepts), files=files
    )
    return StepOutput([NewArtifact(kind="ExportPackage", body=pkg.model_dump(mode="json")), *scheduled])


def _scheduler_files(z: zipfile.ZipFile, posts: list[ScheduledPost], url: Callable[[str], str]) -> list[str]:
    """ADR-0043 scheduler_csv: Buffer and Hootsuite want one file per network; Metricool takes them
    all."""
    names: list[str] = []
    for channel in sorted({p.channel for p in posts}):
        name = f"scheduler/buffer-{channel}.csv"
        z.writestr(name, buffer_csv([p for p in posts if p.channel == channel], url))
        names.append(name)
    for channel in sorted({p.channel for p in posts if hootsuite_takes(p)}):
        own = [p for p in posts if p.channel == channel]
        for name, text in (
            (f"scheduler/hootsuite-{channel}.csv", hootsuite_csv(own, url)),
            (f"scheduler/hootsuite-media-{channel}.txt", hootsuite_media(own, url)),
        ):
            z.writestr(name, text)
            names.append(name)
    note = videos_left_out(posts, url)
    if note:
        z.writestr("scheduler/video-posts-not-in-buffer.txt", note)
        names.append("scheduler/video-posts-not-in-buffer.txt")
    if posts:
        z.writestr("scheduler/metricool.csv", metricool_csv(posts, url))
        names.append("scheduler/metricool.csv")
    return names


def _pick_video(clips: list[ScheduledVideo], ratios: list[str]) -> ScheduledVideo | None:
    """The concept's video for a placement: one in the placement's ratio when there is one, else the
    first (a reel comes before single clips); Athena's publish checks say if the ratio is wrong."""
    return next((v for v in clips if v.ratio in ratios), clips[0] if clips else None)


def shot_list(c: Concept, copy: PostCopy | None) -> str:
    """ADR-0061: the frames the client films, in order, as a short brief they can shoot from."""
    lines = [f"Shot list: {c.hook}", f"Post date: {c.date} ({c.channel})", f"Why: {c.angle}", ""]
    for n, f in enumerate(c.frames, start=1):
        if f.media == "film":
            lines.append(f"Shot {n} ({f.role}), to film: {f.visual_note}")
        else:
            source = "client photo" if f.media == "photo" else "generated"
            lines.append(f"Frame {n} ({f.role}): made by Athena ({source})")
        words = " / ".join(x for x in (f.headline, f.subline) if x)
        if words:
            lines.append(f"  On screen: {words}")
    if c.cta:
        lines += ["", f"Button: {c.cta}"]
    for p in copy.placements if copy else []:
        lines += [
            "",
            f"Caption for {p.placement}:",
            p.caption + (" " + " ".join(p.hashtags) if p.hashtags else ""),
        ]
    return "\n".join(lines) + "\n"


def schedule_posts(
    ctx: StepContext,
    campaign_id: str,
    concepts: list[Concept],
    copies: dict[str, PostCopy],
    requests: list[PostRequest],
    assets: dict[str, Asset],
    videos: dict[str, list[ScheduledVideo]] | None = None,
) -> tuple[list[ScheduledPost], list[NewArtifact]]:
    """One ScheduledPost per approved post and placement (ADR-0043).

    On a later export, a post keeps its lineage, its state and the time staff gave it. If its content
    changed after it was handed to another tool, it becomes ``needs_republish`` for a person to act on.
    A reel or story placement also carries the concept's finished video or reel, when it has one.
    """
    existing: dict[tuple[str, str], tuple[uuid.UUID, ScheduledPost]] = {}
    for a in ctx.run_artifacts("ScheduledPost"):
        sp = ScheduledPost.model_validate(a.body)
        existing[(sp.concept_id, sp.placement)] = (a.lineage_id, sp)
    ratios = planning_config().placement_ratios
    video_placements = scheduling_config().video_placements
    posts: list[ScheduledPost] = []
    out: list[NewArtifact] = []
    for c in concepts:
        copy = copies.get(c.id)
        made = [
            r for r in requests if r.concept_id == c.id and r.work_item_id in assets and r.language == "en"
        ]
        if not made and not (videos or {}).get(c.id) and any(f.media == "film" for f in c.frames):
            continue  # ADR-0061: filmed by the client; nothing to schedule until the footage exists
        for p in copy.placements if copy else []:
            clip = _pick_video(videos.get(c.id, []) if videos else [], video_placements.get(p.placement, []))
            chosen = [r for r in made if r.ratio in ratios.get(p.placement, [])]
            if not chosen and made:
                chosen = [r for r in made if r.ratio == made[0].ratio]
            post = ScheduledPost(
                campaign_id=campaign_id,
                concept_id=c.id,
                placement=p.placement,
                channel=channel_of(p.placement),
                scheduled_at=default_time(p.placement, c.date),
                format=c.format,
                hook=c.hook[:300],
                caption=p.caption,
                hashtags=p.hashtags,
                alt_text=p.alt_text,
                images=[
                    ScheduledImage(
                        blob_sha256=assets[r.work_item_id].blob_sha256,
                        ratio=r.ratio,
                        frame_index=r.frame_index,
                        work_item_id=r.work_item_id,
                    )
                    for r in sorted(chosen, key=lambda r: r.frame_index)
                ],
                video=clip if p.placement in video_placements else None,
            )
            lineage: uuid.UUID | None = None
            prev = existing.get((c.id, p.placement))
            if prev is not None:
                lineage, old = prev
                post.scheduled_at, post.external_ref = old.scheduled_at, old.external_ref
                if not content_changed(old, post):
                    posts.append(old)
                    continue
                handed_over = old.state in ("scheduled", "published", "failed", "needs_republish")
                post.state = "needs_republish" if handed_over else old.state
                post.note = (
                    "The picture, video or caption changed after it was handed over." if handed_over else ""
                )
            posts.append(post)
            out.append(
                NewArtifact(kind="ScheduledPost", body=post.model_dump(mode="json"), lineage_id=lineage)
            )
    return posts, out
