"use client";

import {
  type Brief,
  type BriefSuggestions,
  type CampaignDetail,
  useCampaign,
  useCampaignReview,
  useClient,
  useConfirmBrief,
  useDeleteCampaign,
  useSuggestBrief,
} from "@athena/api-client";
import {
  ArrowLeft,
  CalendarDays,
  Check,
  Copy,
  Images,
  Megaphone,
  MessageCircleQuestion,
  Paperclip,
  Plus,
  Quote,
  ShieldCheck,
  Sparkles,
  Target,
  Trash2,
  TriangleAlert,
  X,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useState } from "react";

import { AiProgress } from "@/components/ai-progress";
import { AppShell } from "@/components/app-shell";
import { useAssistantPage } from "@/components/assistant";
import { AREA, CampaignAssetsPanel, FIELD, Field, PastedTextBox, Pill, Section, SuggestionNote } from "@/components/brief-parts";
import { PageLoading } from "@/components/loading";
import { ResultBox } from "@/components/result-box";

import { Plan } from "./plan";
import { PlanProgress } from "./progress";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ErrorHelp } from "@/components/error-help";

type Sourced = NonNullable<Brief["objective"]>;
type Dated = Brief["dates"] extends (infer D)[] | undefined ? D : never;
type ChannelItem = Brief["channels"] extends (infer C)[] | undefined ? C : never;
type Single = "objective" | "audience" | "offer" | "budget" | "tone";
type Many = "key_messages" | "mandatory" | "avoid";
type Suggestion = { basis: string; source?: string };

const CHANNELS: Record<ChannelItem["channel"], string> = {
  instagram_feed: "Instagram feed",
  instagram_story: "Instagram story",
  instagram_reel: "Instagram reel",
  facebook_feed: "Facebook feed",
  facebook_story: "Facebook story",
  tiktok: "TikTok",
  linkedin: "LinkedIn",
  xiaohongshu: "Xiaohongshu",
  other: "Other",
};
const LANGUAGES = { en: "English", zh: "Chinese", ms: "Malay", ta: "Tamil" } as const;
const SINGLE_LABEL: Record<Single, string> = { objective: "Objective", audience: "Audience", offer: "Offer", budget: "Budget", tone: "Tone" };
const SINGLE_HELP: Record<Single, string> = {
  objective: "What the campaign should achieve.",
  audience: "Who the posts speak to.",
  offer: "The product, service or promotion, with prices.",
  budget: "Money for the campaign or for boosting posts.",
  tone: "How the posts should sound.",
};

/** Where a value came from, or a clear warning that Athena found no quote for it. */
function Sources({ item, edited }: { item: { sources?: Sourced["sources"]; verified: boolean }; edited?: boolean }) {
  if (edited || (item.verified && !item.sources?.length)) return <p className="text-xs text-muted">Written by the team.</p>;
  if (!item.verified || !item.sources?.length)
    return (
      <p className="flex items-center gap-1 text-xs text-warn">
        <TriangleAlert aria-hidden className="size-3.5" /> No quote found in the brief: check this.
      </p>
    );
  return (
    <ul className="flex flex-col gap-1">
      {item.sources.map((s, i) => (
        <li key={i} className="flex items-start gap-1.5 text-xs text-muted">
          <Quote aria-hidden className="mt-0.5 size-3 shrink-0 text-accent" />
          <span>
            <span className="font-medium text-fg">
              {s.file}, {s.ref}:
            </span>{" "}
            “{s.quote}”
          </span>
        </li>
      ))}
    </ul>
  );
}

function without<T>(o: Record<string, T>, key: string): Record<string, T> {
  const next = { ...o };
  delete next[key];
  return next;
}

const blank = (value = ""): Sourced => ({ value, sources: [], verified: true });

function BriefForm({ c, onDone }: { c: CampaignDetail; onDone: () => void }) {
  const confirm = useConfirmBrief(c.id);
  const suggest = useSuggestBrief(c.id);
  const start = (c.brief ?? c.draft)!;
  const [b, setB] = useState<Brief>({ ...start, answers: c.brief?.answers ?? [] });
  const [name, setName] = useState(c.name);
  const [edited, setEdited] = useState<Set<string>>(new Set());
  const [suggested, setSuggested] = useState<Record<string, Suggestion>>({});
  const [copied, setCopied] = useState(false);
  const [only, setOnly] = useState<string | null>(null);
  const touch = (k: string) => {
    setEdited(new Set(edited).add(k));
    if (suggested[k]) setSuggested((s) => without(s, k));
  };
  const answer = (q: string) => b.answers?.find((a) => a.question === q)?.answer ?? "";
  const withAnswer = (brief: Brief, q: string, text: string): Brief => ({
    ...brief,
    answers: [...(brief.answers ?? []).filter((a) => a.question !== q), ...(text ? [{ question: q, answer: text }] : [])],
  });
  const questions = b.open_questions ?? [];
  const unanswered = questions.filter((q) => !answer(q.question).trim());

  /** Pre-fill empty answers and fields with AI suggestions, marked so staff can check them. */
  const apply = (s: BriefSuggestions, onlyQuestion: string | null) => {
    let next = b;
    const marks: Record<string, Suggestion> = {};
    for (const a of s.answers ?? []) {
      if (onlyQuestion && a.question !== onlyQuestion) continue;
      if (answer(a.question).trim()) continue;
      next = withAnswer(next, a.question, a.answer);
      marks[`q:${a.question}`] = { basis: a.basis, source: a.source };
    }
    if (!onlyQuestion) {
      for (const f of s.fields ?? []) {
        if (f.field === "key_messages" || f.field === "mandatory" || f.field === "avoid") {
          const items = next[f.field] ?? [];
          if (items.some((x) => x.value === f.value)) continue;
          marks[`${f.field}.${items.length}`] = { basis: f.basis, source: f.source };
          next = { ...next, [f.field]: [...items, blank(f.value)] };
        } else if (!next[f.field]?.value?.trim()) {
          marks[f.field] = { basis: f.basis, source: f.source };
          next = { ...next, [f.field]: blank(f.value) };
        }
      }
    }
    setB(next);
    setSuggested({ ...suggested, ...marks });
  };
  const runSuggest = (onlyQuestion: string | null) => {
    setOnly(onlyQuestion);
    suggest.mutate(b, { onSuccess: (s) => apply(s, onlyQuestion) });
  };
  const clearSuggestion = (key: string, undo: () => void) => {
    undo();
    setSuggested((s) => without(s, key));
  };
  const pendingCount = Object.keys(suggested).length;

  // The assistant sees this form and can fill it: a confirmed fill_form lands here, marked as suggestions.
  const fillFromAssistant = useCallback((patch: Record<string, unknown>) => {
    const marks: Record<string, Suggestion> = {};
    setB((prev) => {
      const next: Brief = { ...prev };
      for (const k of ["objective", "audience", "offer", "budget", "tone"] as const) {
        const v = patch[k] as { value?: string } | string | null | undefined;
        if (v === undefined) continue;
        const value = typeof v === "string" ? v : v?.value;
        next[k] = value ? blank(value) : null;
        if (value) marks[k] = { basis: "assistant", source: "Assistant" };
      }
      for (const k of ["key_messages", "mandatory", "avoid"] as const) {
        const list = patch[k] as ({ value: string } | string)[] | undefined;
        if (!list) continue;
        next[k] = list.map((x) => blank(typeof x === "string" ? x : x.value));
        list.forEach((_, i) => (marks[`${k}.${i}`] = { basis: "assistant", source: "Assistant" }));
      }
      if (Array.isArray(patch.languages)) next.languages = patch.languages as Brief["languages"];
      if (Array.isArray(patch.channels)) next.channels = patch.channels as Brief["channels"];
      if (Array.isArray(patch.dates)) next.dates = patch.dates as Brief["dates"];
      if (Array.isArray(patch.answers)) {
        for (const a of patch.answers as { question: string; answer: string }[]) {
          next.answers = [...(next.answers ?? []).filter((x) => x.question !== a.question), a];
          marks[`q:${a.question}`] = { basis: "assistant", source: "Assistant" };
        }
      }
      return next;
    });
    setSuggested((s) => ({ ...s, ...marks }));
  }, []);
  useAssistantPage({ clientId: c.client_id, campaignId: c.id, form: b as unknown as Record<string, unknown>, onFillForm: fillFromAssistant });

  return (
    <form
      className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]"
      onSubmit={(e) => {
        e.preventDefault();
        confirm.mutate({ name: name.trim() || c.name, brief: b }, { onSuccess: onDone });
      }}
    >
      <div className="flex flex-col gap-4">
        {c.reading && !c.brief ? (
          <ResultBox
            info="Read by AI"
            id="reading"
            note={`${c.reading.model} with ${c.reading.prompt}, ${(c.reading.duration_ms / 1000).toFixed(0)} s, $${c.reading.cost_usd.toFixed(2)}. ${
              c.reading.unverified
                ? `${c.reading.unverified} value${c.reading.unverified === 1 ? " has" : "s have"} no quote in the brief: check ${c.reading.unverified === 1 ? "it" : "them"}.`
                : "Every value quotes the brief."
            }`}
          />
        ) : null}

        <Section icon={Target} title="Goal and audience" description="What the campaign is for and who it speaks to.">
          <Field id="c-name" label="Campaign name">
            <Input id="c-name" className={FIELD} value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          {(["objective", "audience", "tone"] as Single[]).map((key) => (
            <SingleField key={key} k={key} b={b} setB={setB} edited={edited} touch={touch} suggested={suggested} clear={clearSuggestion} />
          ))}
        </Section>

        <Section icon={Megaphone} title="Offer and messages" description="What is on offer, and what every post should get across.">
          {(["offer", "budget"] as Single[]).map((key) => (
            <SingleField key={key} k={key} b={b} setB={setB} edited={edited} touch={touch} suggested={suggested} clear={clearSuggestion} />
          ))}
          <ListField k="key_messages" label="Key messages" add="Add a message" b={b} setB={setB} edited={edited} touch={touch} suggested={suggested} clear={clearSuggestion} />
        </Section>

        <Section icon={ShieldCheck} title="Must include and avoid" description="Logos, legal lines, hashtags; and what never to say or show.">
          <ListField k="mandatory" label="Must include" add="Add a must-have" b={b} setB={setB} edited={edited} touch={touch} suggested={suggested} clear={clearSuggestion} />
          <ListField k="avoid" label="Avoid" add="Add something to avoid" b={b} setB={setB} edited={edited} touch={touch} suggested={suggested} clear={clearSuggestion} />
        </Section>

        <Section icon={CalendarDays} title="Timing, channels and languages">
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-semibold text-fg">Dates</legend>
            {(b.dates ?? []).map((d: Dated, i) => {
              const set = (patch: Partial<Dated>) => {
                touch(`dates.${i}`);
                setB({ ...b, dates: (b.dates ?? []).map((x, j) => (j === i ? { ...x, ...patch, sources: [], verified: true } : x)) });
              };
              return (
                <div key={i} className="flex flex-col gap-1">
                  <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,9rem)_auto] gap-2">
                    <Input className={FIELD} aria-label={`Date ${i + 1}: what`} value={d.label} onChange={(e) => set({ label: e.target.value })} />
                    <Input className={FIELD} aria-label={`Date ${i + 1}: when`} value={d.date} onChange={(e) => set({ date: e.target.value })} />
                    <Button type="button" variant="ghost" size="sm" aria-label={`Remove date ${i + 1}`} onClick={() => setB({ ...b, dates: (b.dates ?? []).filter((_, j) => j !== i) })}>
                      <X aria-hidden />
                    </Button>
                  </div>
                  <Sources item={d} edited={edited.has(`dates.${i}`)} />
                </div>
              );
            })}
            <Button type="button" variant="ghost" size="sm" className="w-fit" onClick={() => (touch(`dates.${b.dates?.length ?? 0}`), setB({ ...b, dates: [...(b.dates ?? []), { label: "", date: "", sources: [], verified: true }] }))}>
              <Plus aria-hidden /> Add a date
            </Button>
          </fieldset>
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-semibold text-fg">Channels</legend>
            {(b.channels ?? []).map((ch: ChannelItem, i) => {
              const set = (patch: Partial<ChannelItem>) => {
                touch(`channels.${i}`);
                setB({ ...b, channels: (b.channels ?? []).map((x, j) => (j === i ? { ...x, ...patch, sources: [], verified: true } : x)) });
              };
              return (
                <div key={i} className="flex flex-col gap-1">
                  <div className="grid grid-cols-[minmax(0,11rem)_minmax(0,1fr)_auto] gap-2">
                    <select aria-label={`Channel ${i + 1}`} className={`h-11 rounded-control border px-3 text-base text-fg ${FIELD}`} value={ch.channel} onChange={(e) => set({ channel: e.target.value as ChannelItem["channel"] })}>
                      {Object.entries(CHANNELS).map(([v, l]) => (
                        <option key={v} value={v}>
                          {l}
                        </option>
                      ))}
                    </select>
                    <Input className={FIELD} aria-label={`Channel ${i + 1}: detail`} placeholder="e.g. 3 posts a week" value={ch.detail ?? ""} onChange={(e) => set({ detail: e.target.value || null })} />
                    <Button type="button" variant="ghost" size="sm" aria-label={`Remove channel ${i + 1}`} onClick={() => setB({ ...b, channels: (b.channels ?? []).filter((_, j) => j !== i) })}>
                      <X aria-hidden />
                    </Button>
                  </div>
                  <Sources item={ch} edited={edited.has(`channels.${i}`)} />
                </div>
              );
            })}
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="w-fit"
              onClick={() => (touch(`channels.${b.channels?.length ?? 0}`), setB({ ...b, channels: [...(b.channels ?? []), { channel: "instagram_feed", detail: null, sources: [], verified: true }] }))}
            >
              <Plus aria-hidden /> Add a channel
            </Button>
          </fieldset>
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-semibold text-fg">Languages</legend>
            <div className="flex flex-wrap gap-2">
              {Object.entries(LANGUAGES).map(([code, label]) => {
                const langs = b.languages ?? [];
                const on = langs.includes(code as keyof typeof LANGUAGES);
                return (
                  <label key={code} className={`flex cursor-pointer items-center gap-2 rounded-full border px-3 py-1.5 text-sm ${on ? "border-accent-line bg-accent-soft text-fg" : "border-line text-muted"}`}>
                    <input
                      type="checkbox"
                      className="accent-[var(--athena-accent)]"
                      checked={on}
                      onChange={() => setB({ ...b, languages: on ? langs.filter((l) => l !== code) : [...langs, code as keyof typeof LANGUAGES] })}
                    />
                    {label}
                  </label>
                );
              })}
            </div>
          </fieldset>
        </Section>

        <Section
          icon={MessageCircleQuestion}
          title="Questions for the client"
          description={questions.length ? `${unanswered.length} of ${questions.length} still open. Answer what you know, or let AI suggest from the brand library.` : undefined}
          action={
            unanswered.length ? (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(unanswered.map((q, i) => `${i + 1}. ${q.question}`).join("\n"));
                    setCopied(true);
                  } catch {
                    setCopied(false);
                  }
                }}
              >
                {copied ? <Check aria-hidden /> : <Copy aria-hidden />} {copied ? "Copied" : `Copy ${unanswered.length} for an email`}
              </Button>
            ) : null
          }
        >
          {questions.length ? (
            <ul className="flex flex-col gap-4">
              {questions.map((q, i) => {
                const key = `q:${q.question}`;
                const mark = suggested[key];
                const value = answer(q.question);
                return (
                  <li key={i} className="flex flex-col gap-2 rounded-control border border-line bg-sunken/60 p-3">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <label htmlFor={`q-${i}`} className="min-w-0 flex-1 font-semibold text-fg">
                        {q.question}
                      </label>
                      {mark ? <Pill tone="suggested">AI suggestion</Pill> : value.trim() ? <Pill tone="answered">Answered</Pill> : <Pill tone="open">Open</Pill>}
                    </div>
                    <p className="text-xs text-muted">{q.why}</p>
                    <div className="flex gap-2">
                      <Input
                        id={`q-${i}`}
                        className={FIELD}
                        placeholder="Answer, if you know it"
                        value={value}
                        onChange={(e) => (touch(key), setB(withAnswer(b, q.question, e.target.value)))}
                      />
                      {!value.trim() ? (
                        <Button type="button" variant="ai" size="sm" className="h-11 shrink-0" disabled={suggest.isPending} onClick={() => runSuggest(q.question)} aria-label={`Suggest an answer to: ${q.question}`}>
                          <Sparkles aria-hidden /> {suggest.isPending && only === q.question ? "…" : "Suggest"}
                        </Button>
                      ) : null}
                    </div>
                    {mark ? (
                      <SuggestionNote basis={mark.basis} source={mark.source} onDismiss={() => clearSuggestion(key, () => setB(withAnswer(b, q.question, "")))} />
                    ) : null}
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="text-sm text-muted">The brief answered everything Athena looks for.</p>
          )}
        </Section>

        <div className="sticky bottom-0 z-10 -mx-1 flex flex-wrap items-center gap-3 rounded-card border border-line bg-bg/90 px-4 py-3 backdrop-blur">
          <Button type="submit" variant="primary" size="lg" disabled={confirm.isPending}>
            {confirm.isPending ? "Saving…" : c.brief ? "Save as a new version" : "Confirm the brief"}
          </Button>
          {c.brief ? (
            <Button type="button" variant="ghost" onClick={onDone}>
              Cancel
            </Button>
          ) : null}
          {pendingCount ? <span className="text-sm text-info">{pendingCount} AI suggestion{pendingCount === 1 ? "" : "s"} to check</span> : null}
          {confirm.error ? <ErrorHelp title="Not confirmed" message={confirm.error.message} where="confirming the brief" /> : null}
        </div>
      </div>

      <aside className="flex flex-col gap-4 lg:sticky lg:top-4">
        <Section icon={Sparkles} title="AI help" description="Fill open questions and empty fields from the brand library and the brief. You check each one; nothing is saved until you confirm.">
          <Button type="button" variant="ai" disabled={suggest.isPending} onClick={() => runSuggest(null)}>
            <Sparkles aria-hidden /> {suggest.isPending && !only ? "Suggesting…" : "Suggest answers with AI"}
          </Button>
          <AiProgress action={suggest} what="Suggesting answers" />
          {suggest.error ? <ResultBox ok={false} title="Could not suggest" note={suggest.error.message} /> : null}
          {suggest.isSuccess && !only ? (
            <p role="status" className="text-sm text-info">
              {pendingCount ? `${pendingCount} suggestion${pendingCount === 1 ? "" : "s"} filled in, marked in blue.` : "Nothing more to suggest from what Athena knows."}
            </p>
          ) : null}
        </Section>
        <SidePanels c={c} />
      </aside>
    </form>
  );
}

type FieldProps = {
  b: Brief;
  setB: (b: Brief) => void;
  edited: Set<string>;
  touch: (k: string) => void;
  suggested: Record<string, Suggestion>;
  clear: (key: string, undo: () => void) => void;
};

function SingleField({ k, b, setB, edited, touch, suggested, clear }: FieldProps & { k: Single }) {
  const item = b[k];
  const mark = suggested[k];
  return (
    <Field id={`f-${k}`} label={SINGLE_LABEL[k]} help={SINGLE_HELP[k]}>
      <textarea
        id={`f-${k}`}
        rows={2}
        className={AREA}
        placeholder="Not in the brief yet"
        value={item?.value ?? ""}
        onChange={(e) => {
          touch(k);
          const v = e.target.value;
          setB({ ...b, [k]: v ? { ...(item ?? blank()), value: v, sources: [], verified: true } : null });
        }}
      />
      {mark ? <SuggestionNote basis={mark.basis} source={mark.source} onDismiss={() => clear(k, () => setB({ ...b, [k]: null }))} /> : item ? <Sources item={item} edited={edited.has(k)} /> : null}
    </Field>
  );
}

function ListField({ k, label, add, b, setB, edited, touch, suggested, clear }: FieldProps & { k: Many; label: string; add: string }) {
  const items = b[k] ?? [];
  const set = (next: Sourced[]) => setB({ ...b, [k]: next });
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1 text-sm font-semibold text-fg">{label}</legend>
      {items.map((it, i) => {
        const key = `${k}.${i}`;
        return (
          <div key={i} className="flex flex-col gap-1">
            <div className="flex gap-2">
              <Input
                className={FIELD}
                aria-label={`${label} ${i + 1}`}
                value={it.value}
                onChange={(e) => (touch(key), set(items.map((x, j) => (j === i ? { ...x, value: e.target.value, sources: [], verified: true } : x))))}
              />
              <Button type="button" variant="ghost" size="sm" className="h-11" aria-label={`Remove ${label.toLowerCase()} ${i + 1}`} onClick={() => set(items.filter((_, j) => j !== i))}>
                <X aria-hidden />
              </Button>
            </div>
            {suggested[key] ? (
              <SuggestionNote basis={suggested[key].basis} source={suggested[key].source} onDismiss={() => clear(key, () => set(items.filter((_, j) => j !== i)))} />
            ) : (
              <Sources item={it} edited={edited.has(key)} />
            )}
          </div>
        );
      })}
      <Button type="button" variant="ghost" size="sm" className="w-fit" onClick={() => (touch(`${k}.${items.length}`), set([...items, blank()]))}>
        <Plus aria-hidden /> {add}
      </Button>
    </fieldset>
  );
}

function SidePanels({ c }: { c: CampaignDetail }) {
  const [pasting, setPasting] = useState(false);
  return (
    <>
      <Section icon={Images} title="Photos and videos" description="Products to promote and references for the look, used to make the posts.">
        <CampaignAssetsPanel campaignId={c.id} clientId={c.client_id} assets={c.assets ?? []} />
      </Section>
      <Section
        icon={Paperclip}
        title="What the client sent"
        action={
          <Button type="button" variant="ghost" size="sm" onClick={() => setPasting(!pasting)} aria-expanded={pasting}>
            {pasting ? "Close" : "Add pasted text"}
          </Button>
        }
      >
        {pasting ? <PastedTextBox clientId={c.client_id} onSaved={() => setPasting(false)} /> : null}
        {c.files.length ? (
          <ul className="flex flex-col gap-1 text-sm">
            {c.files.map((f) => (
              <li key={f.id} className="flex items-start gap-2">
                <Paperclip aria-hidden className="mt-0.5 size-4 shrink-0 text-muted" />
                <span>
                  <span className="font-medium">{f.filename}</span> <span className="text-muted">({f.refs.join(", ")})</span>
                </span>
              </li>
            ))}
          </ul>
        ) : null}
        {c.brief_text ? (
          <details className="text-sm">
            <summary className="cursor-pointer font-medium text-fg">The brief text</summary>
            <p className="mt-2 whitespace-pre-wrap text-muted">{c.brief_text}</p>
          </details>
        ) : null}
        {pasting ? null : <p className="text-xs text-muted">Pasted text is kept as a file of the client. Add it to a new reading of the brief to use it.</p>}
      </Section>
    </>
  );
}

function ConfirmedBrief({ c, onEdit }: { c: CampaignDetail; onEdit: () => void }) {
  const b = c.brief!;
  useAssistantPage({ clientId: c.client_id, campaignId: c.id });
  const rows: [string, string][] = [
    ...(["objective", "audience", "offer", "budget", "tone"] as Single[]).flatMap((key): [string, string][] => (b[key] ? [[SINGLE_LABEL[key], b[key]!.value]] : [])),
    ...([["key_messages", "Key messages"], ["mandatory", "Must include"], ["avoid", "Avoid"]] as [Many, string][]).flatMap(([key, label]): [string, string][] =>
      (b[key] ?? []).length ? [[label, (b[key] ?? []).map((x) => x.value).join("; ")]] : [],
    ),
    ...((b.dates ?? []).length ? [["Dates", (b.dates ?? []).map((d) => `${d.label}: ${d.date}`).join("; ")] as [string, string]] : []),
    ...((b.channels ?? []).length ? [["Channels", (b.channels ?? []).map((x) => CHANNELS[x.channel] + (x.detail ? ` (${x.detail})` : "")).join("; ")] as [string, string]] : []),
    ...((b.languages ?? []).length ? [["Languages", (b.languages ?? []).map((l) => LANGUAGES[l]).join(", ")] as [string, string]] : []),
  ];
  const answers = b.answers ?? [];
  const open = (b.open_questions ?? []).filter((q) => !answers.some((a) => a.question === q.question));
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
      <div className="flex flex-col gap-4">
        <Section icon={Target} title={`Brief, version ${c.brief_version}`} action={<Button variant="secondary" size="sm" onClick={onEdit}>Edit the brief</Button>}>
          <dl className="flex flex-col">
            {rows.map(([k, v], i) => (
              <div key={i} className="grid gap-1 border-t border-line py-3 first:border-t-0 first:pt-0 sm:grid-cols-[11rem_minmax(0,1fr)]">
                <dt className="text-sm font-semibold text-accent">{k}</dt>
                <dd className="break-words text-fg">{v}</dd>
              </div>
            ))}
          </dl>
        </Section>
        {answers.length || open.length ? (
          <Section icon={MessageCircleQuestion} title="Questions and answers">
            <ul className="flex flex-col gap-3">
              {answers.map((a, i) => (
                <li key={i} className="flex flex-col gap-1">
                  <span className="flex items-center gap-2 text-sm font-semibold text-fg">
                    {a.question} <Pill tone="answered">Answered</Pill>
                  </span>
                  <span className="text-muted">{a.answer}</span>
                </li>
              ))}
              {open.map((q, i) => (
                <li key={`o${i}`} className="flex items-center gap-2 text-sm font-semibold text-fg">
                  {q.question} <Pill tone="open">Open</Pill>
                </li>
              ))}
            </ul>
          </Section>
        ) : null}
        {c.plan && c.plan.state !== "cancelled" ? null : <p className="text-sm text-muted">Next: plan the campaign below.</p>}
      </div>
      <aside className="flex flex-col gap-4 lg:sticky lg:top-4">
        <SidePanels c={c} />
      </aside>
    </div>
  );
}

const DEPTH = { gate_2: "finished posts (Gate 2)", gate_1_and_2: "the plan and finished posts", none: "nothing, the team approves" } as const;

/** ADR-0042: what the client reviews for this campaign; the client's setting unless chosen here. */
function CampaignReview({ c }: { c: CampaignDetail }) {
  const client = useClient(c.client_id);
  const save = useCampaignReview(c.id);
  const fallback = client.data?.client_review ?? "gate_2";
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor="campaign-review" className="text-sm text-muted">
        The client reviews
      </label>
      <select
        id="campaign-review"
        className="h-11 w-full min-w-0 max-w-sm rounded-control border border-line-strong bg-sunken px-3 text-base text-fg"
        value={c.review_override ?? ""}
        disabled={save.isPending}
        onChange={(e) => save.mutate((e.target.value || null) as "none" | "gate_2" | "gate_1_and_2" | null)}
      >
        <option value="">As for the client: {DEPTH[fallback]}</option>
        <option value="gate_2">For this campaign: {DEPTH.gate_2}</option>
        <option value="gate_1_and_2">For this campaign: {DEPTH.gate_1_and_2}</option>
        <option value="none">For this campaign: {DEPTH.none}</option>
      </select>
      {save.error ? <ResultBox ok={false} title="Could not change it" note={save.error.message} /> : null}
    </div>
  );
}

function DeleteCampaign({ c }: { c: CampaignDetail }) {
  const del = useDeleteCampaign();
  const router = useRouter();
  const [asking, setAsking] = useState(false);
  if (!asking)
    return (
      <Button variant="ghost" size="sm" onClick={() => setAsking(true)}>
        <Trash2 aria-hidden /> Delete
      </Button>
    );
  return (
    <div role="alertdialog" aria-label="Delete this campaign?" className="flex flex-wrap items-center gap-2 rounded-control border border-bad/40 bg-bad/10 px-3 py-2 text-sm">
      <span>Delete “{c.name}”? You can restore it from the client page.</span>
      <Button size="sm" variant="secondary" disabled={del.isPending} onClick={() => del.mutate(c.id, { onSuccess: () => router.push(`/clients/view/?id=${c.client_id}`) })}>
        Yes, delete it
      </Button>
      <Button size="sm" variant="ghost" onClick={() => setAsking(false)}>
        Keep it
      </Button>
    </div>
  );
}

function CampaignView() {
  const id = useSearchParams().get("id");
  const campaign = useCampaign(id);
  const [editing, setEditing] = useState(false);
  if (!id) return <ResultBox ok={false} title="Could not do that" note="No campaign was chosen." />;
  if (campaign.isError) return <ResultBox ok={false} title="Could not do that" note={campaign.error.message} />;
  if (!campaign.data) return <PageLoading label="Opening the campaign" />;
  const c = campaign.data;
  return (
    <>
      <Link href={`/clients/view/?id=${c.client_id}`} className="flex w-fit items-center gap-1 text-sm text-muted hover:text-fg">
        <ArrowLeft aria-hidden className="size-4" /> {c.client_name}
      </Link>
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-col gap-2">
          <h1 className="display text-4xl sm:text-5xl">{c.name}</h1>
          <p className="flex flex-wrap items-center gap-2 text-sm text-muted">
            {c.status === "briefed" ? <Pill tone="answered">Brief confirmed</Pill> : <Pill tone="open">Brief to check</Pill>}
            started by {c.created_by}
            {c.waiting_on ? (
              <Pill tone="open">
                {c.waiting_stage === "client" ? "Chasing the client: " : "Waiting for "}
                {c.waiting_on}
              </Pill>
            ) : null}
          </p>
          {c.status === "briefed" ? <CampaignReview c={c} /> : null}
        </div>
        <DeleteCampaign c={c} />
      </header>
      {c.status === "briefed" && !editing ? (
        <>
          <PlanProgress c={c} />
          <ConfirmedBrief c={c} onEdit={() => setEditing(true)} />
          <Plan c={c} />
        </>
      ) : (
        <BriefForm key={`${c.id}-${c.brief_version ?? 0}`} c={c} onDone={() => setEditing(false)} />
      )}
    </>
  );
}

export default function CampaignPage() {
  return (
    <AppShell>
      {() => (
        <Suspense fallback={<PageLoading label="Opening the campaign" />}>
          <CampaignView />
        </Suspense>
      )}
    </AppShell>
  );
}
