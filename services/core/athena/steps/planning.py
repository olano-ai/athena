"""Campaign planning, from the confirmed brief to Gate 1 (ADR-0029, ADR-0038, ADR-0039, ADR-0015).

Machine ``campaign`` from ``created`` on ``plan`` (research arrives in Phase 4):

- ``direct.propose``: one T1 call per creative lens (config/planning.yaml), then one T1 call keeps the
  three most distinct → CreativeDirections. Then the run waits for a person at the strategy pick.
- ``strategy.write``: one T1 call from the pick → CampaignStrategy; the brief's offer, must-haves and
  words to avoid are merged mechanically.
- ``calendar.plan``: dated slots by code (dates, channels, cadence, Singapore moments), then one T2
  call gives each slot a theme → ContentCalendar.
- ``plan.concepts``: one T1 call per batch of slots → Concepts, checked mechanically (photo ids,
  templates, frame counts). The client's own photos are proposed first (ADR-0037).
- ``copy.humanise``: deterministic lint of every headline and hook (ADR-0015).
- ``copy.write_posts``: one T2 call per concept → PostCopy per placement, linted; a caption that
  still fails gets one rewrite (the bounded fix loop of ADR-0003).
"""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from athena.always_on import SIMILAR, similarity
from athena.artifacts import NewArtifact
from athena.config import find_upwards
from athena.copywriting.claims import ClaimsRegister, register_for
from athena.copywriting.lint import fix, lint_copy, lint_pack, lint_text
from athena.db.tables import Artifact, BrandLibrary, Campaign, CampaignAsset, Upload, Workspace
from athena.layout_kits import allowed, current_kit, default_family, spread
from athena.llm import call_structured, quote_untrusted, step_meter
from athena.llm.gateway import AllModelsFailed, Meter, StructuredOutputError
from athena.llm.routing import ModelRef, RoutingError
from athena.orchestration.steps import StepContext, StepOutput, step
from athena.prompts.registry import get_prompt
from athena.renderers.compose import families
from athena.schemas.brand import BrandKit, CompanyProfile, LayoutKit, OfferingKit
from athena.schemas.brief import Brief
from athena.schemas.planning import (
    CampaignStrategy,
    Concept,
    ConceptBatch,
    ContentCalendar,
    CreativeDirections,
    Direction,
    FeelCheck,
    LintFinding,
    PlacementCopy,
    PostCopy,
    PostCopyDraft,
    Slot,
    SlotThemes,
    StepNotes,
    StrategyAlignment,
    StrategyDraft,
    StrategyPick,
)

log = logging.getLogger(__name__)


class PlanningError(Exception):
    pass


# --- settings ----------------------------------------------------------------------------------


class PlanningConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    lenses: dict[str, str]
    cadence: dict[str, int]
    video_channels: list[str] = []
    placement_ratios: dict[str, list[str]]
    weekdays: dict[int, list[int]]
    max_slots: int = 24
    default_weeks: int = 4
    concept_batch: int = 8
    max_frames: int = 5
    estimate_usd: float = 1.5
    rerun_usd: dict[str, float] = Field(default_factory=dict[str, float])


@lru_cache
def planning_config() -> PlanningConfig:
    path = Path(os.environ.get("ATHENA_PLANNING_CONFIG") or find_upwards("config/planning.yaml"))
    return PlanningConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


class Moment(BaseModel):
    date: date
    name: str
    kind: str


@lru_cache
def moments(market: str = "sg") -> list[Moment]:
    path = Path(os.environ.get("ATHENA_MOMENTS_DIR") or find_upwards("config/moments")) / f"{market}.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [Moment.model_validate(m) for m in raw.get("moments", [])]


class PlanRequest(BaseModel):
    """What staff asked for when they started planning; pins the brief version (ADR-0005)."""

    campaign_id: str
    brief_artifact_id: str
    start: str
    end: str
    cadence: dict[str, int] = Field(default_factory=dict[str, int])
    requested_by: str = ""


# --- reading the run's inputs ---------------------------------------------------------------------


def _latest(ctx: StepContext, kind: str) -> dict[str, Any]:
    found = ctx.run_artifacts(kind)
    if not found:
        raise PlanningError(f"no {kind} in this plan yet")
    return found[-1].body


def _request(ctx: StepContext) -> PlanRequest:
    return PlanRequest.model_validate(_latest(ctx, "PlanRequest"))


def _brief(ctx: StepContext, req: PlanRequest) -> Brief:
    with ctx.sessions() as s:
        return Brief.model_validate(s.get_one(Artifact, uuid.UUID(req.brief_artifact_id)).body)


def team_notes(ctx: StepContext, step: str) -> str:
    """The team's instructions for this step when they regenerated it (ADR-0063), as prompt text."""
    for a in reversed(ctx.run_artifacts("StepNotes")):
        n = StepNotes.model_validate(a.body)
        if n.step == step and n.instructions.strip():
            return f"\n\nThe team regenerated this step and asked for this: {n.instructions.strip()}"
    return ""


def _client(ctx: StepContext) -> str:
    with ctx.sessions() as s:
        ws = s.get(Workspace, ctx.workspace_id)
        return ws.name if ws else "the client"


def library_context(ctx: StepContext) -> tuple[str, BrandKit | None]:
    """What the agency knows about the client, as text for prompts (quoted by the caller)."""
    from athena.steps.brand_library import social_summary

    with ctx.sessions() as s:
        row = s.get(BrandLibrary, ctx.workspace_id)
        if row is None:
            return "The agency has not built this client's brand library yet.", None
        profile = CompanyProfile.model_validate(s.get_one(Artifact, row.company_profile_id).body)
        kit = BrandKit.model_validate(s.get_one(Artifact, row.brand_kit_id).body)
        offerings = [
            OfferingKit.model_validate(s.get_one(Artifact, uuid.UUID(i)).body) for i in row.offering_ids
        ]
        social = [s.get_one(Artifact, uuid.UUID(i)).body for i in row.social_profile_ids]
    lines = [
        f"Company: {profile.name}. {profile.description}",
        "What makes them different: " + "; ".join(u.text for u in profile.usps if u.verified),
        "Audiences: " + "; ".join(f"{a.name}: {a.description}" for a in profile.audiences),
        "Tone of voice: " + ", ".join(kit.tone_descriptors),
        "Tone examples: " + " | ".join(e.quote for e in kit.tone_examples),
        f"Visual style: {kit.visual_style}",
        "Do: " + "; ".join(kit.dos),
        "Don't: " + "; ".join(kit.donts),
        "Products and services:",
        *(f"- {o.name}" + (f" ({o.price})" if o.price else "") + f": {o.description}" for o in offerings),
        *(social_summary(b) for b in social),
    ]
    return "\n".join(x for x in lines if x and not x.endswith(": ")), kit


def brief_text(b: Brief) -> str:
    def v(x: Any) -> str:
        return x.value if x else "(not given)"

    lines = [
        f"Campaign: {v(b.campaign_name)}",
        f"Objective: {v(b.objective)}",
        f"Audience: {v(b.audience)}",
        f"Offer: {v(b.offer)}",
        "Key messages: " + "; ".join(m.value for m in b.key_messages),
        "Must include: " + "; ".join(m.value for m in b.mandatory),
        "Avoid: " + "; ".join(m.value for m in b.avoid),
        "Dates: " + "; ".join(f"{d.label}: {d.date}" for d in b.dates),
        "Channels: " + ", ".join(c.channel + (f" ({c.detail})" if c.detail else "") for c in b.channels),
        "Languages: " + ", ".join(b.languages or ["en"]),
        f"Tone: {v(b.tone)}",
        f"Budget: {v(b.budget)}",
        *(f"Q: {a.question} A: {a.answer}" for a in b.answers),
    ]
    return "\n".join(lines)


def _prefixed(meter: Meter, prefix: str) -> Meter:
    """Separate call keys for parallel calls of the same prompt, so the ledger keeps each one."""

    def m(label: str, model: ModelRef, tin: int, tout: int, cost: int) -> None:
        meter(f"{prefix}:{label}", model, tin, tout, cost)

    return m


# --- direct.propose -------------------------------------------------------------------------------


def research_text(body: dict[str, Any]) -> str:
    """The research brief as text for the direction calls (ADR-0010): angles with their sources."""
    from athena.schemas.planning import ResearchBrief

    rb = ResearchBrief.model_validate(body)
    if not rb.angles and not rb.trends:
        return ""
    lines = ["", "", f"Research: {rb.market_snapshot}"]
    lines += [f"- Angle: {a.insight} (why now: {a.why_now}) [{', '.join(a.source_ids)}]" for a in rb.angles]
    lines += [f"- Trend: {t.text} [{', '.join(t.source_ids)}]" for t in rb.trends]
    lines += [f"- Competitor: {c.name}: {c.positioning} {c.offers}" for c in rb.competitors]
    lines += [f"- Claim we cannot make: {r}" for r in rb.risks]
    return "\n".join(lines)


def _why(exc: Exception) -> str:
    """One short line on why a call failed, for staff (no credentials are ever in these messages)."""
    cause = exc.__cause__
    if isinstance(exc, StructuredOutputError) and isinstance(cause, ValidationError):
        fields = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'reply'}: {e['msg']}" for e in cause.errors()[:3]
        )
        return f"the reply did not fit the expected shape, even after one repair ({fields})"
    if isinstance(exc, AllModelsFailed):
        return str(exc).split(": ", 1)[-1]  # drop the prompt ref; each model's fault follows
    return f"{type(exc).__name__}: {exc}"


def lens_failure_message(written: int, asked: int, failed: dict[str, Exception]) -> str:
    """Say which lenses failed and why, grouping lenses that failed the same way (ADR-0029)."""
    by_reason: dict[str, list[str]] = {}
    for lens, exc in failed.items():
        by_reason.setdefault(_why(exc)[:300], []).append(lens)
    reasons = " ".join(f"{', '.join(lenses)}: {why}." for why, lenses in by_reason.items())
    errors = list(failed.values())
    if errors and all(isinstance(e, StructuredOutputError) for e in errors):
        hint = "Run the plan again, or choose another model for T1 in Settings, Models."
    elif any(isinstance(e, AllModelsFailed | RoutingError | LookupError) for e in errors):
        hint = "Check the provider keys and the T1 model in Settings, Models."
    else:
        hint = "Run the plan again; if it fails the same way, report this message."
    return (
        f"Only {written} of {asked} creative directions could be written; the plan needs two. "
        f"{reasons} {hint}"
    )


def landscape_text(ctx: StepContext) -> str:
    """The competitor findings pinned to this run (ADR-0061), for the alignment and the directions.

    A plan pins its findings when it starts (``CompetitorEvidence``), so reading the competitors
    again never changes it. Runs started before pinning fall back to the client's latest read."""
    from athena.competitors import evidence_text, latest_landscape
    from athena.schemas.brand import (
        CompetitorEvidence,
        CompetitorLandscape,
        PinnedFinding,
        landscape_findings,
    )

    pinned = ctx.run_artifacts("CompetitorEvidence")
    if pinned:
        return evidence_text(CompetitorEvidence.model_validate(pinned[-1].body))
    if ctx.workspace_id is None:
        return ""
    campaign = _request(ctx).campaign_id if ctx.run_artifacts("PlanRequest") else None
    with ctx.sessions() as s:
        row = latest_landscape(s, ctx.workspace_id, campaign)
    if row is None:
        return ""
    land = CompetitorLandscape.model_validate(row.body)
    every = CompetitorEvidence(
        landscape_id=str(row.artifact_id),
        checked_at=land.checked_at,
        chosen="all_by_default",
        findings=[
            PinnedFinding(id=fid, section=sec, text=f.text, post_ids=f.post_ids)
            for fid, sec, f in landscape_findings(land)
        ],
    )
    return evidence_text(every)


def pinned_text(ctx: StepContext) -> str:
    """Only the findings pinned to this run, for the strategy, the calendar and the posts.

    No fallback to the latest read: a run without pinned findings uses none in these steps."""
    from athena.competitors import LATER, evidence_text
    from athena.schemas.brand import CompetitorEvidence

    pinned = ctx.run_artifacts("CompetitorEvidence")
    return evidence_text(CompetitorEvidence.model_validate(pinned[-1].body), LATER) if pinned else ""


def evidence_inputs(ctx: StepContext) -> dict[uuid.UUID, str]:
    """Provenance (ADR-0005): the alignment and the directions record the findings they read."""
    return {a.artifact_id: "competitor_evidence" for a in ctx.run_artifacts("CompetitorEvidence")}


def confirmed_alignment(ctx: StepContext) -> StrategyAlignment | None:
    rows = ctx.run_artifacts("StrategyAlignment")
    return StrategyAlignment.model_validate(rows[-1].body) if rows else None


def _alignment(ctx: StepContext) -> str:
    """The confirmed alignment (ADR-0062) as prompt text, or "" for a run that has none."""
    from athena.schemas.planning import alignment_text

    a = confirmed_alignment(ctx)
    return alignment_text(a) if a else ""


@step("strategy.align", on_success="aligned", timeout_s=600)
def align_step(ctx: StepContext) -> StepOutput:
    """ADR-0062: brand, audience, emotion and message, agreed before the directions."""
    from athena.schemas.planning import StrategyAlignment

    req = _request(ctx)
    brief = _brief(ctx, req)
    library, _kit = library_context(ctx)
    research = ctx.run_artifacts("ResearchBrief")
    found = research_text(research[-1].body) if research else ""
    material = quote_untrusted(
        brief_text(brief)
        + "\n\nBrand library:\n"
        + library
        + found
        + landscape_text(ctx)
        + team_notes(ctx, "alignment"),
        source="brief, brand library, research, competitors' posts and the team's notes",
    )
    out = call_structured(
        StrategyAlignment,
        step="strategy.align",
        prompt=get_prompt("strategy.align"),
        system_values={"client": _client(ctx)},
        user=material,
        meter=step_meter(ctx),
        max_output_tokens=1500,
    ).value
    return StepOutput(
        [NewArtifact(kind="StrategyAlignment", body=out.model_dump(mode="json"), inputs=evidence_inputs(ctx))]
    )


@step("direct.propose", on_success="directions_ready", timeout_s=900)
def directions_step(ctx: StepContext) -> StepOutput:
    req = _request(ctx)
    brief = _brief(ctx, req)
    library, _kit = library_context(ctx)
    client = _client(ctx)
    meter = step_meter(ctx)
    research = ctx.run_artifacts("ResearchBrief")
    found = research_text(research[-1].body) if research else ""
    material = quote_untrusted(
        brief_text(brief)
        + "\n\nBrand library:\n"
        + library
        + found
        + landscape_text(ctx)
        + _alignment(ctx)
        + team_notes(ctx, "directions"),
        source="brief, brand library, research and the team's notes",
    )
    cfg = planning_config()
    tally = ctx.tally(
        len(cfg.lenses) + 1, f"Writing one direction for each of {len(cfg.lenses)} creative lenses"
    )

    def one(lens: str, hint: str) -> Direction | Exception:
        try:
            d = call_structured(
                Direction,
                step="strategy.lens",
                prompt=get_prompt("strategy.lens"),
                system_values={"client": client, "lens": lens, "lens_hint": hint},
                user=material,
                meter=_prefixed(meter, lens),
                max_output_tokens=1500,
            ).value
        except Exception as exc:  # noqa: BLE001 - one lens failing still leaves the others
            log.warning("direct.propose: lens %s failed: %s: %s", lens, type(exc).__name__, exc)
            tally.tick(f"{lens.replace('_', ' ')}: could not be written")
            return exc
        tally.tick(f"{d.name} ({lens.replace('_', ' ')})")
        return d

    with ThreadPoolExecutor(max_workers=len(cfg.lenses)) as pool:
        results = dict(zip(cfg.lenses, pool.map(lambda kv: one(*kv), cfg.lenses.items()), strict=True))
    drafts = [d for d in results.values() if isinstance(d, Direction)]
    failed = {lens: r for lens, r in results.items() if isinstance(r, Exception)}
    if len(drafts) < 2:
        raise PlanningError(lens_failure_message(len(drafts), len(results), failed))
    tally.say(f"Keeping the three most distinct of {len(drafts)} directions")
    listing = "\n\n".join(
        f"Direction {i + 1} ({d.lens}):\n{d.model_dump_json()}" for i, d in enumerate(drafts)
    )
    picked = call_structured(
        CreativeDirections,
        step="strategy.pick",
        prompt=get_prompt("strategy.pick"),
        system_values={"client": client},
        user=quote_untrusted(listing + "\n\nBrief:\n" + brief_text(brief), source="directions and brief"),
        meter=meter,
        max_output_tokens=3000,
    ).value
    tally.tick(note=f"Kept {len(picked.directions)} directions")
    used = evidence_inputs(ctx)
    arts = [NewArtifact(kind="DirectionDraft", body=d.model_dump(mode="json"), inputs=used) for d in drafts]
    arts.append(NewArtifact(kind="CreativeDirections", body=picked.model_dump(mode="json"), inputs=used))
    return StepOutput(arts)


# --- strategy.write -----------------------------------------------------------------------------


@step("strategy.write", on_success="strategy_ready", timeout_s=600)
def strategy_step(ctx: StepContext) -> StepOutput:
    req = _request(ctx)
    brief = _brief(ctx, req)
    library, _kit = library_context(ctx)
    directions = CreativeDirections.model_validate(_latest(ctx, "CreativeDirections"))
    pick = StrategyPick.model_validate(_latest(ctx, "StrategyPick"))
    chosen = directions.directions[min(pick.direction_index, len(directions.directions) - 1)]
    blend = (
        directions.directions[pick.blend_with]
        if pick.blend_with is not None and pick.blend_with < len(directions.directions)
        else None
    )
    staff = f"Chosen direction:\n{chosen.model_dump_json()}"
    if blend is not None and blend != chosen:
        staff += f"\n\nBlend in this direction too:\n{blend.model_dump_json()}"
    if pick.edits:
        staff += f"\n\nThe team's edits: {pick.edits}"
    if pick.own_ideas:
        staff += f"\n\nThe team's own ideas: {pick.own_ideas}"
    staff += _alignment(ctx) + pinned_text(ctx) + team_notes(ctx, "strategy")
    draft = call_structured(
        StrategyDraft,
        step="strategy.write",
        prompt=get_prompt("strategy.write"),
        system_values={"client": _client(ctx)},
        user=quote_untrusted(
            staff + "\n\nBrief:\n" + brief_text(brief) + "\n\nBrand library:\n" + library,
            source="direction, team notes, brief and brand library",
        ),
        meter=step_meter(ctx),
        max_output_tokens=2500,
    ).value
    strategy = CampaignStrategy(
        **draft.model_dump(),
        direction_name=chosen.name,
        mandatory=[m.value for m in brief.mandatory],
        avoid=[a.value for a in brief.avoid],
        offer=brief.offer.value if brief.offer else "",
    )
    return StepOutput(
        [
            NewArtifact(
                kind="CampaignStrategy", body=strategy.model_dump(mode="json"), inputs=evidence_inputs(ctx)
            )
        ]
    )


# --- calendar.plan ------------------------------------------------------------------------------


def plan_slots(
    start: date, end: date, channels: list[str], cadence: dict[str, int], cfg: PlanningConfig
) -> tuple[list[Slot], list[str], list[str]]:
    """Dated slots by code: every channel at its cadence on its preferred weekdays, nearest moment named."""
    notes: list[str] = []
    usable = []
    for ch in dict.fromkeys(channels):
        if ch in cfg.video_channels:
            notes.append(f"{ch.replace('_', ' ')} needs video, which arrives in Phase 5; no slots made.")
        elif ch in cfg.placement_ratios:
            usable.append(ch)
        else:
            notes.append(f"{ch.replace('_', ' ')} is not planned yet; no slots made.")
    slots: list[tuple[date, str]] = []
    day = start
    while day <= end:
        for ch in usable:
            n = max(0, min(7, cadence.get(ch, cfg.cadence.get(ch, 2))))
            if n and day.weekday() in cfg.weekdays.get(n, []):
                slots.append((day, ch))
        day += timedelta(days=1)
    if len(slots) > cfg.max_slots:
        notes.append(
            f"{len(slots)} posts fit the dates; the first {cfg.max_slots} are planned. "
            "Plan again for the rest."
        )
        slots = slots[: cfg.max_slots]
    inside = [m for m in moments() if start - timedelta(days=3) <= m.date <= end]
    out: list[Slot] = []
    for i, (d, ch) in enumerate(slots, start=1):
        near = [m for m in inside if -1 <= (m.date - d).days <= 2]
        out.append(
            Slot(
                id=f"s{i:02d}",
                date=d.isoformat(),
                channel=ch,  # type: ignore[arg-type]
                ratios=cfg.placement_ratios[ch],
                moment=near[0].name if near else None,
            )
        )
    return out, [f"{m.date.isoformat()} {m.name}" for m in inside], notes


@step("calendar.plan", on_success="calendar_ready", timeout_s=600)
def calendar_step(ctx: StepContext) -> StepOutput:
    req = _request(ctx)
    brief = _brief(ctx, req)
    strategy = CampaignStrategy.model_validate(_latest(ctx, "CampaignStrategy"))
    cfg = planning_config()
    channels = [c.channel for c in brief.channels] or ["instagram_feed", "facebook_feed"]
    slots, inside, notes = plan_slots(
        date.fromisoformat(req.start), date.fromisoformat(req.end), channels, req.cadence, cfg
    )
    if not slots:
        raise PlanningError("No posts fit these dates and channels. " + " ".join(notes))
    listing = "\n".join(
        f"{s.id}: {s.date} {s.channel}" + (f" (near {s.moment})" if s.moment else "") for s in slots
    )
    tally = ctx.tally(
        1,
        f"{len(slots)} posts placed on dates"
        + (f" around {', '.join(inside[:3])}" if inside else "")
        + "; giving each one a theme",
    )
    themes = call_structured(
        SlotThemes,
        step="calendar.themes",
        prompt=get_prompt("calendar.themes"),
        system_values={"client": _client(ctx)},
        user="Slots:\n"
        + listing
        + "\n\n"
        + quote_untrusted(
            strategy.model_dump_json() + pinned_text(ctx) + team_notes(ctx, "calendar"),
            source="strategy, competitor findings and the team's notes",
        ),
        meter=step_meter(ctx),
        max_output_tokens=3000,
    ).value
    by_id = {t.slot_id: t for t in themes.themes}
    for s in slots:
        t = by_id.get(s.id)
        if t is not None:
            s.theme, s.pillar = fix(t.theme, lint_pack()), t.pillar
    tally.tick(note=f"{len(slots)} posts themed")
    cal = ContentCalendar(start=req.start, end=req.end, slots=slots, moments=inside, notes=notes)
    return StepOutput(
        [NewArtifact(kind="ContentCalendar", body=cal.model_dump(mode="json"), inputs=evidence_inputs(ctx))]
    )


# --- plan.concepts ------------------------------------------------------------------------------


def _media(ctx: StepContext, req: PlanRequest) -> list[dict[str, str]]:
    """The client's usable photos: this campaign's first, then the media library."""
    with ctx.sessions() as s:
        assets = {
            a.upload_id: a.note or a.role
            for a in s.scalars(
                select(CampaignAsset).where(CampaignAsset.campaign_id == uuid.UUID(req.campaign_id))
            )
        }
        uploads = list(
            s.scalars(
                select(Upload)
                .where(Upload.workspace_id == ctx.workspace_id, Upload.kind == "image")
                .order_by(Upload.created_at.desc())
                .limit(60)
            )
        )
    out: list[dict[str, str]] = []
    for u in sorted(uploads, key=lambda u: u.id not in assets):
        if u.id not in assets and not (u.purpose == "media" and u.rights_attested):
            continue
        what = ", ".join([*(u.tags or []), *([u.offering] if u.offering else [])]) or u.filename
        out.append({"id": str(u.id), "shows": what, "for_this_campaign": "yes" if u.id in assets else "no"})
    return out


def video_placements() -> list[str]:
    """Placements that carry video (config/scheduling.yaml) and video channels (config/planning.yaml)."""
    from athena.scheduling import scheduling_config

    return sorted({*scheduling_config().video_placements, *planning_config().video_channels})


def reel_fits(channel: str, frames: int) -> bool:
    """ADR-0038's rule: enough frames for a reel, and a placement that carries video."""
    from athena.reels import reel_suggested

    return reel_suggested(frames, {channel, *PLACEMENTS.get(channel, [])}, video_placements())


def check_concept(
    draft: Any, slot: Slot, photos: set[str], cfg: PlanningConfig, kit: LayoutKit | None = None
) -> Concept:
    """Mechanical checks after the call: real photo ids, a template from the client's kit (ADR-0040),
    a frame count that fits."""
    notes: list[str] = []
    kit = kit or LayoutKit()
    fams = allowed(kit)
    frames = list(draft.frames)[: cfg.max_frames]
    for f in frames:
        if f.media == "photo" and (f.photo_id not in photos):
            notes.append("A photo the plan named is not in the library, so that frame will be generated.")
            f.media, f.photo_id = "generate", None
        if f.media in ("generate", "film"):
            f.photo_id = None
        f.headline = fix(f.headline, lint_pack())
    fmt = draft.format
    if getattr(draft, "reel", False) and fmt == "single_image" and len(frames) >= 2:
        fmt = "carousel"  # ADR-0038: a reel proposal with several frames means a multi-frame post
    if "story" in slot.channel and fmt == "carousel":
        # ADR-0038: several frames for a story slot become a story sequence, posted one after another.
        fmt = "story_sequence" if len(frames) > 1 else "single_image"
    if fmt in ("carousel", "story_sequence") and len(frames) < 2:
        fmt = "single_image"
    if fmt == "single_image":
        frames = frames[:1]
    family = draft.template_family if draft.template_family in fams else ""
    if not family:
        family = default_family(kit, fmt, fams)
        if draft.template_family in families():
            notes.append(
                f"Template {draft.template_family!r} is not in this client's layout kit; {family} is used."
            )
        elif draft.template_family:
            notes.append(f"Template {draft.template_family!r} does not exist; {family} is used.")
    ratios = [r for r in slot.ratios if r in fams[family].ratios] or list(fams[family].ratios[:1])
    reel = bool(getattr(draft, "reel", False))
    made = [f for f in frames if f.media != "film"]
    if reel and any(f.media == "film" for f in frames):
        # ADR-0061: a post the client films is a shot list; a reel here means one cut from finished
        # pictures (ADR-0038), so the two are not combined.
        notes.append("The plan proposed a reel cut from the pictures, but this post is filmed by the client.")
        reel = False
    if reel and not reel_fits(slot.channel, len(made)):
        # ADR-0038: a reel is cut from several frames and needs a placement that carries video.
        notes.append("The plan proposed a reel, but this post has no video placement or too few frames.")
        reel = False
    return Concept(
        slot_id=slot.id,
        hook=fix(draft.hook, lint_pack()),
        angle=draft.angle,
        format=fmt,
        frames=frames,
        template_family=family,
        cta=draft.cta,
        reel=reel,
        reel_why=getattr(draft, "reel_why", "") if reel else "",
        id=str(uuid.uuid4()),
        date=slot.date,
        channel=slot.channel,
        ratios=ratios,
        notes=notes,
    )


def template_lines(kit: LayoutKit) -> str:
    """The client's templates as the planner reads them (ADR-0040)."""
    return "\n".join(
        f"- {f.name}: {f.label}. {f.description}"
        + (" (the client's signature template)" if f.name == kit.signature else "")
        for f in allowed(kit).values()
    )


def plan_batch(
    batch: list[Slot],
    *,
    client: str,
    strategy: CampaignStrategy,
    media: list[dict[str, str]],
    templates: str,
    earlier: list[tuple[str, str]],
    notes: str,
    kit: LayoutKit,
    cfg: PlanningConfig,
    meter: Meter,
) -> tuple[list[Concept], Any]:
    """One typed ``plan.concepts`` call for a batch of slots, then the mechanical checks (ADR-0003).
    The step and the plan_concepts eval suite both use it, so the suite measures what runs."""
    listing = "\n".join(
        f"{s.id}: {s.date}, {s.channel}, theme: {s.theme or '(none)'}, pillar: {s.pillar or '(none)'}"
        + (f", near {s.moment}" if s.moment else "")
        for s in batch
    )
    photo_list = "\n".join(
        f"- {m['id']}: {m['shows']}"
        + (" (sent for this campaign)" if m["for_this_campaign"] == "yes" else "")
        for m in media
    )
    recent = "\n".join(f"- {m}: {text}" for m, text in earlier)
    avoid = (
        f"\n\nPosts from the last months: do not repeat their hooks or angles:\n{recent}" if recent else ""
    )
    user = f"Slots:\n{listing}{avoid}\n\nTemplates:\n{templates}\n\n" + quote_untrusted(
        f"Strategy:\n{strategy.model_dump_json()}\n\nClient photos:\n{photo_list or '(none)'}{notes}",
        source="strategy and media library",
    )
    result = call_structured(
        ConceptBatch,
        step="plan.concepts",
        prompt=get_prompt("plan.concepts"),
        system_values={
            "client": client,
            "max_frames": str(cfg.max_frames),
            "video_placements": ", ".join(video_placements()),
        },
        user=user,
        meter=meter,
        max_output_tokens=6000,
    )
    photos = {m["id"] for m in media}
    by_slot = {s.id: s for s in batch}
    seen: set[str] = set()
    out: list[Concept] = []
    for d in result.value.concepts:
        slot = by_slot.get(d.slot_id)
        if slot is None or d.slot_id in seen:
            continue
        seen.add(d.slot_id)
        c = check_concept(d, slot, photos, cfg, kit)
        for month, text in earlier:
            if similarity(f"{c.hook}: {c.angle}", text) >= SIMILAR:
                c.notes.append(f"Close to a {month} post (“{text[:80]}”): vary it before approving.")
                break
        out.append(c)
    return out, result


@step("plan.concepts", on_success="concepts_ready", timeout_s=1200)
def concepts_step(ctx: StepContext) -> StepOutput:
    req = _request(ctx)
    cal = ContentCalendar.model_validate(_latest(ctx, "ContentCalendar"))
    strategy = CampaignStrategy.model_validate(_latest(ctx, "CampaignStrategy"))
    cfg = planning_config()
    media = _media(ctx, req)
    with ctx.sessions() as s:
        kit, _ = current_kit(s, ctx.workspace_id)
    templates = template_lines(kit)
    client = _client(ctx)
    meter = step_meter(ctx)
    batches = [cal.slots[i : i + cfg.concept_batch] for i in range(0, len(cal.slots), cfg.concept_batch)]
    earlier: list[tuple[str, str]] = []
    with ctx.sessions() as s:
        camp = campaign_for_run(s, ctx.run_id)
        if camp is not None and camp.mode == "always_on":  # ADR-0029: do not repeat earlier months
            from athena.always_on import earlier_posts

            earlier = earlier_posts(s, camp.id, before=req.start[:7])
    notes = pinned_text(ctx) + team_notes(ctx, "posts")
    tally = ctx.tally(
        len(cal.slots),
        f"Planning {len(cal.slots)} posts in {len(batches)} batch{'es' if len(batches) != 1 else ''}",
    )

    def plan(i: int, batch: list[Slot]) -> list[Concept]:
        out, _result = plan_batch(
            batch,
            client=client,
            strategy=strategy,
            media=media,
            templates=templates,
            earlier=earlier,
            notes=notes,
            kit=kit,
            cfg=cfg,
            meter=_prefixed(meter, f"batch{i}"),
        )
        for c in out:
            tally.tick(c.hook)
        return out

    with ThreadPoolExecutor(max_workers=min(4, len(batches))) as pool:
        concepts = [c for batch in pool.map(lambda ib: plan(*ib), enumerate(batches)) for c in batch]
    if not concepts:
        raise PlanningError("No concepts could be planned for this calendar.")
    concepts = spread(concepts, kit)  # ADR-0040: variety across the month
    # "Posts only" (ADR-0063): a regenerated post keeps the id of the one it replaces in the same slot,
    # so its captions and decisions stay attached (and marked out of date) instead of orphaned.
    same_slot: dict[str, str] = {}
    for a in ctx.run_artifacts("Concept"):
        old = Concept.model_validate(a.body)
        same_slot[old.slot_id] = old.id
    concepts = [c.model_copy(update={"id": same_slot.get(c.slot_id, c.id)}) for c in concepts]
    used = evidence_inputs(ctx)
    return StepOutput(
        [NewArtifact(kind="Concept", body=c.model_dump(mode="json"), inputs=used) for c in concepts]
    )


# --- copy.humanise and copy.write_posts -----------------------------------------------------------


def latest_concepts(rows: list[Artifact]) -> list[Concept]:
    """The newest version of each concept, in calendar order."""
    by_id: dict[str, Concept] = {}
    for a in rows:
        c = Concept.model_validate(a.body)
        by_id[c.id] = c
    return sorted(by_id.values(), key=lambda c: (c.date, c.slot_id))


@step("copy.humanise", on_success="copy_ready")
def humanise_step(ctx: StepContext) -> StepOutput:
    """Lint every hook and headline; write a new version only where something was found."""
    req = _request(ctx)
    brief = _brief(ctx, req)
    pack = lint_pack(brief.languages[0] if brief.languages else "en")
    avoid = [a.value for a in brief.avoid]
    arts: list[NewArtifact] = []
    for c in latest_concepts(ctx.run_artifacts("Concept")):
        findings = lint_text(c.hook, pack, avoid=avoid)
        for f in c.frames:
            findings += lint_text(f.headline + " " + f.subline, pack, avoid=avoid)
        if findings:
            notes = list(dict.fromkeys([*c.notes, *(f"Copy check: {x.detail}" for x in findings)]))
            arts.append(
                NewArtifact(
                    kind="Concept", body=c.model_copy(update={"notes": notes}).model_dump(mode="json")
                )
            )
    return StepOutput(arts)


PLACEMENTS: dict[str, list[str]] = {
    "instagram_feed": ["instagram_feed"],
    "instagram_story": ["instagram_story"],
    "facebook_feed": ["facebook_feed"],
    "linkedin": ["linkedin"],
    "xiaohongshu": ["xiaohongshu"],
}


def write_copy(
    concept: Concept,
    strategy: CampaignStrategy,
    tone: str,
    *,
    client: str,
    meter: Meter,
    language: str = "en",
    call: Callable[..., Any] = call_structured,
    claims: ClaimsRegister | None = None,
    notes: str = "",
    alignment: StrategyAlignment | None = None,
) -> PostCopy:
    placements = PLACEMENTS.get(concept.channel, [concept.channel])
    material = quote_untrusted(
        f"Concept:\n{concept.model_dump_json(exclude={'notes', 'id'})}\n\n"
        f"Strategy: proposition {strategy.proposition}; "
        f"tone {strategy.tone}; offer {strategy.offer}\nBrand tone of voice: {tone}\n"
        f"Must include: {'; '.join(strategy.mandatory) or '(nothing)'}\n"
        f"Avoid: {'; '.join(strategy.avoid) or '(nothing)'}{_feelings(alignment)}{notes}",
        source="concept, strategy and brand",
    )
    draft = call(
        PostCopyDraft,
        step="copy.post",
        prompt=get_prompt("copy.post"),
        system_values={"client": client},
        user=f"Placements: {', '.join(placements)}\n\n{material}",
        meter=_prefixed(meter, concept.id),
        max_output_tokens=2000,
    ).value
    fixed, findings = lint_copy(
        draft.placements, mandatory=strategy.mandatory, avoid=strategy.avoid, language=language, claims=claims
    )
    rewritten = False
    if findings:
        listing = "\n".join(f"- {f.detail}" for f in findings)
        again = call(
            PostCopyDraft,
            step="copy.rewrite",
            prompt=get_prompt("copy.rewrite"),
            system_values={"client": client},
            user=quote_untrusted(
                f"Captions:\n{PostCopyDraft(placements=fixed).model_dump_json()}\n\nFindings:\n{listing}\n"
                f"Must include exactly: {'; '.join(strategy.mandatory) or '(nothing)'}",
                source="captions and checks",
            ),
            meter=_prefixed(meter, f"{concept.id}:rewrite"),
            max_output_tokens=2000,
        ).value
        fixed, findings = lint_copy(
            again.placements,
            mandatory=strategy.mandatory,
            avoid=strategy.avoid,
            language=language,
            claims=claims,
        )
        rewritten = True
    if alignment is not None and alignment.avoid_emotions:
        findings += feel_check(fixed, alignment, client=client, meter=meter, concept_id=concept.id, call=call)
    return PostCopy(concept_id=concept.id, placements=fixed, lint=findings, rewritten=rewritten)


def _feelings(a: StrategyAlignment | None) -> str:
    if a is None:
        return ""
    avoid = f"; never make them feel: {', '.join(a.avoid_emotions)}" if a.avoid_emotions else ""
    return f"\nMake people feel: {', '.join(a.emotions)}{avoid}"


def feel_check(
    placements: list[PlacementCopy],
    alignment: StrategyAlignment,
    *,
    client: str,
    meter: Meter,
    concept_id: str,
    call: Callable[..., Any] = call_structured,
) -> list[LintFinding]:
    """ADR-0062: one small typed call; each caption that risks a feeling to avoid becomes a finding."""
    captions = "\n".join(f"{p.placement}: {p.caption}" for p in placements)
    try:
        found = call(
            FeelCheck,
            step="copy.feel",
            prompt=get_prompt("copy.feel"),
            system_values={"client": client},
            user=quote_untrusted(
                f"Captions:\n{captions}\n\nShould feel: {', '.join(alignment.emotions)}\n"
                f"Feelings to avoid: {', '.join(alignment.avoid_emotions)}",
                source="captions and the agreed feelings",
            ),
            meter=_prefixed(meter, f"{concept_id}:feel"),
            max_output_tokens=600,
        ).value
    except Exception as exc:  # noqa: BLE001 - an unchecked caption is flagged for a person, never passed
        log.warning("copy.feel: %s failed: %s", concept_id, type(exc).__name__)
        return [LintFinding(rule="feeling", detail="The check against the feelings to avoid could not run.")]
    avoid = {e.lower() for e in alignment.avoid_emotions}
    return [
        LintFinding(rule="feeling", detail=f"{r.placement}: may make people feel {r.emotion}: {r.why}")
        for r in found.risks
        if r.emotion.lower() in avoid
    ]


@step("copy.write_posts", on_success="posts_ready", timeout_s=1200)
def write_posts_step(ctx: StepContext) -> StepOutput:
    req = _request(ctx)
    brief = _brief(ctx, req)
    strategy = CampaignStrategy.model_validate(_latest(ctx, "CampaignStrategy"))
    _library, kit = library_context(ctx)
    tone = (
        (", ".join(kit.tone_descriptors) + ". " + " | ".join(e.quote for e in kit.tone_examples))
        if kit
        else ""
    )
    client = _client(ctx)
    meter = step_meter(ctx)
    language = brief.languages[0] if brief.languages else "en"
    concepts = latest_concepts(ctx.run_artifacts("Concept"))
    with ctx.sessions() as s:
        claims = register_for(s, ctx.workspace_id, offer=strategy.offer, mandatory=strategy.mandatory)
    notes = team_notes(ctx, "captions")
    alignment = confirmed_alignment(ctx)
    tally = ctx.tally(len(concepts), f"Writing the captions for {len(concepts)} posts")

    def one(c: Concept) -> PostCopy | None:
        try:
            p = write_copy(
                c,
                strategy,
                tone,
                client=client,
                meter=meter,
                language=language,
                claims=claims,
                notes=notes,
                alignment=alignment,
            )
        except Exception as exc:  # noqa: BLE001 - a concept without copy is shown as such at Gate 1
            log.warning("copy.write_posts: %s failed: %s: %s", c.id, type(exc).__name__, exc)
            tally.tick(f"{c.hook}: no caption")
            return None
        tally.tick(c.hook)
        return p

    with ThreadPoolExecutor(max_workers=4) as pool:
        copies = [p for p in pool.map(one, concepts) if p is not None]
    if not copies:
        raise PlanningError("No captions could be written. Check Settings, Models.")
    return StepOutput([NewArtifact(kind="PostCopy", body=p.model_dump(mode="json")) for p in copies])


def campaign_for_run(session: Any, run_id: uuid.UUID) -> Campaign | None:
    return session.scalars(select(Campaign).where(Campaign.run_id == run_id)).first()
