"use client";

import type { CampaignDetail, PlanView } from "@athena/api-client";
import { ArrowDown, Check, CircleDashed, Hand, LoaderCircle, RefreshCw, Timer, X, Sparkles } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";

import { RegenerateForm, rerunOption } from "./regenerate";
import { ErrorHelp } from "@/components/error-help";

type Step = NonNullable<PlanView["steps"]>[number];

export const STEP_LABEL: Record<string, string> = {
  researching: "Researching the market",
  reresearching: "Researching again, keeping the rest",
  aligning: "Agreeing brand, audience, emotion and message",
  awaiting_alignment: "Confirm the alignment",
  directing: "Writing creative directions",
  awaiting_strategy_pick: "Pick a direction",
  strategising: "Writing the strategy",
  restrategising: "Writing the strategy again, keeping the rest",
  calendaring: "Planning the calendar",
  recalendaring: "Planning the calendar again, keeping the posts",
  planning: "Planning the posts",
  replanning: "Planning the posts again, keeping their captions",
  humanising: "Checking the copy",
  writing_posts: "Writing the captions",
  awaiting_gate_1: "Gate 1: check the posts",
  producing: "Making the approved posts",
  assembling: "Checking each post's frames together",
  awaiting_gate_2: "Gate 2: check the finished posts",
  exporting: "Packaging the approved posts",
  completed: "Exported",
  failed: "Stopped",
  cancelled: "Replaced by a newer plan",
};
export const WORKING = new Set(["researching", "reresearching", "aligning", "directing", "strategising", "restrategising", "calendaring", "recalendaring", "replanning", "planning", "humanising", "writing_posts", "producing", "assembling", "exporting"]);
const YOUR_TURN: Record<string, string> = {
  awaiting_alignment: "Your turn: confirm the alignment",
  awaiting_strategy_pick: "Your turn: choose a direction",
  awaiting_gate_1: "Your turn: check the posts at Gate 1",
  awaiting_gate_2: "Your turn: check the finished posts at Gate 2",
};
const SETTLED = new Set(["ready", "needs_attention", "blocked", "cancelled"]);

/** The stages of a plan, in order. `step` is the backend step that does the work; `you` marks a gate. */
type Stage = { key: string; title: string; doing: string; states: string[]; step?: string; you?: boolean };
const STAGES: Stage[] = [
  { key: "research", step: "research.run", states: ["researching", "reresearching"], title: "Research", doing: "Searching the web for competitors, offers and trends, then writing a research brief with its sources." },
  { key: "alignment", step: "strategy.align", states: ["aligning"], title: "Alignment", doing: "Agreeing the brand, the audience, what they should feel and the message, before any direction is written." },
  { key: "align_ok", states: ["awaiting_alignment"], you: true, title: "You confirm the alignment", doing: "Check what the campaign should make people feel, think and do. Edit anything, then confirm." },
  { key: "directions", step: "direct.propose", states: ["directing"], title: "Creative directions", doing: "Writing one direction for each creative lens, then keeping the three most distinct." },
  { key: "pick", states: ["awaiting_strategy_pick"], you: true, title: "You pick a direction", doing: "Choose the direction the campaign should take. You can blend in a second one and add your own ideas." },
  { key: "strategy", step: "strategy.write", states: ["strategising", "restrategising"], title: "Strategy", doing: "Turning the direction you picked into the strategy: audience, proposition, pillars and the role of each channel." },
  { key: "calendar", step: "calendar.plan", states: ["calendaring", "recalendaring"], title: "Calendar", doing: "Placing posts on dates and channels around Singapore's moments, then giving each one a theme." },
  { key: "posts", step: "plan.concepts", states: ["planning", "replanning"], title: "Posts", doing: "Planning each post: the hook, its frames, which of the client's photos to use and the template." },
  { key: "copycheck", step: "copy.humanise", states: ["humanising"], title: "Copy check", doing: "Checking every headline and hook for filler words, dashes and the brief's must-haves." },
  { key: "captions", step: "copy.write_posts", states: ["writing_posts"], title: "Captions", doing: "Writing the caption for each placement, then checking it against the brief and the brand." },
  { key: "gate1", states: ["awaiting_gate_1"], you: true, title: "Gate 1: you check the posts", doing: "Approve, edit or reject each post below. Nothing is generated until you start making the approved ones." },
  { key: "making", states: ["producing"], title: "Making the pictures", doing: "Generating the approved posts' pictures, checking each one and fixing what fails." },
  { key: "assemble", step: "set.assemble", states: ["assembling"], title: "Frames checked together", doing: "Checking that each carousel's and story's frames belong together before Gate 2." },
  { key: "gate2", states: ["awaiting_gate_2"], you: true, title: "Gate 2: you check the finished posts", doing: "Approve the finished posts, or ask for changes, before they are packaged." },
  { key: "export", step: "export.package", states: ["exporting", "completed"], title: "Export", doing: "Packaging the approved posts with their captions for publishing." },
];

const usd = (n: number) => `US$${n.toFixed(2)}`;
const day = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-SG", { weekday: "short", day: "numeric", month: "short" });

function duration(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  return m < 60 ? `${m} min ${s % 60} s` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

/** The time now, ticking every second while `on`. */
function useNow(on: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!on) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [on]);
  return now;
}

/** What a finished stage produced, in a few words. */
function summary(key: string, plan: PlanView, step?: Step): string {
  const concepts = plan.concepts ?? [];
  switch (key) {
    case "research":
      if (!plan.research) return step?.note ?? "";
      return (plan.research.sources ?? []).length === 1 ? "1 source read" : `${(plan.research.sources ?? []).length} sources read`;
    case "alignment":
      return plan.alignment ? `Feel: ${plan.alignment.emotions.join(", ")}` : "";
    case "directions":
      return plan.directions ? `${plan.directions.directions.length} directions to pick from` : step?.note ?? "";
    case "pick": {
      const d = plan.pick ? plan.directions?.directions[plan.pick.direction_index] : undefined;
      return d ? `Picked “${d.name}”` : "Picked";
    }
    case "strategy":
      return plan.strategy ? plan.strategy.big_idea : "Written";
    case "calendar":
      return plan.calendar ? `${plan.calendar.slots.length} posts on the calendar` : step?.note ?? "";
    case "posts":
      return concepts.length ? `${concepts.length} posts planned` : step?.note ?? "";
    case "captions": {
      const n = concepts.filter((v) => v.copy).length;
      return n ? `${n} of ${concepts.length} posts have captions` : step?.note ?? "";
    }
    default:
      return step?.note ?? "";
  }
}

type Status = "done" | "active" | "you" | "failed" | "upcoming";

/** Which stages to show and the state of each. Stages the run skipped (no research, an always-on month) are left out. */
function stages(plan: PlanView): { stage: Stage; status: Status; step?: Step }[] {
  const steps = new Map((plan.steps ?? []).map((s) => [s.step, s]));
  let current = STAGES.findIndex((s) => s.states.includes(plan.state));
  if (plan.state === "failed") {
    const failed = [...(plan.steps ?? [])].reverse().find((s) => s.status === "failed");
    current = STAGES.findIndex((s) => s.step && s.step === failed?.step);
  }
  const out: { stage: Stage; status: Status; step?: Step }[] = [];
  STAGES.forEach((stage, i) => {
    const step = stage.step ? steps.get(stage.step) : undefined;
    let status: Status;
    if (plan.state === "completed") status = "done";
    else if (current < 0) status = step ? (step.status === "failed" ? "failed" : "done") : "upcoming";
    else if (i < current) status = "done";
    else if (i === current) status = plan.state === "failed" ? "failed" : stage.you ? "you" : "active";
    else status = "upcoming";
    // Earlier stages this run never had (research not asked for; an always-on month starts at the calendar).
    if (status === "done" && stage.step && !step) return;
    if (status === "done" && stage.key === "pick" && !plan.pick) return;
    if (stage.key === "research" && status === "upcoming") return;
    out.push({ stage, status, step });
  });
  return out;
}

const ICON: Record<Status, { Icon: typeof Check; cls: string; label: string }> = {
  done: { Icon: Check, cls: "bg-ok/15 text-ok", label: "Done" },
  active: { Icon: LoaderCircle, cls: "bg-accent-soft text-accent", label: "Working on it now" },
  you: { Icon: Hand, cls: "bg-accent text-black", label: "Waiting for you" },
  failed: { Icon: X, cls: "bg-bad/15 text-bad", label: "Stopped here" },
  upcoming: { Icon: CircleDashed, cls: "bg-raised text-faint", label: "Still to come" },
};

/** Where each stage's own card is on the page, so a step in the panel can take you there. */
const ANCHOR: Record<string, string> = {
  research: "step-research",
  directions: "step-directions",
  pick: "step-directions",
  strategy: "step-strategy",
  calendar: "step-calendar",
  posts: "step-posts",
  copycheck: "step-posts",
  captions: "step-posts",
  gate1: "step-gate",
  making: "step-posts",
  assemble: "step-posts",
  gate2: "step-posts",
  export: "step-gate",
};

/** What each stage worked from, in a few words, with the plan's own values where it has them. */
function inputs(key: string, plan: PlanView): string[] {
  const concepts = plan.concepts ?? [];
  const picked = plan.pick ? plan.directions?.directions[plan.pick.direction_index] : undefined;
  const blend = plan.pick && plan.pick.blend_with != null ? plan.directions?.directions[plan.pick.blend_with] : undefined;
  const made = concepts.flatMap((v) => v.items ?? []);
  switch (key) {
    case "research":
      return ["The confirmed brief", "Web searches for competitors, offers and trends"];
    case "directions":
      return ["The confirmed brief", "The client's brand library", ...(plan.research ? ["The research brief"] : [])];
    case "pick":
      return [`${plan.directions?.directions.length ?? 3} creative directions`];
    case "strategy":
      return [
        picked ? `The direction you picked: “${picked.name}”` : "The direction you picked",
        ...(blend ? [`Blended with “${blend.name}”`] : []),
        ...(plan.pick?.edits ? [`Your changes: “${plan.pick.edits}”`] : []),
        "The brief and the brand library",
      ];
    case "calendar":
      return [plan.strategy ? `The strategy: “${plan.strategy.big_idea}”` : "The strategy", `The dates, ${day(plan.start)} to ${day(plan.end)}`, "Singapore's moments in those dates"];
    case "posts":
      return [plan.calendar ? `The calendar: ${plan.calendar.slots.length} slots` : "The calendar", "The client's photos", "The layout kit's templates"];
    case "copycheck":
      return ["Every hook and headline", "The brief's must-haves"];
    case "captions":
      return [`${concepts.length} posts`, "The brand voice", "Each channel's rules"];
    case "gate1":
      return [`${concepts.length} posts with their captions`];
    case "making":
      return [`The ${concepts.filter((v) => v.gate1 !== "reject").length} posts approved at Gate 1`];
    case "assemble":
      return ["Each carousel's and story's frames"];
    case "gate2":
      return [`${made.filter((i) => i.url).length} finished pictures`, ...(made.some((i) => i.state === "needs_attention" || i.state === "blocked") ? ["Some pictures need attention"] : [])];
    case "export":
      return ["The posts approved at Gate 2", "Their captions"];
    default:
      return [];
  }
}

type Row = { stage: Stage; status: Status; step?: Step };

function took(step: Step | undefined, now: number): number | null {
  return step?.started_at ? (step.finished_at ? Date.parse(step.finished_at) : now) - Date.parse(step.started_at) : null;
}

/** Every step as a button; the selected one opens below. */
function StageList({ list, plan, now, selected, onSelect }: { list: Row[]; plan: PlanView; now: number; selected: string; onSelect: (key: string) => void }) {
  const strip = useRef<HTMLOListElement>(null);
  // On a phone the steps are one swipeable row: keep the selected one in view.
  useEffect(() => {
    const ol = strip.current;
    const li = ol?.querySelector<HTMLElement>(`[data-step="${selected}"]`);
    if (ol && li && ol.scrollWidth > ol.clientWidth) ol.scrollLeft += li.getBoundingClientRect().left - ol.getBoundingClientRect().left - 16;
  }, [selected]);
  return (
    <ol
      ref={strip}
      className="relative -mx-4 flex min-w-0 snap-x gap-2 overflow-x-auto px-4 pb-1 sm:mx-0 sm:grid sm:grid-cols-3 sm:overflow-visible sm:px-0 sm:pb-0 lg:grid-cols-4 xl:grid-cols-6"
      aria-label="Plan steps"
    >
      {list.map(({ stage, status, step }) => {
        const { Icon, cls, label } = ICON[status];
        const t = took(step, now);
        const on = selected === stage.key;
        return (
          <li key={stage.key} data-step={stage.key} className="relative flex w-40 shrink-0 snap-start sm:w-auto">
            <button
              type="button"
              aria-pressed={on}
              onClick={() => onSelect(stage.key)}
              className={`flex w-full min-w-0 items-start gap-2 rounded-control border p-2.5 text-left transition-colors ${
                on ? "border-accent bg-accent-soft" : status === "you" ? "border-accent-line bg-surface hover:border-accent" : "border-line bg-surface hover:border-accent-line"
              }`}
            >
              <span aria-hidden className={`grid size-7 shrink-0 place-items-center rounded-full ${cls}`}>
                <Icon aria-hidden className={`size-3.5 ${status === "active" ? "animate-spin motion-reduce:animate-none" : ""}`} />
              </span>
              <span className="flex min-w-0 flex-col">
                <span className={`text-sm leading-tight ${status === "upcoming" ? "text-muted" : status === "failed" ? "font-semibold text-bad" : "font-semibold text-fg"}`}>
                  {stage.title}
                  <span className="sr-only">: {label}</span>
                </span>
                {status === "done" ? (
                  <span className="line-clamp-2 text-xs text-muted">
                    {summary(stage.key, plan, step)}
                    {t !== null && step?.finished_at ? ` · ${duration(t)}` : ""}
                  </span>
                ) : status === "active" ? (
                  <span className="text-xs text-accent">Now{t !== null ? ` · ${duration(t)}` : ""}</span>
                ) : status === "you" ? (
                  <span className="text-xs text-accent">Your turn</span>
                ) : status === "failed" ? (
                  <span className="text-xs text-bad">Stopped</span>
                ) : null}
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

/** The selected step: what it does, what it worked from, what it made, and what you can do with it. */
function StageDetail({ c, row, plan, now, isCurrent }: { c: CampaignDetail; row: Row; plan: PlanView; now: number; isCurrent: boolean }) {
  const [regen, setRegen] = useState(false);
  const { stage, status, step } = row;
  const option = rerunOption(plan, stage.key);
  const t = took(step, now);
  const anchor = ANCHOR[stage.key];
  const made = status === "done" ? summary(stage.key, plan, step) : "";
  const from = inputs(stage.key, plan);
  return (
    <div className="flex flex-col gap-3 rounded-control border border-line bg-sunken p-4" aria-label={`${stage.title}: details`} role="group">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-base font-semibold text-fg">{stage.title}</h3>
        <span className="text-xs text-muted">
          {ICON[status].label}
          {t !== null ? ` · ${duration(t)}` : ""}
          {step?.ai_calls && status !== "active" ? ` · ${step.ai_calls} AI call${step.ai_calls === 1 ? "" : "s"} · ${usd(step.cost_usd ?? 0)}` : ""}
        </span>
      </div>
      {isCurrent ? null : <p className="text-sm text-muted">{stage.doing}</p>}
      <div className="grid gap-3 sm:grid-cols-2">
        {from.length ? (
          <div className="flex flex-col gap-1">
            <p className="text-xs font-medium uppercase tracking-wide text-muted">Worked from</p>
            <ul className="flex flex-col gap-0.5 text-sm text-fg" aria-label={`What ${stage.title.toLowerCase()} worked from`}>
              {from.map((x) => (
                <li key={x} className="line-clamp-2">
                  {x}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {made || step?.note ? (
          <div className="flex flex-col gap-1">
            <p className="text-xs font-medium uppercase tracking-wide text-muted">{status === "done" ? "Made" : "Note"}</p>
            <p className="line-clamp-3 text-sm text-fg">{made || step?.note}</p>
          </div>
        ) : null}
      </div>
      {plan.run_id && status !== "upcoming" ? (
        <a href={`/settings/?run=${plan.run_id}#run-inspector`} className="w-fit text-xs text-muted underline">
          Look into this run (every attempt, heartbeat and error)
        </a>
      ) : null}
      {step?.log?.length ? (
        <details className="rounded-control border border-line p-2 text-sm" open={status === "active" || status === "failed"}>
          <summary className="cursor-pointer text-muted">
            Log: {step.log.length} event{step.log.length === 1 ? "" : "s"}
            {step.attempt ? ` · started ${step.attempt + 1} times (the worker restarted it)` : ""}
          </summary>
          <ol className="mt-2 flex flex-col gap-1" aria-label={`${stage.title}: log`}>
            {step.log.map((l, i) => (
              <li key={i} className="flex flex-col">
                <span className="flex flex-wrap items-baseline gap-x-2">
                  <span className={l.status === "failed" ? "font-medium text-bad" : l.status === "running" ? "font-medium text-accent" : "font-medium text-fg"}>{l.title}</span>
                  <span className="text-xs text-muted">
                    {l.status === "running" ? "now" : l.status}
                    {l.started_at ? ` · ${new Date(l.started_at).toLocaleTimeString("en-SG", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}` : ""}
                    {l.started_at && l.finished_at ? ` · ${duration(Date.parse(l.finished_at) - Date.parse(l.started_at))}` : ""}
                  </span>
                </span>
                {l.note ? <span className="text-xs text-muted">{l.note}</span> : null}
              </li>
            ))}
          </ol>
        </details>
      ) : null}
      <div className="flex flex-wrap items-center gap-2">
        {anchor && status !== "upcoming" ? (
          <Button asChild size="sm" variant="secondary">
            <a href={`#${anchor}`}>
              <ArrowDown aria-hidden className="size-4" /> {status === "you" ? "Go to it" : "Show it"}
            </a>
          </Button>
        ) : null}
        {status === "done" && option?.allowed && !regen ? (
          <Button size="sm" variant="ai" onClick={() => setRegen(true)}>
            <Sparkles aria-hidden className="size-4" /> Regenerate<span className="sr-only"> {stage.title.toLowerCase()}</span>
          </Button>
        ) : null}
        {status === "done" && option && !option.allowed && option.reason ? <span className="text-xs text-muted">Cannot regenerate now: {option.reason}</span> : null}
      </div>
      {regen && option?.allowed ? <RegenerateForm c={c} option={option} onClose={() => setRegen(false)} /> : null}
    </div>
  );
}

/** A bar that fills as parts finish; without a count it slides, so the page never looks frozen. */
function Bar({ done, total, label }: { done: number; total: number; label: string }) {
  const known = total > 0;
  const pct = known ? Math.min(100, Math.round((done / total) * 100)) : 0;
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={known ? total : undefined}
      aria-valuenow={known ? Math.min(done, total) : undefined}
      className="relative h-3 w-full overflow-hidden rounded-full bg-sunken"
    >
      {known ? (
        <span className="block h-full rounded-full bg-accent transition-[width] duration-700 ease-out" style={{ width: `${Math.max(pct, 3)}%` }} />
      ) : (
        <span className="athena-indeterminate absolute inset-y-0 w-1/3 rounded-full bg-accent" />
      )}
    </div>
  );
}

/**
 * The plan panel: what is happening now (or whose turn it is) in one compact header, every step as a
 * button, and the chosen step opened below with what it worked from, what it made, a link to its card
 * and a way to regenerate it (ADR-0063).
 */
export function PlanProgress({ c }: { c: CampaignDetail }) {
  const plan = c.plan;
  const working = Boolean(plan && WORKING.has(plan.state));
  const now = useNow(working);
  const [picked, setPicked] = useState<string | null>(null);
  if (!plan || plan.state === "cancelled") return null;
  const list = stages(plan);
  const current = list.find((x) => x.status === "active" || x.status === "you" || x.status === "failed");
  const step = current?.step;
  const failed = plan.state === "failed";
  const yourTurn = current?.status === "you";
  const retry = failed && current ? rerunOption(plan, current.stage.key) : undefined;
  const selectedKey = picked && list.some((x) => x.stage.key === picked) ? picked : (current?.stage.key ?? list[list.length - 1]?.stage.key ?? "");
  const selected = list.find((x) => x.stage.key === selectedKey);

  // Making the pictures: count the settled pictures rather than a step's parts.
  let done = step?.status === "running" ? step.done : 0;
  let total = step?.status === "running" ? step.total : 0;
  let items = step?.status === "running" ? step.items ?? [] : [];
  if (plan.state === "producing") {
    const all = (plan.concepts ?? []).flatMap((v) => v.items ?? []);
    total = all.length;
    done = all.filter((i) => SETTLED.has(i.state)).length;
    items = [];
  }
  const elapsed = step?.status === "running" && step.started_at ? now - Date.parse(step.started_at) : null;
  const headline = failed ? `Stopped at ${current?.stage.title.toLowerCase() ?? "a step"}` : yourTurn ? (YOUR_TURN[plan.state] ?? "Your turn") : (STEP_LABEL[plan.state] ?? plan.state);
  const tone = failed ? "border-bad/50 bg-bad/5" : working || yourTurn ? "border-accent-line bg-surface" : "border-line bg-surface";
  const goTo = current ? ANCHOR[current.stage.key] : undefined;

  return (
    <section aria-labelledby="plan-progress-title" className={`flex flex-col gap-4 rounded-card border-2 p-4 sm:p-5 ${tone}`}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3" role="status" aria-live="polite">
        <span className={`grid size-11 shrink-0 place-items-center rounded-card ${failed ? "bg-bad/15 text-bad" : yourTurn ? "bg-accent text-black" : "bg-accent-soft text-accent"}`}>
          {failed ? <X aria-hidden className="size-6" /> : yourTurn ? <Hand aria-hidden className="size-6" /> : working ? <LoaderCircle aria-hidden className="size-6 animate-spin motion-reduce:animate-none" /> : <Check aria-hidden className="size-6" />}
        </span>
        <div className="min-w-0 flex-1">
          <h2 id="plan-progress-title" className={`display text-xl leading-tight sm:text-2xl ${failed ? "text-bad" : "text-accent"}`}>
            {headline}
          </h2>
          <p className="text-sm text-muted">
            {failed ? "The plan stopped. Here is why:" : current?.stage.doing ?? (plan.state === "completed" ? "Every step is done; the export is ready below." : "")}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="text-xs text-muted">
            {day(plan.start)} to {day(plan.end)} · {usd(plan.cost_usd)} of AI time so far
          </span>
          {yourTurn ? (
            <Button asChild size="sm" variant="primary">
              <a href={`#${goTo ?? "plan-output"}`}>
                <ArrowDown aria-hidden className="size-4" /> Go to it
              </a>
            </Button>
          ) : null}
        </div>
      </div>

      {plan.regenerated && !failed ? (
        <p className="flex items-start gap-2 text-sm text-muted">
          <RefreshCw aria-hidden className="mt-0.5 size-4 shrink-0 text-accent" />
          <span>
            Regenerated from {STAGES.find((s) => s.key === plan.regenerated?.step)?.title.toLowerCase() ?? plan.regenerated.step}
            {plan.regenerated.by ? ` by ${plan.regenerated.by}` : ""}
            {plan.regenerated.instructions ? (
              <>
                : <span className="text-fg">“{plan.regenerated.instructions}”</span>
              </>
            ) : null}
          </span>
        </p>
      ) : null}

      {failed && plan.error ? <ErrorHelp title="The plan stopped" message={plan.error} where="campaign plan" /> : null}
      {retry?.allowed ? <RegenerateForm c={c} option={retry} retry /> : null}

      {working ? (
        <div className="flex flex-col gap-2">
          <Bar done={done} total={total} label={STEP_LABEL[plan.state] ?? plan.state} />
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted">
            {total > 0 ? (
              <span className="font-semibold text-fg">
                {Math.min(done, total)} of {total} {plan.state === "producing" ? "pictures" : "done"}
              </span>
            ) : (
              <span className="font-semibold text-fg">One AI call; this usually takes under a minute</span>
            )}
            {elapsed !== null ? (
              <span className="flex items-center gap-1">
                <Timer aria-hidden className="size-4" /> {duration(elapsed)}
              </span>
            ) : null}
            {step?.status === "running" && step.ai_calls ? (
              <span>
                {step.ai_calls} AI call{step.ai_calls === 1 ? "" : "s"} · {usd(step.cost_usd ?? 0)}
              </span>
            ) : null}
            <span className="text-xs">You can leave this page; the plan keeps going.</span>
          </div>
          {step?.status === "running" && step.note ? <p className="text-sm text-fg">{step.note}</p> : null}
        </div>
      ) : null}

      {items.length ? (
        <div className="flex flex-col gap-2">
          <p className="text-xs font-medium uppercase tracking-wide text-muted">Written so far</p>
          <ul className="grid gap-1.5 sm:grid-cols-2" aria-label="Written so far">
            {items.map((it, i) => (
              <li key={`${i}-${it}`} className="athena-appear flex items-start gap-2 rounded-control bg-sunken px-3 py-2 text-sm text-fg">
                {it.endsWith("could not be written") || it.endsWith("no caption") ? <X aria-hidden className="mt-0.5 size-4 shrink-0 text-bad" /> : <Check aria-hidden className="mt-0.5 size-4 shrink-0 text-ok" />}
                <span className="min-w-0">{it}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <StageList list={list} plan={plan} now={now} selected={selectedKey} onSelect={(k) => setPicked(k === selectedKey && picked ? null : k)} />
      {selected ? <StageDetail key={selected.stage.key} c={c} row={selected} plan={plan} now={now} isCurrent={selected.stage.key === current?.stage.key} /> : null}
    </section>
  );
}

const SEGMENT: Record<Status, string> = {
  done: "bg-ok",
  active: "bg-accent animate-pulse motion-reduce:animate-none",
  you: "bg-accent",
  failed: "bg-bad",
  upcoming: "bg-raised",
};

/** A plan in a few lines, for a card (the assistant): where it is, a bar of every step, and what is happening. */
export function PlanStepsCompact({ c }: { c: CampaignDetail }) {
  const plan = c.plan;
  if (!plan || plan.state === "cancelled") return <span className="text-[12.5px] text-muted">No plan yet.</span>;
  const list = stages(plan);
  const current = list.find((x) => x.status === "active" || x.status === "you" || x.status === "failed");
  const done = list.filter((x) => x.status === "done").length;
  const failed = plan.state === "failed";
  const yourTurn = current?.status === "you";
  const headline = failed ? `Stopped at ${current?.stage.title.toLowerCase() ?? "a step"}` : yourTurn ? (YOUR_TURN[plan.state] ?? "Your turn") : (STEP_LABEL[plan.state] ?? plan.state);
  const said = failed ? plan.error : current?.step?.status === "running" && current.step.note ? current.step.note : current?.stage.doing;
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-center gap-2">
        {WORKING.has(plan.state) ? <LoaderCircle aria-hidden className="size-3.5 animate-spin text-accent motion-reduce:animate-none" /> : yourTurn ? <Hand aria-hidden className="size-3.5 text-accent" /> : failed ? <X aria-hidden className="size-3.5 text-bad" /> : <Check aria-hidden className="size-3.5 text-ok" />}
        <span className={`flex-1 text-[12.5px] font-semibold ${failed ? "text-bad" : "text-fg"}`}>{headline}</span>
        <span className="text-[11px] text-muted">
          {done} of {list.length} steps
        </span>
      </div>
      <ol className="flex gap-1" aria-label="Plan steps">
        {list.map(({ stage, status }) => (
          <li key={stage.key} className={`relative h-1.5 flex-1 rounded-full ${SEGMENT[status]}`} title={`${stage.title}: ${ICON[status].label}`}>
            <span className="sr-only">
              {stage.title}: {ICON[status].label}
            </span>
          </li>
        ))}
      </ol>
      {said ? <span className="line-clamp-2 text-[11.5px] text-muted">{said}</span> : null}
    </div>
  );
}
