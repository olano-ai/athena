"use client";

import { type CampaignDetail, type PlanView, type StrategyAlignment, useApproveGateOne, useFundingOptions, useConfirmAlignment, useEditPlanStep, useRewriteCaptions, useDecideConcept, useExportCampaign, useLocalise, usePlanMonth, useReopenConcept, usePickStrategy, usePlanCampaign, useResumeCampaign, useCompetitorReads } from "@athena/api-client";
import { Film, RefreshCw, CalendarDays, CalendarRange, Search, Check, Compass, Target, Download, LayoutGrid, LoaderCircle, Route, Plus, Sparkles, X } from "lucide-react";
import { type KeyboardEvent, useState } from "react";

import { AiProgress } from "@/components/ai-progress";
import { AREA, FIELD, Field, Pill, Section } from "@/components/brief-parts";
import { EditWithAI } from "@/components/edit-with-ai";
import { OutOfDateBadge } from "@/components/out-of-date";
import { FAILED, FailedFrame } from "@/components/failed-frame";
import { ReelMaker } from "@/components/reel-maker";
import { VideoMaker } from "@/components/video-maker";
import { ResultBox } from "@/components/result-box";

import { ClientDecision, ClientFeedback, needsClient } from "./client-review";
import { ReviewLinksPanel } from "./review-links";
import { PinnedSocial, type SocialSelection, SocialResearch } from "./social-research";
import { STEP_LABEL, WORKING } from "./progress";
import { Regenerate } from "./regenerate";
import { Versions } from "./versions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ErrorHelp } from "@/components/error-help";

type Concept = NonNullable<PlanView["concepts"]>[number];

const CHANNEL: Record<string, string> = {
  instagram_feed: "Instagram feed",
  instagram_story: "Instagram story",
  facebook_feed: "Facebook",
  linkedin: "LinkedIn",
  xiaohongshu: "Xiaohongshu",
};
const usd = (n: number) => `US$${n.toFixed(2)}`;
const day = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-SG", { weekday: "short", day: "numeric", month: "short" });

/** On a phone every control in the review area is at least 44 px, big enough for a thumb (ADR-0050). */
const THUMB = "max-sm:[&_button]:min-h-11 max-sm:[&_button]:min-w-11 max-sm:[&_select]:min-h-11 max-sm:[&_input:not([type=checkbox],[type=radio])]:min-h-11 max-sm:[&_summary]:py-3";
/** A long button label takes a second line on a phone instead of running off the screen. */
const WRAP = "max-sm:h-auto max-sm:whitespace-normal max-sm:py-2";

/** What research found (ADR-0010), every finding linked to its sources. */
function Research({ c, plan }: { c: CampaignDetail; plan: PlanView }) {
  const rb = plan.research;
  if (!rb) return null;
  const sources = new Map((rb.sources ?? []).map((s) => [s.id, s]));
  const cite = (ids?: string[]) =>
    (ids ?? []).map((id) => {
      const s = sources.get(id);
      return s ? (
        <a key={id} href={s.url} target="_blank" rel="noreferrer" className="ml-1 text-xs underline" title={s.title}>
          {id}
        </a>
      ) : null;
    });
  return (
    <Section id="step-research" icon={Search} title="Research" description={rb.market_snapshot}>
      {rb.degraded ? <ResultBox info="Partly done" note={rb.degraded} /> : null}
      {rb.angles?.length ? (
        <ul className="flex flex-col gap-2 text-sm">
          {rb.angles.map((a, i) => (
            <li key={i}>
              <span className="font-medium">{a.insight}</span>
              {a.why_now ? <span className="text-muted"> · {a.why_now}</span> : null}
              {cite(a.source_ids)}
            </li>
          ))}
        </ul>
      ) : null}
      {rb.competitors?.length ? (
        <p className="text-sm text-muted">
          Competitors:{" "}
          {rb.competitors.map((c, i) => (
            <span key={i}>
              {i ? "; " : ""}
              {c.name}
              {c.offers ? ` (${c.offers})` : ""}
              {cite(c.source_ids)}
            </span>
          ))}
        </p>
      ) : null}
      {rb.risks?.length ? <p className="text-sm text-warn">Claims we cannot make: {rb.risks.join("; ")}</p> : null}
      {rb.search_demand?.length ? (
        <div className="flex flex-col gap-1 text-sm">
          <p className="font-medium">Search demand on Google Singapore</p>
          <ul aria-label="Search demand on Google Singapore" className="flex flex-wrap gap-1">
            {rb.search_demand.map((d) => (
              <li key={d.keyword} className="rounded-control bg-raised px-2 py-0.5 text-xs">
                {d.keyword}
                <span className="text-muted"> · {d.monthly_searches != null ? `${d.monthly_searches.toLocaleString("en-SG")} a month` : "volume unknown"}</span>
              </li>
            ))}
          </ul>
          <p className="text-xs text-muted">Monthly searches from DataForSEO. Google&apos;s top results are among the sources.</p>
        </div>
      ) : null}
      <p className="text-xs text-muted">
        {(rb.sources ?? []).length} sources read{rb.dropped ? `; ${rb.dropped} finding(s) left out because no source backed them` : ""}.
      </p>
      <Regenerate c={c} plan={plan} step="research" />
    </Section>
  );
}

function StartPlan({ c, again }: { c: CampaignDetail; again?: boolean }) {
  const plan = usePlanCampaign(c.id);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [research, setResearch] = useState(false);
  // The social research panel (#77): nothing is used unless someone picks a snapshot and ticks findings.
  const [social, setSocial] = useState<SocialSelection | null>(null);
  const reads = useCompetitorReads(c.client_id, c.id);
  const latest = reads.data?.[0]?.landscape_id;
  const competitors = social ?? (latest ? { landscape_id: latest, findings: [] } : null);
  return (
    <Section
      icon={Route}
      title={again ? "Plan again" : "Plan the campaign"}
      description="Athena writes three creative directions for you to pick from, then the strategy, a calendar with Singapore's dates, the posts and their captions. Nothing is generated until Gate 1."
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Field id="plan-start" label="Start (optional)" help="Taken from the brief if empty">
          <Input id="plan-start" type="date" className={FIELD} value={start} onChange={(e) => setStart(e.target.value)} />
        </Field>
        <Field id="plan-end" label="End (optional)" help="Four weeks if the brief has no end">
          <Input id="plan-end" type="date" className={FIELD} value={end} onChange={(e) => setEnd(e.target.value)} />
        </Field>
      </div>
      <SocialResearch clientId={c.client_id} campaignId={c.id} onSelect={setSocial} />
      <label htmlFor="plan-research" className="flex items-start gap-3 text-sm">
        <input id="plan-research" type="checkbox" className="mt-1 accent-[var(--athena-accent)]" checked={research} onChange={(e) => setResearch(e.target.checked)} />
        <span className="flex flex-col">
          <span className="font-medium">Research the market first</span>
          <span className="text-xs text-muted">Up to ten web searches on competitors, offers and trends; the directions cite what they found.</span>
        </span>
      </label>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="ai" size="lg" disabled={plan.isPending} onClick={() => plan.mutate({ start: start || null, end: end || null, cadence: {}, research, competitors })}>
          <Sparkles aria-hidden />
          {plan.isPending ? "Starting…" : again ? "Plan again" : "Plan the campaign"}
        </Button>
        <span className="text-sm text-muted">About US$0.50 to US$1.50 of AI time, on the agency&apos;s account.</span>
      </div>
      {plan.error ? <ResultBox ok={false} title="Could not do that" note={plan.error.message} /> : null}
    </Section>
  );
}

/** ADR-0063: hand-edit one direction before picking; the edit is a new version by this person. */
function DirectionEditor({ c, plan, index, done }: { c: CampaignDetail; plan: PlanView; index: number; done: () => void }) {
  const all = plan.directions!;
  const d = all.directions[index]!;
  const save = useEditPlanStep(c.id);
  const [f, setF] = useState({ name: d.name, big_idea: d.big_idea, emotion: d.emotion ?? "", message: d.message ?? "", tone: d.tone, visual_direction: d.visual_direction });
  const fields: [keyof typeof f, string, number][] = [["name", "Name", 60], ["big_idea", "Big idea", 300], ["emotion", "Feeling", 60], ["message", "Takeaway", 200], ["tone", "Tone", 200], ["visual_direction", "Look", 400]];
  const body = { ...all, directions: all.directions.map((x, i) => (i === index ? { ...x, ...f } : x)) };
  return (
    <div className="flex flex-col gap-3 rounded-card border border-line p-4" role="group" aria-label={`Edit ${d.name}`}>
      {fields.map(([k, label, max]) => (
        <Field key={k} id={`dir-${k}`} label={label}>
          <textarea id={`dir-${k}`} rows={k === "name" || k === "emotion" ? 1 : 2} maxLength={max} className={AREA} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
        </Field>
      ))}
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" disabled={save.isPending || !f.name.trim() || !f.big_idea.trim()} onClick={() => save.mutate({ step: "directions", body }, { onSuccess: done })}>
          {save.isPending ? "Saving…" : "Save the direction"}
        </Button>
        <Button variant="ghost" onClick={done}>
          Cancel
        </Button>
      </div>
      {save.error ? <ResultBox ok={false} title="Could not do that" note={save.error.message} /> : null}
    </div>
  );
}

function Pick({ c, plan }: { c: CampaignDetail; plan: PlanView }) {
  const pick = usePickStrategy(c.id);
  const [chosen, setChosen] = useState(0);
  const [editing, setEditing] = useState(false);
  const [blend, setBlend] = useState<number | null>(null);
  const [edits, setEdits] = useState("");
  const [ideas, setIdeas] = useState("");
  const dirs = plan.directions?.directions ?? [];
  return (
    <Section id="step-directions" icon={Compass} title="Pick a direction" description={plan.directions?.note || "Choose the direction the campaign should take. You can blend in a second one and add your own ideas."}>
      <fieldset className="grid gap-3 lg:grid-cols-3">
        <legend className="sr-only">Creative directions</legend>
        {dirs.map((d, i) => (
          <label key={i} className={`flex cursor-pointer flex-col gap-2 rounded-card border p-4 ${chosen === i ? "border-accent-line bg-accent-soft" : "border-line"}`}>
            <span className="flex items-center gap-2">
              <input type="radio" name="direction" className="accent-[var(--athena-accent)]" checked={chosen === i} onChange={() => setChosen(i)} />
              <b className="display text-lg text-accent">{d.name}</b>
            </span>
            <span className="text-sm text-fg">{d.big_idea}</span>
            {d.emotion ? <span className="text-xs text-fg">Feeling: {d.emotion}{d.message ? `. Takeaway: ${d.message}` : ""}</span> : null}
            <span className="text-xs text-muted">Tone: {d.tone}</span>
            <span className="text-xs text-muted">Look: {d.visual_direction}</span>
            {d.sample_headlines?.length ? (
              <ul className="list-disc pl-4 text-sm">
                {d.sample_headlines.map((h, j) => (
                  <li key={j}>{h}</li>
                ))}
              </ul>
            ) : null}
            {d.why_it_fits ? <span className="text-xs text-muted">{d.why_it_fits}</span> : null}
          </label>
        ))}
      </fieldset>
      {editing && dirs[chosen] ? (
        <DirectionEditor key={chosen} c={c} plan={plan} index={chosen} done={() => setEditing(false)} />
      ) : dirs[chosen] ? (
        <div>
          <Button variant="ghost" size="sm" onClick={() => setEditing(true)}>
            Edit {dirs[chosen].name}
          </Button>
        </div>
      ) : null}
      <div className="grid gap-4 lg:grid-cols-3">
        <Field id="blend" label="Blend in (optional)">
          <select id="blend" className={`h-10 rounded-control border px-3 text-sm text-fg ${FIELD}`} value={blend ?? ""} onChange={(e) => setBlend(e.target.value === "" ? null : Number(e.target.value))}>
            <option value="">Nothing</option>
            {dirs.map((d, i) =>
              i === chosen ? null : (
                <option key={i} value={i}>
                  {d.name}
                </option>
              ),
            )}
          </select>
        </Field>
        <Field id="edits" label="Your changes (optional)">
          <textarea id="edits" rows={3} className={AREA} value={edits} maxLength={1500} onChange={(e) => setEdits(e.target.value)} placeholder="e.g. less formal, more about the morning queue" />
        </Field>
        <Field id="ideas" label="Your own ideas (optional)">
          <textarea id="ideas" rows={3} className={AREA} value={ideas} maxLength={1500} onChange={(e) => setIdeas(e.target.value)} placeholder="Anything the client or the team already has in mind" />
        </Field>
      </div>
      <div>
        <Button variant="ai" size="lg" disabled={pick.isPending || !dirs.length} onClick={() => pick.mutate({ direction_index: chosen, blend_with: blend, edits, own_ideas: ideas })}>
          <Sparkles aria-hidden />
          {pick.isPending ? "Saving…" : "Use this direction"}
        </Button>
      </div>
      {pick.error ? <ResultBox ok={false} title="Could not do that" note={pick.error.message} /> : null}
      <Regenerate c={c} plan={plan} step="directions" />
    </Section>
  );
}

/** The directions after the pick (ADR-0063): what was offered and what the team chose. */
const list = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

/**
 * ADR-0062: brand, audience, emotion and message, agreed before any direction is written. At the
 * soft gate the team confirms it as written or edits it (a new version); afterwards it is shown.
 */
function Alignment({ c, plan }: { c: CampaignDetail; plan: PlanView }) {
  const a = plan.alignment;
  const confirm = useConfirmAlignment(c.id);
  const waiting = plan.state === "awaiting_alignment";
  const [f, setF] = useState(() => ({
    positioning: a?.positioning ?? "",
    who: a?.audience.who ?? "",
    emotions: (a?.emotions ?? []).join(", "),
    avoid: (a?.avoid_emotions ?? []).join(", "),
    think: a?.think ?? "",
    act: a?.do ?? "",
    apart: a?.stand_apart ?? "",
  }));
  if (!a) return null;
  const edited: StrategyAlignment = {
    ...a,
    positioning: f.positioning.trim(),
    audience: { ...a.audience, who: f.who.trim() },
    emotions: list(f.emotions).slice(0, 2),
    avoid_emotions: list(f.avoid).slice(0, 3),
    think: f.think.trim(),
    do: f.act.trim(),
    stand_apart: f.apart.trim(),
  };
  const changed = JSON.stringify(edited) !== JSON.stringify(a);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  return (
    <Section icon={Target} title="Alignment" description={waiting ? "What every post must serve. Edit anything that is off, then confirm; the directions are written from this." : `Agreed${a.edited_by ? ` and edited by ${a.edited_by}` : ""}: every direction and caption follows it.`}>
      {waiting ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field id="al-pos" label="Brand, in one sentence">
            <textarea id="al-pos" rows={2} className={AREA} value={f.positioning} onChange={set("positioning")} />
          </Field>
          <Field id="al-who" label="Audience">
            <textarea id="al-who" rows={2} className={AREA} value={f.who} onChange={set("who")} />
          </Field>
          <Field id="al-feel" label="They should feel" help="One or two feelings, separated by commas.">
            <Input id="al-feel" value={f.emotions} onChange={set("emotions")} />
          </Field>
          <Field id="al-avoid" label="They must not feel" help="Up to three, separated by commas.">
            <Input id="al-avoid" value={f.avoid} onChange={set("avoid")} />
          </Field>
          <Field id="al-think" label="Afterwards they think">
            <Input id="al-think" value={f.think} onChange={set("think")} />
          </Field>
          <Field id="al-do" label="Afterwards they do">
            <Input id="al-do" value={f.act} onChange={set("act")} />
          </Field>
          <div className="sm:col-span-2">
            <Field id="al-apart" label="How to stand apart (optional)">
              <Input id="al-apart" value={f.apart} onChange={set("apart")} />
            </Field>
          </div>
          <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
            <Button variant="ai" disabled={confirm.isPending || !edited.emotions.length || !edited.think || !edited.do} onClick={() => confirm.mutate(changed ? edited : null)}>
              <Sparkles aria-hidden />
              {confirm.isPending ? <LoaderCircle aria-hidden className="size-4 animate-spin" /> : <Check aria-hidden className="size-4" />}
              {changed ? "Save my changes and write the directions" : "Confirm and write the directions"}
            </Button>
          </div>
          {confirm.error ? <ResultBox ok={false} title="Could not do that" note={confirm.error.message} /> : null}
        </div>
      ) : (
        <dl className="grid gap-2 text-sm sm:grid-cols-2">
          <div><dt className="text-muted">Brand</dt><dd>{a.positioning}</dd></div>
          <div><dt className="text-muted">Audience</dt><dd>{a.audience.who}</dd></div>
          <div><dt className="text-muted">They should feel</dt><dd>{a.emotions.join(", ")}{a.avoid_emotions?.length ? ` (never ${a.avoid_emotions.join(", ")})` : ""}</dd></div>
          <div><dt className="text-muted">Then think and do</dt><dd>{a.think} {a.do}</dd></div>
        </dl>
      )}
      <Versions campaignId={c.id} step="alignment" canRestore={plan.state === "awaiting_alignment"} />
      <Regenerate c={c} plan={plan} step="alignment" />
    </Section>
  );
}

function Directions({ c, plan }: { c: CampaignDetail; plan: PlanView }) {
  const dirs = plan.directions?.directions ?? [];
  if (!dirs.length || !plan.pick) return null;
  const chosen = plan.pick.direction_index;
  const blend = plan.pick.blend_with;
  return (
    <Section id="step-directions" icon={Compass} title="Creative directions" description={plan.directions?.note || "The directions Athena offered, and the one the team picked."}>
      <ul className="grid gap-3 lg:grid-cols-3" aria-label="Creative directions">
        {dirs.map((d, i) => (
          <li key={i} className={`flex flex-col gap-1 rounded-card border p-4 ${i === chosen ? "border-accent-line bg-accent-soft" : "border-line"}`}>
            <span className="flex flex-wrap items-center gap-2">
              <b className="display text-lg text-accent">{d.name}</b>
              {i === chosen ? <Pill tone="answered">Picked</Pill> : i === blend ? <Pill tone="suggested">Blended in</Pill> : null}
            </span>
            <span className="text-sm text-fg">{d.big_idea}</span>
            <span className="text-xs text-muted">Tone: {d.tone}</span>
          </li>
        ))}
      </ul>
      {plan.pick.edits || plan.pick.own_ideas ? (
        <p className="text-sm text-muted">
          {plan.pick.edits ? <>The team&apos;s changes: <span className="text-fg">{plan.pick.edits}</span>. </> : null}
          {plan.pick.own_ideas ? <>Their own ideas: <span className="text-fg">{plan.pick.own_ideas}</span>.</> : null}
        </p>
      ) : null}
      <Regenerate c={c} plan={plan} step="directions" />
    </Section>
  );
}

/** The campaign strategy (ADR-0029), written from the picked direction. */
const EDITABLE_STATES = new Set(["awaiting_strategy_pick", "awaiting_gate_1"]);
const STEP_NAME: Record<string, string> = { alignment: "alignment", directions: "directions", strategy: "strategy", calendar: "calendar", posts: "posts", captions: "captions" };

/** ADR-0063/0031: after a hand edit, later steps keep their output until someone regenerates them. */
function OutOfDate({ c, plan, after }: { c: CampaignDetail; plan: PlanView; after: string }) {
  const stale = plan.out_of_date ?? [];
  if (!(plan.edited ?? []).includes(after) || !stale.length) return null;
  const first = stale[0] ?? "calendar";
  return (
    <div className="flex flex-col gap-2">
      <ResultBox info="Edited by hand" note={`The ${stale.map((s) => STEP_NAME[s] ?? s).join(", ")} were made before this edit and still follow the earlier version. Regenerate the ${STEP_NAME[first] ?? first} to carry the change through; nothing reruns on its own.`} />
      <Regenerate c={c} plan={plan} step={first} />
    </div>
  );
}

function StrategyEditor({ c, plan, done }: { c: CampaignDetail; plan: PlanView; done: () => void }) {
  const s = plan.strategy!;
  const save = useEditPlanStep(c.id);
  const [f, setF] = useState({ proposition: s.proposition, big_idea: s.big_idea, audience: s.audience, tone: s.tone, visual_direction: s.visual_direction, pillars: (s.pillars ?? []).join(", ") });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const fields: [keyof typeof f, string][] = [["proposition", "Proposition"], ["big_idea", "Big idea"], ["audience", "Audience"], ["tone", "Tone"], ["visual_direction", "Look"], ["pillars", "Content pillars (separated by commas)"]];
  return (
    <div className="flex flex-col gap-3">
      {fields.map(([k, label]) => (
        <Field key={k} id={`st-${k}`} label={label}>
          <textarea id={`st-${k}`} rows={k === "proposition" || k === "pillars" ? 1 : 2} className={AREA} value={f[k]} onChange={set(k)} />
        </Field>
      ))}
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" disabled={save.isPending || !f.proposition.trim()} onClick={() => save.mutate({ step: "strategy", body: { ...s, ...f, pillars: list(f.pillars).slice(0, 5) } }, { onSuccess: done })}>
          Save the strategy
        </Button>
        <Button variant="ghost" onClick={done}>
          Cancel
        </Button>
      </div>
      {save.error ? <ResultBox ok={false} title="Could not do that" note={save.error.message} /> : null}
    </div>
  );
}

function Strategy({ c, plan }: { c: CampaignDetail; plan: PlanView }) {
  const s = plan.strategy;
  const [editing, setEditing] = useState(false);
  if (!s) return null;
  if (editing) return (
    <Section icon={Target} title="Strategy" description="Your changes make a new version; the calendar and posts keep theirs until you regenerate them.">
      <StrategyEditor c={c} plan={plan} done={() => setEditing(false)} />
    </Section>
  );
  const rows: [string, string][] = [
    ["Proposition", s.proposition],
    ["Big idea", s.big_idea],
    ["Audience", s.audience],
    ...(s.emotion ? ([["Feeling", s.emotion]] as [string, string][]) : []),
    ...(s.message ? ([["Takeaway", s.message]] as [string, string][]) : []),
    ["Tone", s.tone],
    ["Look", s.visual_direction],
    ...(s.funnel ? ([["Funnel", s.funnel]] as [string, string][]) : []),
    ...(s.offer ? ([["Offer", s.offer]] as [string, string][]) : []),
    ...(s.mandatory?.length ? ([["Must include", s.mandatory.join("; ")]] as [string, string][]) : []),
    ...(s.avoid?.length ? ([["Avoid", s.avoid.join("; ")]] as [string, string][]) : []),
  ];
  return (
    <Section id="step-strategy" icon={Target} title="Strategy" description={s.direction_name ? `From the direction “${s.direction_name}”.` : undefined}>
      <dl className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-[9rem_1fr]">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="font-semibold text-fg">{k}</dt>
            <dd className="text-muted">{v}</dd>
          </div>
        ))}
      </dl>
      {s.channels?.length ? (
        <ul className="flex flex-col gap-1 text-sm" aria-label="Channels">
          {s.channels.map((ch) => (
            <li key={ch.channel}>
              <b className="text-fg">{CHANNEL[ch.channel] ?? ch.channel}:</b> <span className="text-muted">{ch.role}</span>
            </li>
          ))}
        </ul>
      ) : null}
      {s.pillars?.length || s.kpis?.length ? (
        <p className="flex flex-wrap gap-1">
          {(s.pillars ?? []).map((p) => (
            <Pill key={`p-${p}`} tone="neutral">
              {p}
            </Pill>
          ))}
          {(s.kpis ?? []).map((k) => (
            <Pill key={`k-${k}`} tone="suggested">
              {k}
            </Pill>
          ))}
        </p>
      ) : null}
      {EDITABLE_STATES.has(plan.state) ? (
        <div>
          <Button variant="secondary" size="sm" onClick={() => setEditing(true)}>
            Edit the strategy
          </Button>
        </div>
      ) : null}
      <OutOfDate c={c} plan={plan} after="strategy" />
      <Versions campaignId={c.id} step="strategy" canRestore={EDITABLE_STATES.has(plan.state)} />
      <Regenerate c={c} plan={plan} step="strategy" />
    </Section>
  );
}

function Decision({ v }: { v: Concept }) {
  const d = v.gate2 ?? v.gate1;
  if (!d) return null;
  return d === "approve" ? (
    <Pill tone="answered">
      <Check aria-hidden className="size-3" /> {v.gate2 ? "Approved at Gate 2" : "Approved"}
    </Pill>
  ) : (
    <Pill tone="open">
      <X aria-hidden className="size-3" /> Rejected{v.reasons?.length ? `: ${v.reasons.map((r) => REASON[r] ?? r).join(", ")}` : ""}
    </Pill>
  );
}

// ADR-0016: optional reasons for a rejection, kept for the feedback store (ADR-0026).
const REASON: Record<string, string> = {
  off_brand: "off-brand",
  wrong_message: "wrong message",
  quality: "quality",
  not_relevant: "not relevant",
};

function Actions({ campaignId, v, state, placement }: { campaignId: string; v: Concept; state: string; placement?: string }) {
  const decide = useDecideConcept(campaignId);
  const [mode, setMode] = useState<"none" | "edit" | "change" | "reject">("none");
  const [reasons, setReasons] = useState<string[]>([]);
  const [hook, setHook] = useState(v.concept.hook);
  const [heads, setHeads] = useState(v.concept.frames.map((f) => f.headline));
  const current = v.copy?.placements.find((p) => p.placement === placement);
  const [caption, setCaption] = useState(current?.caption ?? "");
  const [comment, setComment] = useState("");
  const gate1 = state === "awaiting_gate_1";
  const id = v.concept.id;
  const send = (action: "approve" | "reject" | "edit" | "request_changes", extra: Record<string, unknown> = {}) =>
    decide.mutate({ conceptId: id, body: { action, comment, stage: "internal", channel: "app", quote: "", ...extra } }, { onSuccess: () => setMode("none") });
  return (
    <div className="flex flex-col gap-2 border-t border-line pt-3">
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="primary" data-key="a" aria-keyshortcuts="A" disabled={decide.isPending} onClick={() => send("approve")}>
          Approve
        </Button>
        <Button size="sm" variant="secondary" data-key="x" aria-keyshortcuts="X" aria-expanded={mode === "reject"} disabled={decide.isPending} onClick={() => setMode(mode === "reject" ? "none" : "reject")}>
          Reject
        </Button>
        {gate1 ? (
          <>
            <Button size="sm" variant="ghost" data-key="e" aria-keyshortcuts="E" aria-expanded={mode === "edit"} onClick={() => setMode(mode === "edit" ? "none" : "edit")}>
              Edit
            </Button>
            <Button size="sm" variant="ghost" data-key="c" aria-keyshortcuts="C" aria-expanded={mode === "change"} disabled={v.changes_requested >= 3} onClick={() => setMode(mode === "change" ? "none" : "change")}>
              Ask for changes{v.changes_requested ? ` (${v.changes_requested}/3)` : ""}
            </Button>
          </>
        ) : null}
      </div>
      {mode === "edit" ? (
        <div className="flex flex-col gap-2">
          <Field id={`hook-${id}`} label="Hook">
            <Input id={`hook-${id}`} className={FIELD} maxLength={120} value={hook} onChange={(e) => setHook(e.target.value)} />
          </Field>
          {heads.map((h, i) => (
            <Field key={i} id={`head-${id}-${i}`} label={`Frame ${i + 1} headline`}>
              <Input id={`head-${id}-${i}`} className={FIELD} maxLength={90} value={h} onChange={(e) => setHeads(heads.map((x, j) => (j === i ? e.target.value : x)))} />
            </Field>
          ))}
          {current ? (
            <Field id={`cap-${id}`} label={`Caption, ${CHANNEL[current.placement] ?? current.placement}`}>
              <textarea id={`cap-${id}`} rows={5} className={AREA} value={caption} onChange={(e) => setCaption(e.target.value)} />
            </Field>
          ) : null}
          <div>
            <Button
              size="sm"
              variant="ai"
              disabled={decide.isPending}
              onClick={() =>
                send("edit", {
                  hook,
                  frames: heads.map((h, i) => ({ headline: h, subline: v.concept.frames[i]?.subline ?? "" })),
                  captions: current ? { [current.placement]: caption } : null,
                })
              }
            >
              <Sparkles aria-hidden />
              Save the edit
            </Button>
          </div>
        </div>
      ) : null}
      {mode === "reject" ? (
        <fieldset className="flex flex-col gap-2">
          <legend className="text-sm">Why? (optional)</legend>
          <div className="flex flex-wrap gap-2">
            {Object.entries(REASON).map(([key, label]) => (
              <label key={key} className="flex min-h-11 items-center gap-2 rounded-control border border-line px-3 text-sm">
                <input type="checkbox" checked={reasons.includes(key)} onChange={(e) => setReasons(e.target.checked ? [...reasons, key] : reasons.filter((r) => r !== key))} />
                {label}
              </label>
            ))}
          </div>
          <div>
            <Button size="sm" variant="primary" disabled={decide.isPending} onClick={() => send("reject", { reasons })}>
              Reject this post
            </Button>
          </div>
        </fieldset>
      ) : null}
      {mode === "change" ? (
        <div className="flex flex-col gap-2">
          <Field id={`ask-${id}`} label="What should change?">
            <textarea id={`ask-${id}`} rows={3} className={AREA} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="e.g. show the morning queue instead" />
          </Field>
          <div>
            <Button size="sm" variant="ai" disabled={decide.isPending || !comment.trim()} onClick={() => send("request_changes")}>
              <Sparkles aria-hidden />
              {decide.isPending ? "Rewriting…" : "Rewrite this post"}
            </Button>
            {decide.variables?.body.action === "edit" ? <AiProgress action={decide} what="Rewriting the post" /> : null}
          </div>
        </div>
      ) : null}
      {decide.error ? <ResultBox ok={false} title="Could not do that" note={decide.error.message} /> : null}
    </div>
  );
}

function Made({ v, editable = false, clientId }: { v: Concept; editable?: boolean; clientId?: string }) {
  if (!v.items?.length) return null;
  return (
    <ol tabIndex={0} className="flex snap-x gap-2 overflow-x-auto pb-1 focus-visible:outline-2 focus-visible:outline-accent" aria-label={`Made pictures of ${v.concept.hook}`}>
      {v.items.map((i) => (
        <li key={i.id} className={`flex shrink-0 snap-start flex-col gap-1 text-xs ${editable ? "w-56" : "w-40"}`}>
          {i.url ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={i.url} alt={`${i.ratio}, frame ${i.frame_index + 1}`} className="w-full rounded-control border border-line" />
          ) : FAILED.has(i.state) ? (
            <FailedFrame itemId={i.id} clientId={clientId} canRetry={editable} onPlan={i.funding_source === "person_higgsfield"} agencyUsd={i.regenerate_usd ?? null} />
          ) : (
            <span className="grid aspect-[4/5] place-items-center rounded-control bg-sunken text-muted">
              <LoaderCircle aria-hidden className="size-4 animate-spin text-accent" />
            </span>
          )}
          <span className={i.state === "ready" ? "text-ok" : i.state === "needs_attention" || i.state === "blocked" ? "text-warn" : "text-muted"}>
            {i.ratio} · frame {i.frame_index + 1}
            {i.language && i.language !== "en" ? ` · ${LANGS[i.language as Lang] ?? i.language}` : ""} · {i.state === "ready" ? "ready" : i.state.replace("_", " ")}
          </span>
          {i.error ? <ErrorHelp tone="warn" title="Not made" message={i.error} where={`picture ${i.ratio}, frame ${i.frame_index + 1}`} /> : null}
          <OutOfDateBadge reasons={i.out_of_date} />
          {i.url && i.state === "ready" && editable ? <VideoMaker itemId={i.id} clips={i.videos ?? []} /> : null}
          {i.url && (i.state === "ready" || i.state === "needs_attention") && editable ? (
            <EditWithAI itemId={i.id} version={i.version ?? 1} canRestore={Boolean(i.previous_id)} regenerateUsd={i.can_regenerate ? (i.regenerate_usd ?? null) : null} currentUrl={i.url ?? null} previousUrl={i.previous_url ?? null} change={i.change ?? null} />
          ) : null}
        </li>
      ))}
    </ol>
  );
}

/**
 * Change a post after it was approved (ADR-0054): its hook, on-picture text or caption. The pictures
 * are re-laid out for free and the post comes back for approval; nothing paid starts.
 */
function Reopen({ campaignId, v, placement }: { campaignId: string; v: Concept; placement?: string }) {
  const reopen = useReopenConcept(campaignId);
  const [open, setOpen] = useState(false);
  const [heads, setHeads] = useState(v.concept.frames.map((f) => f.headline));
  const current = v.copy?.placements.find((p) => p.placement === placement);
  const [caption, setCaption] = useState(current?.caption ?? "");
  const [reason, setReason] = useState("");
  const id = v.concept.id;
  if (!open)
    return (
      <div className="border-t border-line pt-3">
        <Button size="sm" variant="ghost" aria-expanded={false} onClick={() => setOpen(true)}>
          Change this post
        </Button>
      </div>
    );
  return (
    <div className="flex flex-col gap-2 border-t border-line pt-3">
      <p className="text-xs text-muted">Changing text re-lays out the pictures for free. The post comes back for approval; other posts keep theirs.</p>
      {heads.map((h, i) => (
        <Field key={i} id={`rhead-${id}-${i}`} label={`Frame ${i + 1} headline`}>
          <Input id={`rhead-${id}-${i}`} className={FIELD} maxLength={90} value={h} onChange={(e) => setHeads(heads.map((x, j) => (j === i ? e.target.value : x)))} />
        </Field>
      ))}
      {current ? (
        <Field id={`rcap-${id}`} label={`Caption, ${CHANNEL[current.placement] ?? current.placement}`}>
          <textarea id={`rcap-${id}`} rows={4} className={AREA} value={caption} onChange={(e) => setCaption(e.target.value)} />
        </Field>
      ) : null}
      <Field id={`rwhy-${id}`} label="Why it changes">
        <Input id={`rwhy-${id}`} className={FIELD} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="The client wants the price on the cover" />
      </Field>
      <div className="flex flex-wrap gap-2">
        <Button
          size="sm"
          variant="primary"
          disabled={reopen.isPending || reason.trim().length < 3}
          onClick={() =>
            reopen.mutate(
              {
                conceptId: id,
                body: {
                  reason,
                  frames: heads.map((h, i) => ({ headline: h, subline: v.concept.frames[i]?.subline ?? "" })),
                  captions: current ? { [current.placement]: caption } : null,
                },
              },
              { onSuccess: () => setOpen(false) },
            )
          }
        >
          {reopen.isPending ? "Saving…" : "Save the change"}
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
      {reopen.error ? <ResultBox ok={false} title="Could not do that" note={reopen.error.message} /> : null}
    </div>
  );
}

const LANGS = { zh: "Chinese", ms: "Malay", ta: "Tamil" } as const;

/** ADR-0041: the brief's or the client's other languages, adapted for every post in one go. */
function CampaignLanguages({ c, plan }: { c: CampaignDetail; plan: PlanView }) {
  const { all } = useLocalise(c.id);
  const wanted = (plan.languages_wanted ?? []).filter((l): l is Lang => l in LANGS);
  if (!wanted.length || !["awaiting_gate_1", "awaiting_gate_2", "completed"].includes(plan.state)) return null;
  const withCopy = (plan.concepts ?? []).filter((v) => v.copy);
  const missing = (l: Lang) => withCopy.filter((v) => !(v.translations ?? []).some((t) => t.language === l)).length;
  return (
    <div role="group" className={`flex flex-col gap-2 rounded-control border border-line p-3 text-sm ${THUMB}`} aria-label="Other languages">
      <p>
        This campaign also goes out in {wanted.map((l) => LANGS[l]).join(" and ")}. Each post is adapted from the English, not translated word for word, and read back to check nothing was added or lost.
      </p>
      <div className="flex flex-wrap gap-2">
        {wanted.map((l) =>
          missing(l) ? (
            <Button key={l} size="sm" variant="ai" className={WRAP} disabled={all.isPending} onClick={() => all.mutate(l)}>
              <Sparkles aria-hidden />
              {all.isPending && all.variables === l ? <LoaderCircle aria-hidden className="size-4 animate-spin" /> : null}
              Adapt {missing(l)} post{missing(l) === 1 ? "" : "s"} into {LANGS[l]} (up to {usd(missing(l) * (plan.localise_usd ?? 0))})
            </Button>
          ) : (
            <span key={l} className="text-ok">
              Every post is in {LANGS[l]}.
            </span>
          ),
        )}
        <AiProgress action={all} what="Adapting every post" />
      </div>
      {all.error ? <ResultBox ok={false} title="Could not do that" note={all.error.message} /> : null}
    </div>
  );
}
const problems = (t: { back_check: { added?: string[]; missing?: string[] } }) => [
  ...(t.back_check.added ?? []).map((a) => `added ${a}`),
  ...(t.back_check.missing ?? []).map((m) => `missing ${m}`),
];
type Lang = keyof typeof LANGS;

/**
 * Other languages for one post (ADR-0041): adapt the copy (back-checked against the English), then
 * make its pictures with the adapted text, free. Locales a native speaker has not reviewed say so.
 */
function Languages({ campaignId, v, state }: { campaignId: string; v: Concept; state: string }) {
  const { copy, pictures } = useLocalise(campaignId);
  const [lang, setLang] = useState<Lang>("zh");
  const id = v.concept.id;
  const made = state !== "awaiting_gate_1" && (v.items ?? []).some((i) => i.language === "en" && i.url);
  const busy = copy.isPending || pictures.isPending;
  return (
    <details className="flex flex-col gap-2 border-t border-line pt-3">
      <summary className="cursor-pointer text-sm text-muted">
        Other languages{v.translations?.length ? ` (${v.translations.map((t) => LANGS[t.language]).join(", ")})` : ""}
      </summary>
      <div className="mt-2 flex flex-col gap-3">
        {(v.translations ?? []).map((t) => (
          <div key={t.language} lang={t.language} className="flex flex-col gap-1 rounded-control border border-line p-2 text-sm">
            <span className="font-semibold text-accent">{LANGS[t.language]}</span>
            <span>{t.frames.map((f) => f.headline).join(" · ")}</span>
            {t.placements.map((p) => (
              <p key={p.placement} className="whitespace-pre-wrap text-muted">
                {p.caption}
              </p>
            ))}
            <span lang="en" className={`text-xs ${problems(t).length ? "text-warn" : "text-ok"}`}>
              {problems(t).length
                ? `Check: ${problems(t).join("; ")}`
                : `Back-checked against the English${t.repaired ? " after one fix" : ""}: nothing added or missing.`}
            </span>
            {!t.reviewed_locale ? (
              <span lang="en" className="text-xs text-warn">
                Not yet reviewed by a native speaker: have one read it before it goes out.
              </span>
            ) : null}
            {made ? (
              <div lang="en">
                <Button size="sm" variant="ai" disabled={busy} onClick={() => pictures.mutate({ conceptId: id, language: t.language })}>
                  <Sparkles aria-hidden />
                  Make the pictures in {LANGS[t.language]} (free)
                </Button>
              </div>
            ) : null}
          </div>
        ))}
        <div className="flex flex-wrap items-end gap-2">
          <Field id={`lang-${id}`} label="Adapt into">
            <select id={`lang-${id}`} className={`${FIELD} h-9`} value={lang} onChange={(e) => setLang(e.target.value as Lang)}>
              {(Object.keys(LANGS) as Lang[]).map((l) => (
                <option key={l} value={l}>
                  {LANGS[l]}
                </option>
              ))}
            </select>
          </Field>
          <Button size="sm" variant="ai" disabled={busy} onClick={() => copy.mutate({ conceptId: id, language: lang })}>
            <Sparkles aria-hidden />
            {copy.isPending ? "Adapting…" : "Adapt the post"}
          </Button>
          <AiProgress action={copy} what="Adapting the post" />
        </div>
        {copy.error ? <ResultBox ok={false} title="Could not do that" note={copy.error.message} /> : null}
        {pictures.error ? <ResultBox ok={false} title="Could not do that" note={pictures.error.message} /> : null}
      </div>
    </details>
  );
}

/** ADR-0063: redo one post's captions with instructions; the post's frames stay as they are. */
function RewriteCaptions({ campaignId, conceptId }: { campaignId: string; conceptId: string }) {
  const rewrite = useRewriteCaptions(campaignId);
  const [open, setOpen] = useState(false);
  const [notes, setNotes] = useState("");
  const id = `rewrite-${conceptId}`;
  if (!open)
    return (
      <div>
        <Button variant="ghost" size="sm" onClick={() => setOpen(true)}>
          <RefreshCw aria-hidden className="size-4" />
          Rewrite the captions
        </Button>
      </div>
    );
  return (
    <div className="flex flex-col gap-2 rounded-control border border-line p-2">
      <Field id={id} label="What should change? (optional)" help="For example: shorter, mention the 8am opening, fewer hashtags.">
        <Input id={id} value={notes} onChange={(e) => setNotes(e.target.value)} />
      </Field>
      <div className="flex flex-wrap gap-2">
        <Button variant="ai" size="sm" disabled={rewrite.isPending} onClick={() => rewrite.mutate({ conceptId, instructions: notes }, { onSuccess: () => setOpen(false) })}>
          <Sparkles aria-hidden />
          {rewrite.isPending ? <LoaderCircle aria-hidden className="size-4 animate-spin" /> : null}
          {rewrite.isPending ? "Rewriting…" : "Rewrite (a few cents)"}
        </Button>
        <AiProgress action={rewrite} what="Rewriting the captions" />
        <Button variant="ghost" size="sm" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
      {rewrite.error ? <ResultBox ok={false} title="Could not do that" note={rewrite.error.message} /> : null}
    </div>
  );
}

/** ADR-0016 keyboard triage on a focused post card; keys typed in a field never trigger it. */
function triage(e: KeyboardEvent<HTMLLIElement>) {
  if (e.target !== e.currentTarget || e.metaKey || e.ctrlKey || e.altKey) return;
  const key = e.key.toLowerCase();
  if (key === "j" || key === "k") {
    const cards = Array.from(document.querySelectorAll<HTMLElement>("[data-card][tabindex]"));
    const next = cards[cards.indexOf(e.currentTarget) + (key === "j" ? 1 : -1)];
    if (next) {
      e.preventDefault();
      next.focus();
    }
    return;
  }
  const button = e.currentTarget.querySelector<HTMLButtonElement>(`[data-key="${key}"]:not(:disabled)`);
  if (button) {
    e.preventDefault();
    button.click();
  }
}

function ConceptCard({ v, campaignId, clientId, state, clientReview }: { v: Concept; campaignId: string; clientId?: string; state: string; clientReview?: string }) {
  const c = v.concept;
  const copy = v.copy;
  const [tab, setTab] = useState(0);
  const placement = copy?.placements[tab];
  const deciding = state === "awaiting_gate_1" || (state === "awaiting_gate_2" && v.gate1 !== "reject");
  return (
    <li
      className="flex min-w-0 flex-col gap-3 break-words rounded-card border border-line bg-surface p-4 focus-visible:outline-2 focus-visible:outline-accent"
      data-card
      tabIndex={deciding ? 0 : undefined}
      aria-label={deciding ? `${c.hook}. Keys: A approve, X reject, E edit, C ask for changes, J or K next or previous post` : undefined}
      onKeyDown={deciding ? triage : undefined}
    >
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
        <span>{day(c.date)}</span>·<span>{CHANNEL[c.channel] ?? c.channel}</span>·<span>{c.format === "carousel" ? `Carousel, ${c.frames.length} frames` : c.format === "story_sequence" ? `Story sequence, ${c.frames.length} frames` : "Single image"}</span>·
        <span>{c.ratios.join(", ")}</span>
        <span className="flex-1" />
        <span className="font-mono">{v.estimate_usd ? `up to ${usd(v.estimate_usd)}` : "no generation cost"}</span>
      </div>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="display min-w-0 text-lg leading-tight text-accent">{c.hook}</h3>
        <Decision v={v} />
      </div>
      <p className="text-sm text-muted">{c.angle}</p>
      {v.picture_matches?.length ? (
        <ul className="flex flex-col gap-1 rounded-control border border-line bg-sunken p-2 text-xs" aria-label={`Competitor pictures close to ${c.hook}`}>
          {v.picture_matches.map((m, i) => (
            <li key={i}>
              The picture looks close to a {m.name} post ({Math.round(m.score * 100)} % alike)
              {m.url ? (
                <>
                  {" "}
                  (
                  <a className="underline" href={m.url} target="_blank" rel="noreferrer">
                    see it
                  </a>
                  )
                </>
              ) : null}
              . Allowed; decide whether it stands apart enough.
            </li>
          ))}
        </ul>
      ) : null}
      {v.competitor_matches?.length ? (
        <ul className="flex flex-col gap-1 rounded-control border border-line bg-sunken p-2 text-xs" aria-label={`Competitor posts close to ${c.hook}`}>
          {v.competitor_matches.map((m, i) => (
            <li key={i}>
              Close to a {m.name} post
              {m.url ? (
                <>
                  {" "}
                  (
                  <a className="underline" href={m.url} target="_blank" rel="noreferrer">
                    see it
                  </a>
                  )
                </>
              ) : null}
              : <span className="text-muted">“{m.excerpt}”</span>. Allowed; decide whether it stands apart enough.
            </li>
          ))}
        </ul>
      ) : null}
      <ol tabIndex={0} className="flex snap-x gap-2 overflow-x-auto pb-1 focus-visible:outline-2 focus-visible:outline-accent" aria-label={`Frames of ${c.hook}`}>
        {c.frames.map((f, i) => (
          <li key={i} className="flex w-44 shrink-0 snap-start flex-col gap-1 rounded-control border border-line p-2 text-xs">
            {f.photo_id && v.photo_urls?.[f.photo_id] ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={v.photo_urls[f.photo_id]} alt="" className="aspect-[4/5] w-full rounded-control object-cover" />
            ) : (
              <span className="grid aspect-[4/5] place-items-center rounded-control bg-sunken p-2 text-center text-muted">
                {f.media === "film" ? <Film aria-hidden className="mb-1 size-4 text-accent" /> : <Sparkles aria-hidden className="mb-1 size-4 text-accent" />}
                <span className="sr-only">{f.media === "film" ? "Shot for the client to film: " : "Picture still to be made: "}</span>
                {f.visual_note}
              </span>
            )}
            <b className="text-fg">{f.headline}</b>
            <span className="text-muted">{f.media === "film" ? <span className="inline-flex items-center gap-1 rounded-control bg-raised px-1.5 py-0.5 text-fg"><Film aria-hidden className="size-3" />To film: in the shot list</span> : f.media === "photo" ? "Client's photo" : (v.items ?? []).some((it) => it.frame_index === i && it.url) ? "Generated" : "To be generated after Gate 1"}</span>
          </li>
        ))}
      </ol>
      {copy ? (
        <div className="flex flex-col gap-2">
          <div role="tablist" aria-label={`Captions for ${c.hook}`} className="flex flex-wrap gap-1">
            {copy.placements.map((p, i) => (
              <button key={p.placement} role="tab" type="button" aria-selected={tab === i} onClick={() => setTab(i)} className={`rounded-control px-2 py-1 text-xs ${tab === i ? "bg-accent text-black" : "bg-raised text-muted"}`}>
                {CHANNEL[p.placement] ?? p.placement}
              </button>
            ))}
          </div>
          {placement ? (
            <div role="tabpanel" className="flex flex-col gap-1 text-sm">
              <p className="whitespace-pre-wrap text-fg">{placement.caption}</p>
              {placement.hashtags?.length ? <p className="text-accent">{placement.hashtags.join(" ")}</p> : null}
              <p className="text-xs text-muted">
                {placement.caption.length} characters · Alt text: {placement.alt_text || "none"}
              </p>
            </div>
          ) : null}
          {state === "awaiting_gate_1" ? <RewriteCaptions campaignId={campaignId} conceptId={c.id} /> : null}
          {copy.lint?.length ? (
            <ul className="text-xs text-warn" aria-label="Copy checks">
              {copy.lint.map((f, i) => (
                <li key={i}>{f.detail}</li>
              ))}
            </ul>
          ) : (
            <span className="text-xs text-ok">Copy checks passed{copy.rewritten ? " after one rewrite" : ""}.</span>
          )}
        </div>
      ) : (
        <span className="text-xs text-warn">No captions yet.</span>
      )}
      {c.notes?.length ? <p className="text-xs text-muted">{c.notes.join(" ")}</p> : null}
      {state === "awaiting_gate_1" && v.reel_suggested ? (
        <p className="flex items-start gap-2 text-xs text-muted" data-testid="reel-note">
          <Film aria-hidden className="mt-0.5 size-3.5 shrink-0" />
          {v.reel_source === "planner" && c.reel_why ? `The plan suggests a reel: ${c.reel_why}. ` : "Could be cut into a reel. "}
          Make a reel appears at Gate 2, when the pictures are done.
        </p>
      ) : null}
      <Made v={v} clientId={clientId} editable={state === "awaiting_gate_2" && v.gate1 !== "reject"} />
      {/* ADR-0038: a reel is cut from the finished frames of a post Gate 1 approved; a person starts it */}
      <ReelMaker
        scope={{ campaign: campaignId, concept: c.id }}
        items={v.items ?? []}
        reels={v.reels ?? []}
        canMake={(state === "awaiting_gate_2" || state === "completed") && v.gate1 === "approve"}
        level={3}
        suggested={Boolean(v.reel_suggested)}
        suggestedWhy={v.reel_source === "planner" ? (c.reel_why ?? "") : ""}
      />
      {(v.continuity ?? []).some((x) => !x.passed) ? (
        <ResultBox
          info="The frames together"
          note={(v.continuity ?? [])
            .filter((x) => !x.passed)
            .map((x) => x.detail)
            .join(" ")}
        />
      ) : null}
      {deciding && needsClient(clientReview, state) ? <ClientDecision campaignId={campaignId} v={v} state={state} /> : null}
      {deciding ? <Actions key={`${c.hook}-${copy?.placements.map((p) => p.caption.length).join()}`} campaignId={campaignId} v={v} state={state} placement={placement?.placement} /> : null}
      {state === "awaiting_gate_1" || state === "awaiting_gate_2" || state === "completed" ? (
        <Languages campaignId={campaignId} v={v} state={state} />
      ) : null}
      {(state === "awaiting_gate_2" || state === "completed") && v.gate2 === "approve" ? (
        <Reopen key={`reopen-${c.hook}-${c.frames.map((f) => f.headline).join()}`} campaignId={campaignId} v={v} placement={placement?.placement} />
      ) : null}
    </li>
  );
}

function CalendarEditor({ c, plan, done }: { c: CampaignDetail; plan: PlanView; done: () => void }) {
  const cal = plan.calendar!;
  const save = useEditPlanStep(c.id);
  const [slots, setSlots] = useState(cal.slots);
  const channels = [...new Set(cal.slots.map((s) => s.channel))];
  const [channel, setChannel] = useState(channels[0] ?? "instagram_feed");
  const update = (i: number, k: "theme" | "date", v: string) => setSlots(slots.map((s, j) => (j === i ? { ...s, [k]: v } : s)));
  const add = () => {
    const like = cal.slots.find((s) => s.channel === channel);
    let n = slots.length + 1;
    while (slots.some((s) => s.id === `added-${n}`)) n += 1;
    setSlots([...slots, { id: `added-${n}`, date: cal.start, channel, ratios: like?.ratios ?? ["4:5"], theme: "", pillar: like?.pillar ?? "", moment: null }]);
  };
  return (
    <div className="flex flex-col gap-3">
      <ul className="flex flex-col gap-2" aria-label="Edit the calendar">
        {slots.map((s, i) => (
          <li key={s.id} className="grid gap-2 rounded-control border border-line p-2 sm:grid-cols-[9rem_1fr_auto] sm:items-end">
            <Field id={`cal-d-${s.id}`} label={`Date (${CHANNEL[s.channel] ?? s.channel})`}>
              <Input id={`cal-d-${s.id}`} type="date" min={cal.start} max={cal.end} value={s.date} onChange={(e) => update(i, "date", e.target.value)} />
            </Field>
            <Field id={`cal-t-${s.id}`} label="Theme">
              <Input id={`cal-t-${s.id}`} value={s.theme ?? ""} onChange={(e) => update(i, "theme", e.target.value)} />
            </Field>
            <Button variant="ghost" size="sm" aria-label={`Remove the ${day(s.date)} post`} onClick={() => setSlots(slots.filter((_, j) => j !== i))}>
              <X aria-hidden className="size-4" />
            </Button>
          </li>
        ))}
      </ul>
      {channels.length ? (
        <div className="flex flex-wrap items-end gap-2">
          <Field id="cal-add-channel" label="Add a post on">
            <select id="cal-add-channel" className={`h-10 rounded-control border px-3 text-sm text-fg ${FIELD}`} value={channel} onChange={(e) => setChannel(e.target.value as typeof channel)}>
              {channels.map((ch) => (
                <option key={ch} value={ch}>
                  {CHANNEL[ch] ?? ch}
                </option>
              ))}
            </select>
          </Field>
          <Button variant="ghost" size="sm" onClick={add}>
            <Plus aria-hidden className="size-4" />
            Add a post
          </Button>
        </div>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" disabled={save.isPending || !slots.length} onClick={() => save.mutate({ step: "calendar", body: { ...cal, slots } }, { onSuccess: done })}>
          Save the calendar
        </Button>
        <Button variant="ghost" onClick={done}>
          Cancel
        </Button>
      </div>
      {save.error ? <ResultBox ok={false} title="Could not do that" note={save.error.message} /> : null}
    </div>
  );
}

function Calendar({ c, plan }: { c: CampaignDetail; plan: PlanView }) {
  const cal = plan.calendar;
  const [editing, setEditing] = useState(false);
  if (!cal) return null;
  if (editing) return (
    <Section icon={CalendarRange} title="Calendar" description="Move, retheme, add or remove posts. Your version is kept; the posts follow it once you regenerate them.">
      <CalendarEditor c={c} plan={plan} done={() => setEditing(false)} />
    </Section>
  );
  return (
    <Section id="step-calendar" icon={CalendarRange} title="Calendar" description={`${day(cal.start)} to ${day(cal.end)} · ${cal.slots.length} posts`}>
      {cal.moments?.length ? <p className="text-sm text-muted">Dates in Singapore: {cal.moments.join(" · ")}</p> : null}
      {cal.notes?.length ? (
        <ul className="list-disc pl-4 text-sm text-warn">
          {cal.notes.map((n, i) => (
            <li key={i}>{n}</li>
          ))}
        </ul>
      ) : null}
      <ul className="grid gap-1 text-sm sm:grid-cols-2" aria-label="Slots">
        {cal.slots.map((s) => (
          <li key={s.id} className="flex gap-2 rounded-control bg-sunken px-3 py-2">
            <span className="w-24 shrink-0 font-mono text-xs text-muted">{day(s.date)}</span>
            <span className="min-w-0 flex-1">
              <span className="block text-fg">{s.theme || "—"}</span>
              <span className="text-xs text-muted">
                {CHANNEL[s.channel] ?? s.channel}
                {s.moment ? ` · ${s.moment}` : ""}
              </span>
            </span>
          </li>
        ))}
      </ul>
      {EDITABLE_STATES.has(plan.state) ? (
        <div>
          <Button variant="secondary" size="sm" onClick={() => setEditing(true)}>
            Edit the calendar
          </Button>
        </div>
      ) : null}
      <OutOfDate c={c} plan={plan} after="calendar" />
      <Versions campaignId={c.id} step="calendar" canRestore={EDITABLE_STATES.has(plan.state)} />
      <Regenerate c={c} plan={plan} step="calendar" />
    </Section>
  );
}

function GateBar({ c, plan }: { c: CampaignDetail; plan: PlanView }) {
  const approve = useApproveGateOne(c.id);
  const exp = useExportCampaign(c.id);
  const funding = useFundingOptions(c.id, plan.state === "awaiting_gate_1");
  const [pay, setPay] = useState<"agency" | "person_higgsfield">("agency");
  const [confirmPlan, setConfirmPlan] = useState(false);
  const concepts = plan.concepts ?? [];
  if (plan.state === "awaiting_gate_1") {
    const kept = concepts.filter((v) => v.gate1 !== "reject");
    const cost = kept.reduce((n, v) => n + v.estimate_usd, 0);
    return (
      <div className="flex flex-col gap-2 rounded-card border border-accent-line bg-accent-soft p-4">
        <p className="text-sm text-fg">
          {kept.length} of {concepts.length} posts will be made (every post you have not rejected{needsClient(plan.client_review, plan.state) ? " and the client approved" : ""}). The generated pictures may cost up to <b>{usd(cost)}</b>; the budget is checked first.
        </p>
        {funding.data ? (
          <fieldset className="flex flex-col gap-2">
            <legend className="text-sm font-semibold text-fg">Who pays for the generated pictures</legend>
            {funding.data.options.map((o) => (
              <label key={o.source} className={`flex min-h-11 items-start gap-2 text-sm ${o.available ? "" : "opacity-60"}`}>
                <input type="radio" name="gate1-funding" className="mt-1 accent-[var(--athena-accent)]" disabled={!o.available} checked={pay === o.source} onChange={() => setPay(o.source)} />
                <span>
                  <span className="font-medium">{o.label}</span>
                  <span className="block text-muted">
                    {o.available
                      ? o.source === "agency"
                        ? `${o.note} Up to ${usd(o.estimate_usd ?? 0)} for ${o.calls} picture${o.calls === 1 ? "" : "s"}.`
                        : `${o.calls} picture${o.calls === 1 ? "" : "s"}, plus any retries, in ${o.unit}.`
                      : o.note}
                  </span>
                </span>
              </label>
            ))}
            {pay === "person_higgsfield" ? (
              <label className="flex min-h-11 items-start gap-2 text-sm">
                <input type="checkbox" className="mt-1 accent-[var(--athena-accent)]" checked={confirmPlan} onChange={(e) => setConfirmPlan(e.target.checked)} />
                <span>These pictures spend my own Higgsfield credits. If my plan fails, Athena stops and asks me; it never switches to the agency&apos;s account by itself.</span>
              </label>
            ) : null}
          </fieldset>
        ) : null}
        <div>
          <Button
            variant="ai"
            size="lg"
            className={WRAP}
            disabled={approve.isPending || !kept.length || (pay === "person_higgsfield" && !confirmPlan)}
            onClick={() => approve.mutate({ funding: pay, confirm_plan_spend: pay === "person_higgsfield" && confirmPlan })}
          >
            <Sparkles aria-hidden />
            {approve.isPending ? "Starting…" : "Approve Gate 1 and make the posts"}
          </Button>
        </div>
        {approve.error ? <ResultBox ok={false} title="Could not do that" note={approve.error.message} /> : null}
      </div>
    );
  }
  if (plan.state === "awaiting_gate_2") {
    const client = needsClient(plan.client_review, plan.state);
    const ok = concepts.filter((v) => v.gate2 === "approve" && (!client || v.client2 === "approve")).length;
    return (
      <div className="flex flex-col gap-2 rounded-card border border-accent-line bg-accent-soft p-4">
        <p className="text-sm text-fg">
          Approve the finished posts you want to keep, then export them: a ZIP with the images, captions and the calendar. Nothing is published. {ok} approved{client ? " by the team and the client" : ""} so far.
        </p>
        <div>
          <Button variant="primary" size="lg" disabled={exp.isPending || !ok} onClick={() => exp.mutate()}>
            {exp.isPending ? "Packaging…" : "Export the approved posts"}
          </Button>
        </div>
        {exp.error ? <ResultBox ok={false} title="Could not do that" note={exp.error.message} /> : null}
      </div>
    );
  }
  if (plan.state === "completed" && plan.export_url) {
    return (
      <div className="flex flex-wrap items-center gap-3 rounded-card border border-accent-line bg-accent-soft p-4">
        <Button asChild variant="primary" size="lg">
          <a href={plan.export_url}>
            <Download aria-hidden /> Download the posts
          </a>
        </Button>
        <span className="text-sm text-muted">{plan.export_files} files: images, captions, calendar.csv and calendar.ics. The link lasts 15 minutes; reopen the page for a new one.</span>
        {plan.schedule_channels?.length ? (
          <div className="flex w-full flex-col gap-2 border-t border-accent-line pt-3">
            <p className="text-sm text-fg">
              Import files for a scheduler, with picture links that last 7 days. Then mark each post on the{" "}
              <a href="/schedule/" className="underline">
                Schedule
              </a>{" "}
              page.
            </p>
            <div className="flex flex-wrap gap-2">
              <Button asChild variant="secondary" size="sm">
                <a href={`/api/campaigns/${c.id}/schedule.csv?format=metricool`}>
                  <Download aria-hidden /> Metricool (all networks)
                </a>
              </Button>
              {plan.schedule_channels.map((ch) => (
                <Button key={ch} asChild variant="secondary" size="sm">
                  <a href={`/api/campaigns/${c.id}/schedule.csv?format=buffer&channel=${ch}`}>
                    <Download aria-hidden /> Buffer, {ch}
                  </a>
                </Button>
              ))}
              {plan.hootsuite_channels?.map((ch) => (
                <Button key={ch} asChild variant="secondary" size="sm">
                  <a href={`/api/campaigns/${c.id}/schedule.csv?format=hootsuite&channel=${ch}`}>
                    <Download aria-hidden /> Hootsuite, {ch}
                  </a>
                </Button>
              ))}
            </div>
            {plan.hootsuite_channels?.length ? (
              <p className="text-sm text-muted">
                Hootsuite&apos;s file carries text and times only, and leaves stories out. Add the pictures and videos from the ZIP in Hootsuite before you schedule.
              </p>
            ) : null}
          </div>
        ) : null}
      </div>
    );
  }
  return null;
}

const monthLabel = (m: string) => new Date(`${m}-01T00:00:00Z`).toLocaleDateString("en-SG", { month: "long", year: "numeric", timeZone: "UTC" });
const upcoming = () => {
  const now = new Date();
  return [1, 2, 3].map((i) => {
    const d = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + i, 1));
    return d.toISOString().slice(0, 7);
  });
};

/**
 * Always-on (ADR-0029): plan the campaign month by month with the strategy already picked. Each
 * month is its own plan with its own Gate 1; Athena starts next month's plan ten days ahead.
 */
function Months({ c }: { c: CampaignDetail }) {
  const plan = usePlanMonth(c.id);
  const done = new Set((c.months ?? []).map((m) => m.month));
  const options = upcoming().filter((m) => !done.has(m));
  const [month, setMonth] = useState(options[0] ?? "");
  return (
    <Section
      icon={CalendarDays}
      title="Month by month"
      description={
        c.mode === "always_on"
          ? "An always-on plan: each month gets its own calendar and posts with this strategy, without repeating earlier months. Athena starts next month's plan ten days ahead; nothing is made before Gate 1."
          : "Keep this strategy and plan the client's social posts one month at a time (always-on). Nothing is made before Gate 1."
      }
    >
      {c.months?.length ? (
        <ul className="flex flex-wrap gap-2 text-sm">
          {c.months.map((m) => (
            <li key={m.month} className="rounded-full border border-line px-3 py-1">
              {monthLabel(m.month)}: {STEP_LABEL[m.state] ?? m.state.replaceAll("_", " ")}
            </li>
          ))}
        </ul>
      ) : null}
      {options.length ? (
        <div className="flex flex-wrap items-end gap-2">
          <Field id={`month-${c.id}`} label="Plan">
            <select id={`month-${c.id}`} className={`${FIELD} h-9`} value={month} onChange={(e) => setMonth(e.target.value)}>
              {options.map((m) => (
                <option key={m} value={m}>
                  {monthLabel(m)}
                </option>
              ))}
            </select>
          </Field>
          <Button size="sm" variant="ai" disabled={plan.isPending || !month} onClick={() => plan.mutate(month)}>
            <Sparkles aria-hidden />
            {plan.isPending ? "Starting…" : `Plan ${month ? monthLabel(month) : "the month"}`}
          </Button>
        </div>
      ) : null}
      {plan.error ? <ResultBox ok={false} title="Could not do that" note={plan.error.message} /> : null}
    </Section>
  );
}

/** ADR-0016: a campaign that waited a month for a person is archived; Resume puts it back. */
function Archived({ c }: { c: CampaignDetail }) {
  const resume = useResumeCampaign();
  return (
    <div className="flex flex-col gap-2">
      <ResultBox info="Archived after waiting 30 days" note="Nobody decided for a month, so Athena put this campaign aside. Nothing was lost: Resume puts it back where it was waiting." />
      <div>
        <Button variant="primary" size="sm" disabled={resume.isPending} onClick={() => resume.mutate(c.id)}>
          {resume.isPending ? "Resuming…" : "Resume the campaign"}
        </Button>
      </div>
      {resume.error ? <ResultBox ok={false} title="Could not resume it" note={resume.error.message} /> : null}
    </div>
  );
}

export function Plan({ c }: { c: CampaignDetail }) {
  const plan = c.plan;
  if (!plan || plan.state === "cancelled") return <StartPlan c={c} />;
  const concepts = plan.concepts ?? [];
  const working = WORKING.has(plan.state);
  return (
    <div id="plan-output" className="flex scroll-mt-4 flex-col gap-4">
      {plan.state === "archived" ? <Archived c={c} /> : null}
      <Research c={c} plan={plan} />
      {plan.competitors?.findings?.length ? <PinnedSocial value={plan.competitors} /> : null}
      <Alignment c={c} plan={plan} />
      {plan.state === "awaiting_strategy_pick" ? <Pick c={c} plan={plan} /> : <Directions c={c} plan={plan} />}
      <Strategy c={c} plan={plan} />
      <Calendar c={c} plan={plan} />
      {plan.regulated && (plan.state === "awaiting_gate_1" || plan.state === "awaiting_gate_2") ? (
        <ResultBox
          info={`Regulated category: ${plan.regulated}`}
          note="Athena blocks claims the brand library cannot back up and any promise of results. Before approving, check prices, offers and any rules for this category (for example, education outcomes or health claims)."
        />
      ) : null}
      <CampaignLanguages c={c} plan={plan} />
      <div id="step-gate" className={`scroll-mt-4 ${THUMB}`}>
        <GateBar c={c} plan={plan} />
      </div>
      {needsClient(plan.client_review, plan.state) ? <ReviewLinksPanel campaignId={c.id} /> : null}
      {needsClient(plan.client_review, plan.state) || (plan.rounds ?? []).length ? <ClientFeedback c={c} plan={plan} /> : null}
      {plan.strategy && !working ? <Months c={c} /> : null}
      {concepts.length ? (
        <Section
          id="step-posts"
          icon={LayoutGrid}
          title={plan.state === "awaiting_gate_1" || WORKING.has(plan.state) && !plan.concepts?.some((x) => x.items?.length) ? "Posts for Gate 1" : "Posts"}
          description={`${concepts.length} posts with their captions. Producing the generated pictures may cost up to ${usd(plan.estimate_usd)}; the client's own photos cost nothing.`}
        >
          <ul className={`grid gap-4 lg:grid-cols-2 ${THUMB}`} aria-label="Concepts">
            {concepts.map((v) => (
              <ConceptCard key={v.concept.id} v={v} campaignId={c.id} clientId={c.client_id} state={plan.state} clientReview={plan.client_review} />
            ))}
          </ul>
          <div className={`flex flex-col gap-5 ${THUMB}`}>
            <Regenerate c={c} plan={plan} step="posts" />
            <Regenerate c={c} plan={plan} step="captions" />
          </div>
        </Section>
      ) : null}
      {plan.state === "failed" || plan.state === "awaiting_gate_1" || plan.state === "completed" ? <StartPlan c={c} again /> : null}
    </div>
  );
}
