"use client";

/**
 * The social research panel (pull request 77 in the original repository), kept as it was designed: the same place in
 * "Plan the campaign", the same labels, order and defaults (no evidence selected until someone chooses a
 * snapshot, no finding used until someone ticks it). Underneath it runs on the competitor reads
 * (ADR-0061, ADR-0075): a "research snapshot" is a read, her manual sample is saved to this campaign's
 * competitors and read with the client's, and her AI button analyses a read's posts again.
 */

import {
  type CompetitorEvidence,
  type ResearchSnapshot,
  useCampaignCompetitors,
  useCompetitorAnalysis,
  useCompetitorRead,
  useCompetitorReads,
} from "@athena/api-client";
import { type ReactNode, useEffect, useState } from "react";

import { BookOpenCheck, Sparkles, Telescope } from "lucide-react";

import { AREA, FIELD, Field, Section } from "@/components/brief-parts";
import { SectionTitle } from "@/components/section-title";
import { ResultBox } from "@/components/result-box";
import { RunSteps, type StepDef } from "@/components/run-steps";
import { Button, wrapOnPhone } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

const metricNames = ["likes", "comments", "shares", "saves", "views", "followers"] as const;
const INTERACTIONS = ["likes", "comments", "shares", "saves"];
type Metric = { value: number; source: string; checked_at: string } | undefined;
type Post = {
  id: string;
  platform: string;
  account: string;
  url: string;
  caption: string;
  posted_at: string | null;
  format: string;
  content_pillar: string;
  hook: string;
  creative_breakdown: string;
  model?: { pillar: string; hook: string };
} & Record<(typeof metricNames)[number], Metric>;
type Engagement = { post_id: string; rate: number | null; basis: string; included: string[]; missing: string[] };
export type SocialSelection = { landscape_id: string; findings: string[] };

const SECTION = { works: "works", white_space: "white space", stand_apart: "stand apart" } as const;
const READING = new Set(["created", "collecting", "reading_sites", "reading_ads", "analysing", "breaking_down", "landscaping"]);
const READ_STEPS: StepDef[] = [
  { step: "social.collect", title: "Read the posts", doing: "Reading each competitor's posts, with the ones entered by hand." },
  { step: "competitor.sites", title: "Read their websites", doing: "Reading each competitor's website and products." },
  { step: "competitor.ads", title: "Read their ads", doing: "Reading the ads staff pasted and, with a key, the Meta Ad Library." },
  { step: "social.post_analysis", title: "Study the posts", doing: "Reading each top post's hook, format, pillar and feeling." },
  { step: "social.reel_breakdown", title: "Break down the top reels", doing: "Writing a storyboard and adaptations for each competitor's strongest reels." },
  { step: "social.landscape", title: "Find patterns", doing: "Working out patterns and hypotheses, citing the posts." },
];
const ANALYSIS_STEPS: StepDef[] = READ_STEPS.slice(3);

/** Every finding with the id the API pins it by ("works-1"), in the landscape's own order. */
function findingsOf(snap: ResearchSnapshot) {
  return (["works", "white_space", "stand_apart"] as const).flatMap((key) =>
    (snap.landscape[key] ?? []).map((f, n) => ({ id: `${key}-${n + 1}`, category: SECTION[key], interpretation: f.text, post_ids: f.post_ids ?? [] })),
  );
}

/** The read's posts in the panel's shape, numbered as the API cites them (c1p2: competitor 1, post 2). */
function postsOf(snap: ResearchSnapshot): { posts: Post[]; engagement: Engagement[] } {
  const posts: Post[] = [];
  const engagement: Engagement[] = [];
  const at = snap.posts?.checked_at ?? snap.checked_at;
  (snap.posts?.competitors ?? []).forEach((who, ci) =>
    (who.posts ?? []).forEach((p, n) => {
      const id = `c${ci + 1}p${n + 1}`;
      const source = p.by_hand ? "manual" : "read";
      const m = (v: number | null | undefined): Metric => (v == null ? undefined : { value: v, source, checked_at: at });
      const reading = (snap.analyses?.posts ?? []).find((a) => a.post_id === id);
      posts.push({
        id,
        platform: who.platform,
        account: who.name,
        url: p.url ?? who.url,
        caption: p.caption ?? "",
        posted_at: p.posted_at ?? null,
        format: p.format ?? "unknown",
        likes: m(p.likes),
        comments: m(p.comments),
        shares: m(p.shares),
        saves: m(p.saves),
        views: m(p.views),
        followers: m(who.followers),
        content_pillar: p.staff_pillar || "unclassified",
        hook: p.staff_hook ?? "",
        creative_breakdown: p.staff_breakdown ?? "",
        model: reading ? { pillar: reading.pillar.replace(/_/g, " "), hook: reading.hook } : undefined,
      });
      const included = p.er_basis ?? [];
      engagement.push({ post_id: id, rate: p.er ?? null, basis: p.er_by ?? "followers", included, missing: INTERACTIONS.filter((k) => !included.includes(k)) });
    }),
  );
  return { posts, engagement };
}

/** Per account: the staff pillar tags in the sample, and the top three posts on the account's own basis. */
function summaryOf(snap: ResearchSnapshot, posts: Post[]) {
  const pillar_counts: Record<string, Record<string, number>> = {};
  const top_performers: Record<string, string[]> = {};
  for (const p of posts) {
    const key = `${p.platform}:${p.account}`;
    const counts = (pillar_counts[key] ??= {});
    counts[p.content_pillar] = (counts[p.content_pillar] ?? 0) + 1;
  }
  (snap.posts?.competitors ?? []).forEach((who, ci) => {
    const key = `${who.platform}:${who.name}`;
    const ranked = (who.posts ?? [])
      .map((p, n) => {
        const base = p.er_by === "views" ? who.median_er_views : who.median_er;
        return { id: `c${ci + 1}p${n + 1}`, s: p.er == null ? null : base ? p.er / base : 0 };
      })
      .filter((x) => x.s !== null)
      .sort((a, b) => (b.s ?? 0) - (a.s ?? 0));
    if (who.posts?.length) top_performers[key] = [...(top_performers[key] ?? []), ...ranked.slice(0, 3).map((x) => x.id)];
  });
  return { pillar_counts, top_performers };
}

/** One group of the panel: a sunken box with its own accent heading, so the parts read apart at a glance. */
function Sub({ title, htmlFor, children }: { title: string; htmlFor?: string; children: ReactNode }) {
  const heading = "display text-sm tracking-wide text-accent";
  // A box whose heading labels a field is named by that field; any other box is named by its heading.
  return <section aria-label={htmlFor ? undefined : title} className="flex flex-col gap-2 rounded-control border border-line bg-sunken p-3 text-sm">
    {htmlFor ? <label htmlFor={htmlFor} className={heading}>{title}</label> : <h4 className={heading}>{title}</h4>}
    {children}
  </section>;
}

function Evidence({ posts }: { posts: Post[] }) {
  return <div className="flex flex-col gap-3">{posts.map((p) => <details key={p.id} className="rounded-control border border-line bg-surface p-3 text-sm">
    <summary className="min-h-6 cursor-pointer">{p.account} · {p.platform} · {p.format} · {p.posted_at ? new Date(p.posted_at).toLocaleDateString("en-SG") : "Date unavailable"}</summary>
    <a className="my-2 inline-flex min-h-6 items-center underline" href={p.url} target="_blank" rel="noreferrer">Source post</a>
    <p className="whitespace-pre-wrap break-words">{p.caption || "Caption unavailable"}</p>
    <dl className="grid grid-cols-2 gap-2 py-2 sm:grid-cols-3">{metricNames.map((name) => <div key={name}><dt className="capitalize">{name}</dt><dd>{p[name] ? `${p[name].value} · ${p[name].source} · ${new Date(p[name].checked_at).toLocaleDateString("en-SG")}` : "Unavailable"}</dd></div>)}</dl>
    <p>Staff interpretation · Pillar: {p.content_pillar} · Hook: {p.hook || "Unclassified"}</p>
    {p.model ? <p>Model interpretation · Pillar: {p.model.pillar} · Hook: {p.model.hook || "Unclassified"}</p> : null}
    <details><summary className="min-h-6">Creative breakdown (staff interpretation)</summary><p className="whitespace-pre-wrap">{p.creative_breakdown || "No creative breakdown supplied. No video or audio analysis has been performed."}</p></details>
  </details>)}</div>;
}

/** The pinned evidence on the plan, as the panel's PinnedSocial showed it. */
export function PinnedSocial({ value }: { value: CompetitorEvidence }) {
  const seen = new Set<string>();
  const posts: Post[] = (value.findings ?? []).flatMap((f) => f.posts ?? []).filter((p) => !p.post_id.startsWith("w") && !seen.has(p.post_id) && seen.add(p.post_id)).map((p) => {
    const source = p.by_hand ? "manual" : "read";
    const at = p.checked_at ?? value.checked_at;
    const m = (v: number | null | undefined): Metric => (v == null ? undefined : { value: v, source, checked_at: at });
    return { id: p.post_id, platform: p.platform ?? "", account: p.competitor, url: p.url ?? "", caption: p.caption ?? "", posted_at: p.posted_at ?? null, format: p.format ?? "unknown", likes: m(p.likes), comments: m(p.comments), shares: m(p.shares), saves: m(p.saves), views: m(p.views), followers: m(p.followers), content_pillar: p.staff_pillar || "unclassified", hook: p.staff_hook ?? "", creative_breakdown: p.staff_breakdown ?? "", model: p.hook ? { pillar: (p.pillar ?? "").replace(/_/g, " "), hook: p.hook } : undefined };
  });
  return <Section id="step-social-evidence" icon={BookOpenCheck} title="Social evidence used by this plan" description="Pinned selection. Refreshing research does not change this strategy or calendar.">
    <Sub title="Findings used">
      {(value.findings ?? []).map((f) => <p key={f.id}>{f.text} · model interpretation · Evidence: {(f.post_ids ?? []).join(", ")}</p>)}
    </Sub>
    {posts.length ? <Sub title="Post evidence"><Evidence posts={posts} /></Sub> : null}
  </Section>;
}

export function SocialResearch({ clientId, campaignId, onSelect }: { clientId: string; campaignId: string; onSelect: (s: SocialSelection | null) => void }) {
  const reads = useCompetitorReads(clientId, campaignId);
  const own = useCampaignCompetitors(campaignId);
  const analysis = useCompetitorAnalysis(clientId);
  const [active, setActive] = useState("");
  const [chosen, setChosen] = useState<string[]>([]);
  const [posts, setPosts] = useState<Manual[]>([]);
  const [error, setError] = useState("");
  const [waiting, setWaiting] = useState<"" | "read" | "analysis">("");
  const snap = useCompetitorRead(clientId, active || null);
  const research = snap.data;
  const evidence = research ? postsOf(research) : null;
  const summary = research && evidence ? summaryOf(research, evidence.posts) : null;
  const findings = research ? findingsOf(research) : [];
  const run = waiting === "read" ? own.view.data : waiting === "analysis" ? analysis.view.data : null;
  const busy = Boolean(waiting) || own.save.isPending || own.collect.isPending || analysis.start.isPending;
  function selectSnapshot(id: string) { setActive(id); setChosen([]); onSelect(null); }
  // When a snapshot being made here is ready, it joins the list and is selected, as before.
  const done = waiting && run?.state === "ready" ? (waiting === "analysis" ? (analysis.view.data?.landscape_id ?? "") : "newest") : "";
  const { refetch } = reads;
  useEffect(() => {
    if (!done) return;
    void refetch().then((r) => {
      const id = done === "newest" ? r.data?.[0]?.landscape_id : done;
      if (id) { setActive(id); setChosen([]); onSelect(null); }
      setWaiting("");
    });
  }, [done, refetch, onSelect]);
  const failed = waiting && run?.state === "failed";
  async function save(analyse = false) {
    setError("");
    try {
      if (analyse && active) {
        setWaiting("analysis");
        await analysis.start.mutateAsync(active);
        return;
      }
      // Her manual sample: each account becomes one of this campaign's competitors, its posts entered by hand.
      const today = new Date().toISOString().slice(0, 10);
      const list = structuredClone(own.view.data?.competitors.competitors ?? []);
      for (const o of posts) {
        let who = list.find((c) => c.name.trim().toLowerCase() === o.account.toLowerCase());
        if (!who) { who = { name: o.account, handle: "", website: null, links: [], observations: [] }; list.push(who); }
        const hand = (who.by_hand ??= { checked_at: today, followers: {}, posts: [] });
        hand.checked_at = today;
        hand.posts = [...(hand.posts ?? []), { url: o.url, caption: o.caption, posted_at: o.date || null, format: o.format === "unknown" ? null : (o.format as "image" | "carousel" | "reel" | "video"), likes: o.likes, comments: o.comments, shares: o.shares, saves: o.saves, views: o.views, pillar: o.pillar || null, hook: o.hook, breakdown: o.breakdown }];
        if (o.followers != null) hand.followers = { ...(hand.followers ?? {}), [o.platform]: o.followers };
      }
      await own.save.mutateAsync({ competitors: list });
      setWaiting("read");
      await own.collect.mutateAsync();
      setPosts([]);
    } catch (e) { setWaiting(""); setError(e instanceof Error ? e.message : "Research could not be saved."); }
  }
  return <div className="flex flex-col gap-3 rounded-card border border-line p-4">
    <SectionTitle icon={Telescope} as="h3" size="sm">Social research</SectionTitle>
    <p className="text-sm text-muted">Record fresh observations, review their evidence, then choose findings for the strategy, calendar and concepts. No scraping or account login.</p>
    <Sub title="Research snapshot" htmlFor="social-snapshot">
      <select id="social-snapshot" className={FIELD} value={active} onChange={(e) => selectSnapshot(e.target.value)}>
        <option value="">No social evidence selected</option>{(reads.data ?? []).map((r) => <option key={r.landscape_id} value={r.landscape_id}>{new Date(r.created_at).toLocaleString("en-SG")} · {r.posts} posts{r.analysed_again ? " · analysed again" : ""}{r.campaign_id ? " · this campaign" : ""}</option>)}
      </select>
    </Sub>
    {research && evidence && summary ? <>
      <Sub title="Sample summary">
        <p>Sample pillar distribution (staff tags, not model-measured):</p>
        {Object.entries(summary.pillar_counts).map(([account, counts]) => { const total = Object.values(counts).reduce((a, b) => a + b, 0); return <p key={account}>{account}: {Object.entries(counts).map(([name, n]) => `${name} ${n}/${total} (${Math.round(100 * n / total)}%)`).join("; ")}</p>; })}
        <p>Top performers within each account: {Object.entries(summary.top_performers).map(([account, ids]) => `${account}: ${ids.join(", ") || "No comparable metrics"}`).join("; ")}</p>
      </Sub>
      <Sub title="Engagement rates">
        {evidence.engagement.map((m) => <p key={m.post_id} className="text-xs">{m.post_id}: {m.rate === null ? "Rate unavailable" : `${(100 * m.rate).toFixed(2)}% by ${m.basis}`} · included: {m.included.join(", ") || "none"}; missing: {m.missing.join(", ") || "none"}. Rates with different bases or missing counts are not comparable.</p>)}
      </Sub>
      <Sub title="Post evidence">
        <Evidence posts={evidence.posts} />
      </Sub>
      <Sub title="Patterns and hypotheses">
        <Button variant="ai" className={wrapOnPhone} disabled={busy || !evidence.posts.length} onClick={() => save(true)}><Sparkles aria-hidden />Analyse patterns and hypotheses with AI</Button>
        <p className="text-xs text-muted">Uses the agency model and budget. Captions, pictures and staff annotations; no video or audio inference.</p>
        {run && waiting === "analysis" ? <RunSteps label="Analysing patterns and hypotheses" defs={ANALYSIS_STEPS} steps={run.steps ?? []} failed={run.state === "failed"} compact={!READING.has(run.state ?? "")} /> : null}
      </Sub>
      <Sub title="Findings to use">
        {findings.map((f) => <label key={f.id} className="flex items-start gap-2"><input type="checkbox" className="size-6 shrink-0" checked={chosen.includes(f.id)} onChange={(e) => { const ids = e.target.checked ? [...chosen, f.id] : chosen.filter((i) => i !== f.id); setChosen(ids); onSelect(ids.length ? { landscape_id: active, findings: ids } : null); }} /><span>{f.category}: {f.interpretation} · model interpretation. Evidence: {f.post_ids.map((id) => { const p = evidence.posts.find((p) => p.id === id); const site = /^w(\d+)$/.test(id) ? research.sites?.sites?.[Number(id.slice(1)) - 1] : undefined; const url = p?.url || site?.website || ""; return url ? <a key={id} href={url} target="_blank" rel="noreferrer" className="ml-2 inline-flex min-h-6 min-w-6 items-center underline">{id}</a> : null; })}</span></label>)}
        {research.landscape.dropped ? <p>{research.landscape.dropped} unsupported findings were omitted.</p> : null}
      </Sub>
    </> : null}
    <details className="rounded-control border border-line bg-sunken p-3 text-sm"><summary className="display min-h-6 cursor-pointer text-sm tracking-wide text-accent">Add a fresh manual sample</summary>
      <PostForm onAdd={(p) => setPosts((prev) => [...prev, p])} />
      <p>{posts.length} unsaved post observations</p>
      <Button disabled={busy || !posts.length} onClick={() => save()}>Save new research snapshot</Button>
      <p className="mt-1 text-xs text-muted">Saves these posts to this campaign&apos;s competitors and reads them with the client&apos;s (a few cents).</p>
      {run && waiting === "read" ? <div className="mt-2"><RunSteps label="Saving the research snapshot" defs={READ_STEPS} steps={run.steps ?? []} failed={run.state === "failed"} compact={!READING.has(run.state ?? "")} /></div> : null}
    </details>
    {error ? <ResultBox ok={false} title="Research could not be saved" note={error} /> : null}
    {failed && run?.error ? <ResultBox ok={false} title="The research stopped" note={run.error} /> : null}
  </div>;
}

type Manual = {
  platform: string;
  format: string;
  account: string;
  url: string;
  caption: string;
  date: string;
  pillar: string;
  hook: string;
  breakdown: string;
} & Partial<Record<(typeof metricNames)[number], number>>;

function PostForm({ onAdd }: { onAdd: (p: Manual) => void }) {
  const [values, setValues] = useState<Record<string, string>>({ platform: "instagram", format: "image" });
  const [error, setError] = useState("");
  const text = (name: string) => values[name] || "";
  function add() {
    const url = text("url");
    if (!text("account").trim() || !url.startsWith(`https://www.${text("platform")}.com/`) && !url.startsWith(`https://${text("platform")}.com/`)) { setError("Enter an account and its HTTPS platform post URL."); return; }
    const metrics: Partial<Record<(typeof metricNames)[number], number>> = {};
    for (const name of metricNames) {
      if (text(name).trim() === "") continue;
      const value = Number(text(name));
      if (!Number.isSafeInteger(value) || value < 0) { setError("Metrics must be non-negative whole numbers."); return; }
      metrics[name] = value;
    }
    onAdd({ platform: text("platform"), format: text("format"), account: text("account").trim(), url, caption: text("caption"), date: text("date"), pillar: text("pillar"), hook: text("hook"), breakdown: text("breakdown"), ...metrics });
    setError(""); setValues({ platform: text("platform"), format: text("format"), account: text("account") });
  }
  return <div className="my-3 grid gap-3 sm:grid-cols-2">
    {["platform", "format"].map((name) => <Field key={name} id={`social-${name}`} label={name}><select id={`social-${name}`} className={FIELD} value={text(name)} onChange={(e) => setValues({ ...values, [name]: e.target.value })}>{(name === "platform" ? ["instagram", "tiktok"] : ["image", "carousel", "reel", "video", "unknown"]).map((v) => <option key={v}>{v}</option>)}</select></Field>)}
    {["account", "url", "date", "pillar", "hook", ...metricNames].map((name) => <Field key={name} id={`social-${name}`} label={`${name}${metricNames.includes(name as typeof metricNames[number]) ? " (leave missing blank)" : ""}`}><Input id={`social-${name}`} className={FIELD} type={name === "date" ? "date" : "text"} value={text(name)} onChange={(e) => setValues({ ...values, [name]: e.target.value })} /></Field>)}
    {["caption", "breakdown"].map((name) => <Field key={name} id={`social-${name}`} label={name === "breakdown" ? "Creative breakdown (your interpretation)" : "Caption"}><textarea id={`social-${name}`} className={AREA} value={text(name)} onChange={(e) => setValues({ ...values, [name]: e.target.value })} /></Field>)}
    <Button onClick={add}>Add observation to sample</Button>{error ? <p role="alert">{error}</p> : null}
  </div>;
}
