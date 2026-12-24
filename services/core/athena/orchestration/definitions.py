"""Transition tables for runs and work items (ADR-0002).

A machine is plain data: ``(state, event) -> Transition(to, enqueue)``. Nothing here touches the
database; ``engine.py`` applies transitions inside a transaction. Every pair that is not in a
table is illegal, and ``Machine.next`` raises for it, so the tables are exhaustive by construction.
The run diagram is in docs/architecture/overview.md, section 3; keep the two in step.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field


class IllegalTransition(Exception):
    def __init__(self, machine: str, state: str, event: str) -> None:
        super().__init__(f"{machine}: no transition from {state!r} on {event!r}")
        self.machine, self.state, self.event = machine, state, event


@dataclass(frozen=True)
class Transition:
    to: str
    enqueue: tuple[str, ...] = ()
    # Spend gate (ADR-0044): the caller must have passed the budget check before applying it.
    budget_checked: bool = False


@dataclass(frozen=True)
class Machine:
    name: str
    initial: str
    final: frozenset[str]
    table: Mapping[tuple[str, str], Transition]
    states: frozenset[str] = field(init=False)
    events: frozenset[str] = field(init=False)

    def __post_init__(self) -> None:
        states = {self.initial, *self.final}
        for (src, _event), t in self.table.items():
            states.update((src, t.to))
        object.__setattr__(self, "states", frozenset(states))
        object.__setattr__(self, "events", frozenset(e for _s, e in self.table))
        for (src, event), _t in self.table.items():
            if src in self.final:
                raise ValueError(f"{self.name}: final state {src!r} has a transition on {event!r}")

    def next(self, state: str, event: str) -> Transition:
        try:
            return self.table[(state, event)]
        except KeyError:
            raise IllegalTransition(self.name, state, event) from None

    def allowed_events(self, state: str) -> frozenset[str]:
        return frozenset(e for s, e in self.table if s == state)


def _with_common(
    table: dict[tuple[str, str], Transition],
    *,
    cancellable: Iterable[str],
    failable: Iterable[str],
    failed: str,
) -> dict[tuple[str, str], Transition]:
    """Add the transitions every machine shares: cancel from anywhere, step_failed from working states."""
    for s in cancellable:
        table[(s, "cancel")] = Transition("cancelled")
    for s in failable:
        table.setdefault((s, "step_failed"), Transition(failed))
    return table


# --- campaign run (overview section 3, ADR-0002 as amended by ADR-0038/0039) -----------------

_CAMPAIGN_WORKING = (
    "ingesting",
    "extracting_brand",
    "researching",
    "aligning",
    "directing",
    "strategising",
    "calendaring",
    # ADR-0063 "this step only": the step runs again and the plan goes back to Gate 1 with the later
    # steps' output kept and marked out of date.
    "reresearching",
    "restrategising",
    "recalendaring",
    "replanning",
    "planning",
    "humanising",
    "writing_posts",
    "producing",
    "assembling",
    "exporting",
)
_CAMPAIGN_WAITING = (
    "brandkit_check",
    "awaiting_alignment",
    "awaiting_strategy_pick",
    "awaiting_gate_1",
    "awaiting_gate_2",
)

CAMPAIGN = Machine(
    name="campaign",
    initial="created",
    final=frozenset({"failed", "cancelled"}),
    table=_with_common(
        {
            ("created", "start"): Transition("ingesting", ("ingest.crawl",)),
            # Planning from a confirmed brief, with the brand library already built (ADR-0054);
            # research joins in Phase 4 (ADR-0010).
            # ADR-0062: brand, audience, emotion and message are agreed before the directions.
            ("created", "plan"): Transition("aligning", ("strategy.align",)),
            ("created", "rerun_alignment"): Transition("aligning", ("strategy.align",)),
            ("aligning", "aligned"): Transition("awaiting_alignment"),
            ("awaiting_alignment", "alignment_confirmed"): Transition("directing", ("direct.propose",)),
            ("awaiting_alignment", "idle_timeout"): Transition("archived"),
            # Always-on months reuse the standing strategy and start at the calendar (ADR-0029).
            ("created", "reuse"): Transition("calendaring", ("calendar.plan",)),
            # A plan that asks for research first (ADR-0010) runs it before the directions.
            ("created", "research"): Transition("researching", ("research.run",)),
            # Regenerating a plan step starts a new run there, with the earlier steps' outputs copied
            # in (ADR-0063); it runs forward to the next stop.
            ("created", "rerun_research"): Transition("researching", ("research.run",)),
            ("created", "rerun_directions"): Transition("directing", ("direct.propose",)),
            ("created", "rerun_strategy"): Transition("strategising", ("strategy.write",)),
            ("created", "rerun_calendar"): Transition("calendaring", ("calendar.plan",)),
            ("created", "rerun_posts"): Transition("planning", ("plan.concepts",)),
            ("created", "rerun_captions"): Transition("writing_posts", ("copy.write_posts",)),
            ("created", "only_research"): Transition("reresearching", ("research.run",)),
            ("reresearching", "research_ready"): Transition("awaiting_gate_1"),
            ("reresearching", "research_degraded"): Transition("awaiting_gate_1"),
            ("created", "only_posts"): Transition("replanning", ("plan.concepts",)),
            ("replanning", "concepts_ready"): Transition("awaiting_gate_1"),
            ("created", "only_strategy"): Transition("restrategising", ("strategy.write",)),
            ("restrategising", "strategy_ready"): Transition("awaiting_gate_1"),
            ("created", "only_calendar"): Transition("recalendaring", ("calendar.plan",)),
            ("recalendaring", "calendar_ready"): Transition("awaiting_gate_1"),
            ("ingesting", "crawl_ready"): Transition("extracting_brand", ("brand.extract",)),
            ("extracting_brand", "brand_ready"): Transition("brandkit_check"),
            ("brandkit_check", "brandkit_confirmed"): Transition("researching", ("research.run",)),
            ("researching", "research_ready"): Transition("aligning", ("strategy.align",)),
            ("researching", "research_degraded"): Transition("aligning", ("strategy.align",)),
            ("directing", "directions_ready"): Transition("awaiting_strategy_pick"),
            ("awaiting_strategy_pick", "direction_picked"): Transition("strategising", ("strategy.write",)),
            ("strategising", "strategy_ready"): Transition("calendaring", ("calendar.plan",)),
            ("calendaring", "calendar_ready"): Transition("planning", ("plan.concepts",)),
            ("planning", "concepts_ready"): Transition("humanising", ("copy.humanise",)),
            ("humanising", "copy_ready"): Transition("writing_posts", ("copy.write_posts",)),
            ("writing_posts", "posts_ready"): Transition("awaiting_gate_1"),
            # Gate 1 approval creates the work items in the same transaction (one per frame per
            # ratio of each approved concept), after the budget check; nothing to enqueue here.
            ("awaiting_gate_1", "gate1_approved"): Transition("producing", budget_checked=True),
            ("awaiting_gate_1", "gate1_changes_requested"): Transition("planning", ("plan.concepts",)),
            # ADR-0038: each post's frames become an AssetSet with the set checks before Gate 2.
            ("producing", "items_settled"): Transition("assembling", ("set.assemble",)),
            ("assembling", "assembled"): Transition("awaiting_gate_2"),
            ("awaiting_gate_2", "gate2_revise"): Transition(
                "producing", ("produce.fan_out",), budget_checked=True
            ),
            ("awaiting_gate_2", "export_requested"): Transition("exporting", ("export.package",)),
            ("exporting", "export_ready"): Transition("completed"),
            ("completed", "reopen"): Transition("awaiting_gate_2"),
            ("awaiting_strategy_pick", "idle_timeout"): Transition("archived"),
            ("awaiting_gate_1", "idle_timeout"): Transition("archived"),
            ("awaiting_gate_2", "idle_timeout"): Transition("archived"),
            ("archived", "resume_alignment"): Transition("awaiting_alignment"),
            ("archived", "resume_strategy_pick"): Transition("awaiting_strategy_pick"),
            ("archived", "resume_gate_1"): Transition("awaiting_gate_1"),
            ("archived", "resume_gate_2"): Transition("awaiting_gate_2"),
        },
        cancellable=("created", *_CAMPAIGN_WORKING, *_CAMPAIGN_WAITING, "completed", "archived"),
        failable=_CAMPAIGN_WORKING,
        failed="failed",
    ),
)

# --- image work item, one per concept frame per ratio (overview section 3) -------------------

_ITEM_WORKING = ("compiling", "preparing", "generating", "qa", "fixing", "deriving")

WORK_ITEM_IMAGE = Machine(
    name="work_item.image",
    initial="created",
    final=frozenset({"needs_attention", "blocked", "cancelled"}),
    table=_with_common(
        {
            ("created", "start"): Transition("compiling", ("spec.compile",)),
            # A carousel frame that takes frame 1's picture as its continuity reference (ADR-0038)
            # waits until frame 1 has settled; the release raises "start" on it.
            ("created", "wait"): Transition("waiting"),
            ("waiting", "start"): Transition("compiling", ("spec.compile",)),
            ("compiling", "spec_ready_generated"): Transition("generating", ("image.generate",)),
            ("compiling", "spec_ready_supplied"): Transition("preparing", ("media.prepare",)),
            ("preparing", "prepared"): Transition("qa", ("qa.check",)),
            ("generating", "generated"): Transition("qa", ("qa.check",)),
            ("qa", "qa_pass"): Transition("ready"),
            ("qa", "qa_fail_retryable"): Transition("fixing", ("fix.patch",)),
            ("qa", "qa_fail_final"): Transition("needs_attention"),
            ("qa", "qa_blocked"): Transition("blocked"),
            ("fixing", "fix_ready"): Transition("generating", ("image.generate",)),
            ("ready", "derive_requested"): Transition("deriving", ("image.derive",)),
            ("deriving", "derived"): Transition("qa", ("qa.check",)),
        },
        cancellable=("created", "waiting", *_ITEM_WORKING, "ready"),
        failable=_ITEM_WORKING,
        failed="needs_attention",
    ),
)

# A work item counts as settled for fan-in (producing -> awaiting_gate_2) in these states.
WORK_ITEM_SETTLED = frozenset({"ready", "needs_attention", "blocked", "cancelled"})

MAX_FIX_ATTEMPTS = 2  # ADR-0003: generate -> QA -> fix, at most two retries


def qa_failure_event(fix_attempts: int, *, supplied_plate: bool) -> str:
    """Which event a failed QAReport raises. Supplied plates are never regenerated (ADR-0037)."""
    if supplied_plate or fix_attempts >= MAX_FIX_ATTEMPTS:
        return "qa_fail_final"
    return "qa_fail_retryable"


# --- brand library build, once per client and on "Refresh from website" (ADR-0009, ADR-0030) -----

_LIBRARY_WORKING = ("crawling", "measuring", "analysing_social", "interpreting")

BRAND_LIBRARY = Machine(
    name="brand_library",
    initial="created",
    final=frozenset({"confirmed", "failed", "cancelled"}),
    table=_with_common(
        {
            ("created", "start"): Transition("crawling", ("ingest.crawl",)),
            ("crawling", "crawl_ready"): Transition("measuring", ("brand.measure",)),
            ("measuring", "measured"): Transition("analysing_social", ("social.analyse",)),
            ("analysing_social", "social_ready"): Transition("interpreting", ("brand.interpret",)),
            ("interpreting", "library_ready"): Transition("awaiting_review"),
            ("awaiting_review", "library_confirmed"): Transition("confirmed"),
        },
        cancellable=("created", *_LIBRARY_WORKING, "awaiting_review"),
        failable=_LIBRARY_WORKING,
        failed="failed",
    ),
)

# --- a set of posts made outside a campaign: one photo, one or more ratios (ADR-0037) ----------
# Work items do the work; the run waits for them to settle, then for an internal review.

POST_SET = Machine(
    name="post_set",
    initial="created",
    final=frozenset({"approved", "cancelled"}),
    table=_with_common(
        {
            ("created", "start"): Transition("producing"),
            # set.assemble writes one AssetSet per ratio and checks the frames belong together.
            ("producing", "items_settled"): Transition("assembling", ("set.assemble",)),
            ("assembling", "assembled"): Transition("review"),
            ("review", "approve"): Transition("approved"),
        },
        cancellable=("created", "producing", "assembling", "review"),
        failable=("assembling",),
        failed="review",
    ),
)

# A short clip from a finished picture (ADR-0008): submit, wait for it, store it.
WORK_ITEM_VIDEO = Machine(
    name="work_item.video",
    initial="created",
    final=frozenset({"needs_attention", "cancelled"}),
    table=_with_common(
        {
            # ADR-0008: submit, then wait without holding a worker; the reconciler looks every minute.
            ("created", "start"): Transition("animating", ("video.submit",)),
            ("animating", "video_submitted"): Transition("rendering"),
            ("rendering", "video_completed"): Transition("storing", ("video.store",)),
            ("rendering", "video_failed"): Transition("needs_attention"),
            ("storing", "video_ready"): Transition("ready"),
        },
        cancellable=("created", "animating", "rendering", "storing", "ready"),
        failable=("animating", "storing"),
        failed="needs_attention",
    ),
)

# A multi-shot reel (ADR-0038): it waits, holding no worker, until every shot (a work_item.video of
# the same run) has settled, then the shots are joined. A shot that stopped stops the reel with a
# reason; nothing more is spent, because assembling costs nothing. A stopped reel is not final: when a
# person makes that one shot again (a new clip, ADR-0038) the reel resumes waiting for it, and the other
# shots are kept.
WORK_ITEM_REEL = Machine(
    name="work_item.reel",
    initial="created",
    final=frozenset({"cancelled"}),
    table=_with_common(
        {
            ("created", "wait"): Transition("waiting"),
            ("waiting", "start"): Transition("assembling", ("reel.assemble",)),
            ("assembling", "reel_ready"): Transition("ready"),
            ("needs_attention", "resume"): Transition("waiting"),
        },
        cancellable=("created", "waiting", "assembling", "ready", "needs_attention"),
        failable=("assembling",),
        failed="needs_attention",
    ),
)

# More options for a picture from Higgsfield's Ads Studio (ADR-0048): one request, up to eight plates.
WORK_ITEM_BATCH = Machine(
    name="work_item.batch",
    initial="created",
    final=frozenset({"needs_attention", "cancelled"}),
    table=_with_common(
        {
            ("created", "start"): Transition("generating", ("preset.batch",)),
            ("generating", "batch_ready"): Transition("ready"),
        },
        cancellable=("created", "generating", "ready"),
        failable=("generating",),
        failed="needs_attention",
    ),
)

# ADR-0061: reading competitors' public posts, per client, refreshed when staff ask.
COMPETITORS = Machine(
    name="competitors",
    initial="created",
    final=frozenset({"ready", "failed", "cancelled"}),
    table=_with_common(
        {
            ("created", "start"): Transition("collecting", ("social.collect",)),
            ("collecting", "collected"): Transition("reading_sites", ("competitor.sites",)),
            ("reading_sites", "sites_read"): Transition("reading_ads", ("competitor.ads",)),  # ADR-0071
            ("reading_ads", "ads_read"): Transition("analysing", ("social.post_analysis",)),  # ADR-0010
            ("analysing", "analysed"): Transition("breaking_down", ("social.reel_breakdown",)),
            ("breaking_down", "reels_done"): Transition("landscaping", ("social.landscape",)),  # ADR-0061
            ("landscaping", "landscaped"): Transition("ready"),
        },
        cancellable=(
            "created",
            "collecting",
            "reading_sites",
            "reading_ads",
            "analysing",
            "breaking_down",
            "landscaping",
        ),
        failable=("collecting", "reading_sites", "reading_ads", "analysing", "breaking_down", "landscaping"),
        failed="failed",
    ),
)

# ADR-0061, the social research panel: the AI analyses one competitor read again, on demand, without reading
# the pages again. The read's posts and websites are copied into the run before it starts.
COMPETITOR_ANALYSIS = Machine(
    name="competitor_analysis",
    initial="created",
    final=frozenset({"ready", "failed", "cancelled"}),
    table=_with_common(
        {
            ("created", "start"): Transition("analysing", ("social.post_analysis",)),
            ("analysing", "analysed"): Transition("breaking_down", ("social.reel_breakdown",)),
            ("breaking_down", "reels_done"): Transition("landscaping", ("social.landscape",)),
            ("landscaping", "landscaped"): Transition("ready"),
        },
        cancellable=("created", "analysing", "breaking_down", "landscaping"),
        failable=("analysing", "breaking_down", "landscaping"),
        failed="failed",
    ),
)

MACHINES: dict[str, Machine] = {
    m.name: m
    for m in (
        CAMPAIGN,
        WORK_ITEM_IMAGE,
        WORK_ITEM_VIDEO,
        WORK_ITEM_REEL,
        WORK_ITEM_BATCH,
        BRAND_LIBRARY,
        POST_SET,
        COMPETITORS,
        COMPETITOR_ANALYSIS,
    )
}


def register(machine: Machine) -> Machine:
    """Register an extra machine (used by test fixtures)."""
    existing = MACHINES.get(machine.name)
    if existing is not None and existing != machine:
        raise ValueError(f"machine {machine.name!r} is already registered")
    MACHINES[machine.name] = machine
    return machine


def get_machine(name: str) -> Machine:
    return MACHINES[name]
