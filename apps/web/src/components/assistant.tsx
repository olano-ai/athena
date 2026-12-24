"use client";

import {
  type AssistantAttachment,
  type AssistantAutonomy,
  type AssistantMessage,
  type AssistantMode,
  type AssistantOutcome,
  type StudioJob,
  type AssistantProposal,
  type PageContext,
  useApi,
  useAssistantChat,
  useAssistantThread,
  useAssistantThreadActions,
  useRecordAssistantOutcome,
} from "@athena/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, Check, ChevronRight, Copy, History, LoaderCircle, Pencil, Repeat, RotateCcw, Search, Sparkles, SquarePen, TriangleAlert, X } from "lucide-react";
import Link from "next/link";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

import { AttachmentList } from "@/components/assistant/attachments";
import { Composer, type ComposerHandle } from "@/components/assistant/composer";
import { ThreadBar, ThreadList } from "@/components/assistant/threads";
import { CompetitorsRunCard } from "@/components/competitors";
import { BrandBuildProgress, CampaignRunCard, PostRunCard } from "@/components/run-steps";
import { Markdown } from "@/components/assistant/markdown";
import { Button } from "@/components/ui/button";

/** What the open page tells the assistant: ids, the form's values, and how to apply a fill. */
export type PageHandle = {
  clientId?: string | null;
  campaignId?: string | null;
  form?: Record<string, unknown> | null;
  onFillForm?: (patch: Record<string, unknown>) => void;
};

type Ctx = {
  open: boolean;
  setOpen: (v: boolean) => void;
  page: PageHandle;
  setPage: (p: PageHandle) => void;
  /** Open the panel and send this message, e.g. "Ask Athena" on an error. */
  ask: (message: string) => void;
  pending: string | null;
  clearPending: () => void;
  /** False outside the app shell (e.g. sign-in), where there is no panel to open. */
  available: boolean;
};
const AssistantContext = createContext<Ctx>({
  open: false,
  setOpen: () => {},
  page: {},
  setPage: () => {},
  ask: () => {},
  pending: null,
  clearPending: () => {},
  available: false,
});

const OPEN_KEY = "athena.assistant.open";
// The conversation the panel had open, so a reload or another page reopens it (ADR-0066).
const THREAD_KEY = "athena.assistant.thread";

function savedThread(): string | null {
  try {
    return window.sessionStorage.getItem(THREAD_KEY);
  } catch {
    return null;
  }
}

export function AssistantProvider({ children }: { children: ReactNode }) {
  // Each page mounts its own shell, so the panel's open state is kept for the tab: moving to another
  // page (by a link, or after the assistant made something) leaves it open.
  const [open, setOpenState] = useState(() => {
    try {
      return typeof window !== "undefined" && window.sessionStorage.getItem(OPEN_KEY) === "1";
    } catch {
      return false;
    }
  });
  const setOpen = useCallback((v: boolean) => {
    setOpenState(v);
    try {
      window.sessionStorage.setItem(OPEN_KEY, v ? "1" : "0");
    } catch {
      // Storage can be refused; the panel still opens and closes for this page.
    }
  }, []);
  const [page, setPage] = useState<PageHandle>({});
  const [pending, setPending] = useState<string | null>(null);
  const ask = useCallback(
    (message: string) => {
      setPending(message);
      setOpen(true);
    },
    [setOpen],
  );
  const clearPending = useCallback(() => setPending(null), []);
  const value = useMemo(
    () => ({ open, setOpen, page, setPage, ask, pending, clearPending, available: true }),
    [open, setOpen, page, ask, pending, clearPending],
  );
  return <AssistantContext.Provider value={value}>{children}</AssistantContext.Provider>;
}

export function useAssistant() {
  return useContext(AssistantContext);
}

/** Pages call this so the assistant knows what is on screen. Re-register when the form changes. */
export function useAssistantPage(handle: PageHandle) {
  const { setPage } = useContext(AssistantContext);
  const json = JSON.stringify({ c: handle.clientId, k: handle.campaignId, f: handle.form });
  const fill = handle.onFillForm;
  useEffect(() => {
    setPage({ clientId: handle.clientId, campaignId: handle.campaignId, form: handle.form, onFillForm: fill });
    return () => setPage({});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [json, fill, setPage]);
}

export function AssistantButton({ className = "" }: { className?: string }) {
  const { open, setOpen } = useAssistant();
  return (
    <Button variant="secondary" size="sm" aria-expanded={open} aria-controls="assistant-drawer" className={className} onClick={() => setOpen(!open)}>
      <Sparkles aria-hidden /> Assistant
    </Button>
  );
}

/** ADR-0079: what to call a secret field the card asks the person to type. */
const SECRET_LABEL: Record<string, string> = { value: "Key (as the provider gives it)", token: "Page access token" };
/** Response fields that hold a secret shown once (a new API key, a webhook signing secret). */
const SECRET_OUT = new Set(["key", "secret", "token", "password", "value"]);

/** A short note for the chat about what an API change returned, without anything secret. */
function callNote(method: string, path: string, data: unknown): string {
  const facts: string[] = [];
  if (data && typeof data === "object" && !Array.isArray(data)) {
    for (const [k, v] of Object.entries(data as Record<string, unknown>)) {
      if (SECRET_OUT.has(k.toLowerCase())) continue;
      if (["string", "number", "boolean"].includes(typeof v) && String(v).length <= 60) facts.push(`${k}: ${String(v)}`);
      if (facts.length >= 6) break;
    }
  }
  return `${method} ${path} done${facts.length ? ` (${facts.join(", ")})` : ""}.`.slice(0, 300);
}

const ACTION_LABEL: Record<AssistantProposal["action"], string> = {
  fill_form: "Fill the form",
  create_client: "Add a client",
  update_client: "Update the client",
  make_posts: "Make a post",
  generate_image: "Make a picture",
  generate_video: "Make a video",
  create_campaign_from_brief: "Create a campaign from a brief",
  build_brand_library: "Build the brand library",
  add_pasted_text: "Keep this text as a file",
  delete_campaign: "Delete the campaign",
  approve_posts: "Approve the posts",
  plan_campaign: "Plan the campaign",
  pick_direction: "Pick a direction",
  decide_post: "Decide on a post",
  approve_gate1: "Approve Gate 1 and make the posts",
  record_client_feedback: "Record the client's decisions",
  split_round: "Split a revision round",
  close_round: "Close a revision round",
  export_campaign: "Export the approved posts",
  edit_picture: "Edit a picture",
  set_budget: "Set a budget",
  mark_post: "Mark what happened to a post",
  reopen_post: "Change an approved post",
  localise_post: "Adapt a post into another language",
  higgsfield_call: "Run on your Higgsfield account",
  api_call: "Make this change in Athena",
  add_competitors: "Add competitors",
  read_competitors: "Read the competitors",
};

// Actions that move a campaign's run: their card shows its steps live, research to export (ADR-0067).
const RUNS_A_CAMPAIGN = new Set<string>(["plan_campaign", "pick_direction", "approve_gate1", "export_campaign"]);

type CardState = "open" | "busy" | "done" | "dismissed" | "error";
const FROM_OUTCOME: Record<AssistantOutcome["status"] | "none", CardState> = { applied: "done", dismissed: "dismissed", failed: "error", none: "open" };

/** Follows a studio video until it is ready, then reports it once. */
function VideoProgress({ jobId, onSettled }: { jobId: string; onSettled: (job: StudioJob) => void }) {
  const api = useApi();
  const [job, setJob] = useState<StudioJob | null>(null);
  const settled = useRef(onSettled);
  useEffect(() => {
    settled.current = onSettled;
  }, [onSettled]);
  useEffect(() => {
    let stop = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const look = async () => {
      try {
        const j = await api.studioJob(jobId);
        if (stop) return;
        setJob(j);
        if (j.status !== "running") {
          settled.current(j);
          return;
        }
        timer = setTimeout(look, (j.poll_seconds ?? 10) * 1000);
      } catch {
        if (!stop) timer = setTimeout(look, 15000);
      }
    };
    timer = setTimeout(look, 1000);
    return () => {
      stop = true;
      if (timer) clearTimeout(timer);
    };
  }, [api, jobId]);
  return (
    <span role="status" className="flex items-center gap-1.5 text-muted">
      <LoaderCircle aria-hidden className="size-3.5 animate-spin text-accent" />
      {job ? `Making the video with ${job.model.split("/").pop()}; it takes one to five minutes.` : "Making the video…"}
    </span>
  );
}

function ProposalCard({
  p,
  state,
  outcome,
  media,
  waitsForYou,
  onApply,
  onDismiss,
  onVideoSettled,
  revealed,
}: {
  p: AssistantProposal;
  state: CardState;
  outcome?: AssistantOutcome | null;
  media?: AssistantAttachment[];
  waitsForYou?: boolean;
  onApply: (secrets?: Record<string, string>) => void;
  onDismiss: () => void;
  onVideoSettled?: (job: StudioJob) => void;
  revealed?: string | null; // a key or signing secret the API returned once, shown only on this card
}) {
  // ADR-0079: fields that carry a key or token are typed here, straight into the request; the
  // assistant never sees them, and they are not kept anywhere after Apply.
  const ask = p.action === "api_call" && Array.isArray(p.args?.ask) ? (p.args.ask as string[]) : [];
  const [secrets, setSecrets] = useState<Record<string, string>>({});
  const missing = ask.some((f) => !(secrets[f] ?? "").trim());
  return (
    <div className="flex w-full flex-col gap-2 rounded-2xl border border-accent-line bg-sunken p-3 text-[12.5px]">
      <b className="text-fg">{ACTION_LABEL[p.action]}</b>
      <div className="text-muted">
        <Markdown text={p.summary} />
      </div>
      {p.changes?.length ? (
        <ul className="list-disc space-y-0.5 pl-4 text-fg">
          {p.changes.map((c, i) => (
            <li key={i}>
              <Markdown text={c} />
            </li>
          ))}
        </ul>
      ) : null}
      <div className="flex justify-between gap-2">
        <span className="text-muted">Cost</span>
        <span className="text-right text-fg">{p.cost_note}</span>
      </div>
      {ask.length && state !== "done" && state !== "dismissed" ? (
        <div className="flex flex-col gap-2 rounded-xl border border-border bg-surface p-2">
          <span className="text-[11.5px] text-muted">Type this here: it goes straight to Athena and is never shown to the assistant.</span>
          {ask.map((f) => (
            <label key={f} className="flex flex-col gap-1">
              <span className="text-[11.5px] font-medium text-fg">{SECRET_LABEL[f] ?? f}</span>
              <input
                type="password"
                autoComplete="off"
                aria-label={SECRET_LABEL[f] ?? f}
                className="h-9 rounded-lg border border-border bg-bg px-2 text-[13px] text-fg"
                value={secrets[f] ?? ""}
                onChange={(e) => setSecrets((s) => ({ ...s, [f]: e.target.value }))}
              />
            </label>
          ))}
        </div>
      ) : null}
      {revealed ? (
        <div className="flex flex-col gap-1 rounded-xl border border-warn bg-surface p-2">
          <span className="text-[11.5px] font-medium text-fg">Copy this now: it is shown once and not kept in the chat.</span>
          <code className="break-all text-[12px] text-fg">{revealed}</code>
        </div>
      ) : null}
      {state === "done" ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="flex items-center gap-1 text-ok">
            <Check aria-hidden className="size-4" /> {outcome?.automatic ? "Applied automatically" : "Applied"}
          </span>
          {outcome?.note ? <span className="text-muted">{outcome.note}</span> : null}
          {outcome?.href ? (
            <Link href={outcome.href} className="flex items-center gap-0.5 font-medium text-accent underline underline-offset-2">
              {outcome.label ?? "Open"} <ArrowUpRight aria-hidden className="size-3.5" />
            </Link>
          ) : null}
          {outcome?.job_id && !outcome.media_ids?.length && onVideoSettled ? <VideoProgress jobId={outcome.job_id} onSettled={onVideoSettled} /> : null}
          {media?.length ? <AttachmentList items={media} /> : null}
          {/* What the change started, live: its steps and status, one click from its page (ADR-0067). */}
          {p.action === "build_brand_library" && p.args?.client_id ? <BrandBuildProgress clientId={String(p.args.client_id)} compact /> : null}
          {RUNS_A_CAMPAIGN.has(p.action) && p.args?.campaign_id ? <CampaignRunCard campaignId={String(p.args.campaign_id)} /> : null}
          {p.action === "read_competitors" && p.args?.client_id ? <CompetitorsRunCard clientId={String(p.args.client_id)} /> : null}
          {p.action === "make_posts" && outcome?.href?.startsWith("/posts/view/?id=") ? <PostRunCard postId={outcome.href.split("id=")[1] ?? ""} /> : null}
        </div>
      ) : state === "dismissed" ? (
        <span className="text-muted">Cancelled. Nothing was changed.</span>
      ) : state === "error" ? (
        <span className="text-bad">That did not work. Try it from the page instead.</span>
      ) : (
        <div className="flex items-center gap-2">
          {waitsForYou ? <span className="text-[11.5px] text-muted">Auto mode always asks before this.</span> : null}
          <Button type="button" variant="ghost" size="sm" onClick={onDismiss} disabled={state === "busy"}>
            Cancel
          </Button>
          <span className="flex-1" />
          <Button
            type="button"
            variant="primary"
            size="sm"
            onClick={() => {
              const typed = secrets;
              setSecrets({}); // not kept once sent
              onApply(ask.length ? typed : undefined);
            }}
            disabled={state === "busy" || missing}
          >
            {state === "busy" ? "Applying…" : "Apply"}
          </Button>
        </div>
      )}
    </div>
  );
}

function when(iso: string): { short: string; full: string } {
  const d = new Date(iso);
  const today = d.toDateString() === new Date().toDateString();
  const time = d.toLocaleTimeString("en-SG", { hour: "numeric", minute: "2-digit" });
  return {
    short: today ? time : `${d.toLocaleDateString("en-SG", { day: "numeric", month: "short" })}, ${time}`,
    full: d.toLocaleString("en-SG", { dateStyle: "full", timeStyle: "short" }),
  };
}

function IconAction({ label, onClick, children, disabled }: { label: string; onClick: () => void; children: ReactNode; disabled?: boolean }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      disabled={disabled}
      className="grid size-7 place-items-center rounded-md text-muted hover:bg-raised hover:text-fg focus-visible:text-fg disabled:opacity-40"
    >
      {children}
    </button>
  );
}

function CopyAction({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <IconAction
      label={copied ? "Copied" : "Copy"}
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => {
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        });
      }}
    >
      {copied ? <Check aria-hidden className="size-3.5 text-ok" /> : <Copy aria-hidden className="size-3.5" />}
    </IconAction>
  );
}

function Meta({ iso, align, children }: { iso: string; align: "start" | "end"; children?: ReactNode }) {
  const t = when(iso);
  return (
    <div className={`flex items-center gap-0.5 ${align === "end" ? "flex-row-reverse" : ""}`}>
      <time dateTime={iso} title={t.full} className="px-1 text-[11px] text-muted">
        {t.short}
      </time>
      {children}
    </div>
  );
}

function ToolTrail({ tools }: { tools: NonNullable<AssistantMessage["tools"]> }) {
  const failed = tools.filter((t) => !t.ok).length;
  const list = (
    <ul className="flex flex-col gap-0.5 pt-1" aria-label="What the assistant looked at">
      {tools.map((t, i) => (
        <li key={i} className="flex items-start gap-1.5">
          <Search aria-hidden className={`mt-0.5 size-3 shrink-0 ${t.ok ? "" : "text-bad"}`} />
          <span>
            {t.why}
            {!t.ok ? <span className="text-bad"> · {t.summary}</span> : null}
          </span>
        </li>
      ))}
    </ul>
  );
  if (tools.length === 1) return <div className="text-[11.5px] text-muted">{list}</div>;
  return (
    <details className="group text-[11.5px] text-muted">
      <summary className="flex cursor-pointer list-none items-center gap-1 hover:text-fg">
        <ChevronRight aria-hidden className="size-3 transition-transform group-open:rotate-90" />
        Looked at {tools.length} things{failed ? `, ${failed} failed` : ""}
      </summary>
      {list}
    </details>
  );
}

function EditBox({ initial, onCancel, onSave }: { initial: string; onCancel: () => void; onSave: (text: string) => void }) {
  const [text, setText] = useState(initial);
  return (
    <form
      className="flex w-full flex-col gap-2 rounded-2xl border border-accent-line bg-sunken p-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (text.trim()) onSave(text.trim());
      }}
    >
      <textarea
        aria-label="Edit your message"
        value={text}
        autoFocus
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") onCancel();
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            if (text.trim()) onSave(text.trim());
          }
        }}
        rows={Math.min(6, Math.max(2, text.split("\n").length))}
        className="resize-none bg-transparent px-1 text-[13px] leading-relaxed text-fg outline-none"
      />
      <div className="flex items-center gap-2">
        <span className="flex-1 text-[11px] text-muted">The answer, and anything after it, is replaced.</span>
        <Button type="button" variant="ghost" size="sm" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" size="sm" disabled={!text.trim()}>
          Send
        </Button>
      </div>
    </form>
  );
}

type Row = { m: AssistantMessage; pending?: boolean };

function UserMessage({
  m,
  pending,
  busy,
  unanswered,
  onEdit,
  onRetry,
}: {
  m: AssistantMessage;
  pending?: boolean;
  busy: boolean;
  unanswered: boolean;
  onEdit: (text: string) => void;
  onRetry: () => void;
}) {
  const [editing, setEditing] = useState(false);
  if (m.automatic) {
    return (
      <p className="flex items-center gap-1.5 self-center text-[11.5px] text-muted">
        <Repeat aria-hidden className="size-3" /> Auto mode carried on
      </p>
    );
  }
  if (editing) {
    return (
      <div className="w-[92%] self-end">
        <EditBox
          initial={m.text}
          onCancel={() => setEditing(false)}
          onSave={(t) => {
            setEditing(false);
            onEdit(t);
          }}
        />
      </div>
    );
  }
  return (
    <div className={`flex max-w-[92%] flex-col items-end gap-1 self-end ${pending ? "opacity-70" : ""}`}>
      <AttachmentList items={m.attachments ?? []} align="end" />
      {m.text ? <div className="whitespace-pre-wrap break-words rounded-2xl bg-accent px-3 py-2 text-[13px] font-medium leading-relaxed text-black">{m.text}</div> : null}
      {pending ? null : (
        <Meta iso={m.created_at} align="end">
          <CopyAction text={m.text} />
          <IconAction label="Edit" onClick={() => setEditing(true)} disabled={busy}>
            <Pencil aria-hidden className="size-3.5" />
          </IconAction>
        </Meta>
      )}
      {unanswered && !busy ? (
        <div className="flex items-center gap-2 text-[12px] text-bad">
          <TriangleAlert aria-hidden className="size-3.5" /> No answer.
          <Button type="button" variant="secondary" size="sm" onClick={onRetry}>
            <RotateCcw aria-hidden /> Retry
          </Button>
        </div>
      ) : null}
    </div>
  );
}

function AssistantReply({
  m,
  last,
  busy,
  onChoose,
  proposalState,
  outcome,
  autonomy,
  onVideoSettled,
  onApply,
  onDismiss,
  onRetry,
  revealed,
}: {
  m: AssistantMessage;
  last: boolean;
  busy: boolean;
  proposalState: CardState;
  outcome?: AssistantOutcome | null;
  autonomy: AssistantAutonomy;
  revealed?: string | null;
  onApply: (secrets?: Record<string, string>) => void;
  onDismiss: () => void;
  onRetry: () => void;
  onVideoSettled?: (job: StudioJob) => void;
  onChoose?: (message: string) => void;
}) {
  return (
    <div className="flex max-w-[92%] flex-col gap-1.5 self-start">
      {m.tools?.length ? <ToolTrail tools={m.tools} /> : null}
      <div className="rounded-2xl bg-raised px-3 py-2 text-[13px] leading-relaxed text-fg">
        <Markdown text={m.text} />
      </div>
      {m.proposal ? (
        <ProposalCard
          p={m.proposal}
          state={proposalState}
          outcome={outcome ?? m.outcome}
          media={m.outcome_media}
          waitsForYou={autonomy === "auto" && !m.auto_apply}
          onApply={onApply}
          onDismiss={onDismiss}
          onVideoSettled={onVideoSettled}
          revealed={revealed}
        />
      ) : null}
      {/* ADR-0073: the likely next steps as buttons; only on the latest reply, where they still apply. */}
      {last && m.choices?.length && onChoose ? (
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Suggested replies">
          {m.choices.map((c) => (
            <Button key={c.label} variant="secondary" size="sm" disabled={busy} onClick={() => onChoose(c.message)}>
              {c.label}
            </Button>
          ))}
        </div>
      ) : null}
      <Meta iso={m.created_at} align="start">
        <CopyAction text={m.text} />
        {last ? (
          <IconAction label="Retry" onClick={onRetry} disabled={busy}>
            <RotateCcw aria-hidden className="size-3.5" />
          </IconAction>
        ) : null}
      </Meta>
    </div>
  );
}

const AUTONOMY_KEY = "athena.assistant.autonomy";
const MAX_AUTO_STEPS = 5; // Auto mode carries on at most this many times per message you send

const AUTONOMY: { value: AssistantAutonomy; label: string; hint: string }[] = [
  { value: "manual", label: "Manual", hint: "Every change waits for your Apply." },
  { value: "auto", label: "Auto", hint: "Changes apply at once and it carries on; deleting, approving, client decisions, exports and budgets still ask." },
  { value: "plan", label: "Plan", hint: "Looks things up and lays out the steps with costs. Changes nothing." },
];

function savedAutonomy(): AssistantAutonomy {
  try {
    const v = window.localStorage.getItem(AUTONOMY_KEY);
    return v === "auto" || v === "plan" ? v : "manual";
  } catch {
    return "manual";
  }
}

/** Manual, Auto or Plan (ADR-0056): how the assistant's changes are made. */
function AutonomySwitch({ value, onChange, disabled }: { value: AssistantAutonomy; onChange: (v: AssistantAutonomy) => void; disabled: boolean }) {
  const current = AUTONOMY.find((o) => o.value === value) ?? AUTONOMY[0]!;
  return (
    <div className="flex items-center gap-2">
      <div role="radiogroup" aria-label="How changes are made" className="flex shrink-0 rounded-control border border-line bg-sunken p-0.5 text-[11.5px]">
        {AUTONOMY.map((o) => (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={value === o.value}
            title={o.hint}
            disabled={disabled}
            onClick={() => onChange(o.value)}
            className={`min-h-7 rounded-control px-2 font-medium transition-colors ${value === o.value ? "bg-raised text-fg" : "text-muted hover:text-fg"}`}
          >
            {o.label}
          </button>
        ))}
      </div>
      <span className="min-w-0 truncate text-[11px] text-muted" title={current.hint}>
        {current.hint}
      </span>
    </div>
  );
}

const MODE_KEY = "athena.assistant.mode";

function savedMode(): AssistantMode {
  try {
    return window.localStorage.getItem(MODE_KEY) === "fast" ? "fast" : "thorough";
  } catch {
    return "thorough";
  }
}

/** Fast or Thorough (ADR-0055): which row of Settings, Models answers, with its model and reasoning level. */
function ModeSwitch({ mode, onChange, disabled }: { mode: AssistantMode; onChange: (m: AssistantMode) => void; disabled: boolean }) {
  const options: { value: AssistantMode; label: string; hint: string }[] = [
    { value: "fast", label: "Fast", hint: "Quick questions and look-ups, on the cheaper model" },
    { value: "thorough", label: "Thorough", hint: "Harder questions and changes, with more reasoning" },
  ];
  return (
    <div role="radiogroup" aria-label="How the assistant answers" className="flex rounded-control border border-line bg-sunken p-0.5 text-[12px]">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={mode === o.value}
          title={`${o.hint}. The models are chosen in Settings, Models.`}
          disabled={disabled}
          onClick={() => onChange(o.value)}
          className={`min-h-8 rounded-control px-2.5 font-medium transition-colors ${mode === o.value ? "bg-accent text-black" : "text-muted hover:text-fg"}`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function AssistantDrawer() {
  const { open, setOpen, page, pending, clearPending } = useAssistant();
  const api = useApi();
  const qc = useQueryClient();
  const clientId = page.clientId ?? null;
  const [lastThread] = useState(() => (typeof window === "undefined" ? null : savedThread()));
  const thread = useAssistantThread(clientId, open, lastThread);
  const chat = useAssistantChat(clientId);
  const { start } = useAssistantThreadActions(clientId);
  const [listing, setListing] = useState(false);
  const threadId = thread.data?.id;
  useEffect(() => {
    if (!threadId) return;
    try {
      window.sessionStorage.setItem(THREAD_KEY, threadId);
    } catch {
      // Private windows can refuse storage; the latest conversation opens instead.
    }
  }, [threadId]);
  // The drawer renders nothing until opened, so reading storage at first render cannot mismatch the export.
  const [mode, setModeState] = useState<AssistantMode>(() => (typeof window === "undefined" ? "thorough" : savedMode()));
  const setMode = (m: AssistantMode) => {
    setModeState(m);
    try {
      window.localStorage.setItem(MODE_KEY, m);
    } catch {
      // Private windows can refuse storage; the switch still works for this visit.
    }
  };
  const [autonomy, setAutonomyState] = useState<AssistantAutonomy>(() => (typeof window === "undefined" ? "manual" : savedAutonomy()));
  const setAutonomy = (v: AssistantAutonomy) => {
    setAutonomyState(v);
    try {
      window.localStorage.setItem(AUTONOMY_KEY, v);
    } catch {
      // As above: the choice still holds for this visit.
    }
  };
  const [states, setStates] = useState<Record<string, "busy" | "done" | "dismissed" | "error">>({});
  const [outcomes, setOutcomes] = useState<Record<string, AssistantOutcome>>({});
  const [dragging, setDragging] = useState(false);
  const composer = useRef<ComposerHandle>(null);
  const end = useRef<HTMLDivElement>(null);
  const messages = useMemo(() => thread.data?.messages ?? [], [thread.data]);

  // A send cut off by the phone (another app, a weak signal) usually still finishes on the server,
  // which keeps the question and writes the answer. Look for it every few seconds, up to three
  // minutes, instead of showing an error; Retry stays on the message if it never comes.
  const [gaveUpOn, setGaveUpOn] = useState<string | null>(null);
  const cutOff = chat.error instanceof TypeError ? chat.variables?.message : undefined;
  const recovering = cutOff !== undefined && gaveUpOn !== cutOff;
  useEffect(() => {
    if (!cutOff) return;
    let tries = 0;
    const look = setInterval(async () => {
      tries += 1;
      await qc.refetchQueries({ queryKey: ["assistant"], exact: true });
      const now = qc.getQueryData<{ messages: AssistantMessage[] }>(["assistant"])?.messages ?? [];
      const last = now.at(-1);
      const asked = now.at(-2);
      if (last?.role === "assistant" && asked?.role === "user" && asked.text === cutOff) {
        clearInterval(look);
        chat.reset();
      } else if (tries >= 45) {
        clearInterval(look);
        setGaveUpOn(cutOff);
      }
    }, 4000);
    return () => clearInterval(look);
    // chat.reset is stable for the mutation; the effect follows the cut-off message only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cutOff, qc]);

  const context = useCallback(
    (): PageContext => ({
      path: typeof window === "undefined" ? "/" : window.location.pathname + window.location.search,
      client_id: page.clientId ?? null,
      campaign_id: page.campaignId ?? null,
      form: page.form ?? null,
      selection: typeof window === "undefined" ? null : window.getSelection()?.toString().slice(0, 2000) || null,
    }),
    [page],
  );


  // While a message is on its way, show it at once (and hide what a retry or edit replaces).
  const rows: Row[] = useMemo(() => {
    const v = chat.isPending ? chat.variables : undefined;
    if (!v) return messages.map((m) => ({ m }));
    const cut = v.replaceFrom ? messages.findIndex((m) => m.id === v.replaceFrom) : -1;
    const kept = cut >= 0 ? messages.slice(0, cut) : messages;
    const echo: AssistantMessage = {
      id: "pending",
      role: "user",
      text: v.message,
      tools: [],
      proposal: null,
      attachments: v.attachments ?? [],
      automatic: v.automatic ?? false,
      auto_apply: false,
      cost_usd: 0,
      created_at: "",
    };
    return [...kept.map((m) => ({ m })), { m: echo, pending: true }];
  }, [messages, chat.isPending, chat.variables]);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [rows.length, chat.isPending, open]);

  const saveOutcome = useRecordAssistantOutcome();
  // A key or secret an API change returned once (ADR-0079): in memory for its card only, never recorded.
  const [revealed, setRevealed] = useState<Record<string, string>>({});
  const record = (id: string, outcome: AssistantOutcome) => {
    setOutcomes((o) => ({ ...o, [id]: outcome }));
    // Kept on the server (and in the cached conversation) so the card shows what happened on the next
    // page and after a reload; a failure here is harmless.
    saveOutcome.mutate({ id, outcome });
  };

  /** Run a proposal through the same API the screens use. Stays in the panel: the card links onwards. */
  const apply = async (id: string, p: AssistantProposal, automatic = false, secrets?: Record<string, string>): Promise<AssistantOutcome | null> => {
    setStates((s) => ({ ...s, [id]: "busy" }));
    const a = p.args as Record<string, string | undefined>;
    const raw = (p.args ?? {}) as Record<string, unknown>;
    const s = (k: string) => a[k] ?? "";
    let done: { note?: string; href?: string; label?: string; mediaIds?: string[]; jobId?: string } = {};
    try {
      switch (p.action) {
        case "fill_form":
          page.onFillForm?.((((p.args ?? {}) as Record<string, unknown>).patch as Record<string, unknown>) ?? {});
          break;
        case "create_client": {
          const site = s("website_url").trim();
          const c = await api.createClient({
            name: s("name").trim(),
            website_url: site ? (/^https?:\/\//.test(site) ? site : `https://${site}`) : null,
            instagram: a.instagram ?? null,
            facebook: a.facebook ?? null,
            notes: a.notes ?? null,
            round_allowance: 2,
            round_outcome: "billable",
            client_review: "gate_2",
            // Auto mode (ADR-0034) starts off, as on the Add a client form.
            auto_gate1: false,
            auto_gate1_hours: 24,
            auto_gate2: false,
            auto_regenerate: false,
          });
          done = { note: `Added ${c.name} (client id ${c.id}).`, href: `/clients/view/?id=${c.id}`, label: `Open ${c.name}` };
          break;
        }
        case "update_client": {
          const rest = Object.fromEntries(Object.entries(a).filter(([k]) => k !== "client_id"));
          await api.updateClient(s("client_id"), rest as Parameters<typeof api.updateClient>[1]);
          break;
        }
        case "make_posts": {
          // Templates come from the client's layout kit (ADR-0040).
          const family = s("family") || (await api.layouts(s("client_id")))[0]?.name || "bottom-scrim";
          const source = s("source") === "photo" ? "photo" : "generate";
          const ratios = (Array.isArray(raw.ratios) && raw.ratios.length ? raw.ratios : ["4:5"]) as Parameters<typeof api.createPosts>[1]["ratios"];
          const posts = await api.createPosts(s("client_id"), {
            source,
            file_id: source === "photo" ? s("file_id") : null,
            ratios,
            language: "en",
            family,
            text: { headline: s("headline") || "New post", subline: a.subline ?? null, cta: a.cta ?? null },
            idea: source === "generate" ? s("idea") : "",
            purpose: s("purpose") === "final" ? "final" : "draft",
            // The client's own product photos as references, so generated pictures copy the real product.
            product_file_ids: (Array.isArray(raw.reference_file_ids) ? raw.reference_file_ids : []).map(String).slice(0, 3),
            funding_source: "agency", // the assistant never spends a personal plan: that choice is made on the page
            confirm_plan_spend: false,
            preset_use: "",
            frames: [],
          });
          done = { note: `Started the post set (id ${posts.id}); pictures arrive in a minute or two.`, href: `/posts/view/?id=${posts.id}`, label: "Open the posts" };
          break;
        }
        case "api_call": {
          // ADR-0079: checked on the server against the API list; secret fields come from the card only.
          const method = s("method") as "POST" | "PUT" | "PATCH" | "DELETE";
          const body = { ...((raw.body as Record<string, unknown> | undefined) ?? {}), ...(secrets ?? {}) };
          const data = await api.call(method, s("path"), method === "DELETE" && !Object.keys(body).length ? undefined : body);
          if (data && typeof data === "object" && !Array.isArray(data)) {
            const once = Object.entries(data as Record<string, unknown>).find(([k, v]) => SECRET_OUT.has(k.toLowerCase()) && typeof v === "string" && v.length > 8);
            if (once) setRevealed((r) => ({ ...r, [id]: String(once[1]) }));
          }
          done = { note: callNote(method, s("path"), data) };
          break;
        }
        case "higgsfield_call": {
          // ADR-0074: the person's own Higgsfield plan pays; the card showed that before Apply.
          const out = await api.callHiggsfield({ tool: s("tool"), arguments: (raw.arguments as Record<string, unknown>) ?? {} });
          if (out.is_error) throw new Error(out.text || "Higgsfield reported an error.");
          const first = out.links[0];
          done = { note: `Higgsfield: ${out.text.slice(0, 300) || "done"}`, href: first, label: first ? "Open the result" : undefined };
          break;
        }
        case "generate_image": {
          const job = await api.studioImage({
            prompt: s("prompt"),
            ratio: (["1:1", "4:5", "9:16", "16:9"].includes(s("ratio")) ? s("ratio") : "4:5") as "1:1" | "4:5" | "9:16" | "16:9",
            quality: s("quality") === "final" ? "final" : "draft",
            reference_ids: (Array.isArray(raw.reference_ids) ? raw.reference_ids : []).map(String).slice(0, 5),
            client_id: a.client_id || null,
            campaign_id: a.campaign_id || null,
          });
          const pic = job.result?.id;
          done = { note: `Made a picture for ${job.attributed_to} (US$${job.cost_usd.toFixed(3)}; picture id ${pic}).`, mediaIds: pic ? [pic] : [] };
          break;
        }
        case "generate_video": {
          const job = await api.studioVideo({
            image_id: s("image_id"),
            prompt: s("prompt"),
            duration: Number(raw.duration ?? 5) || 5,
            quality: s("quality") === "final" ? "final" : "draft",
            sound: raw.sound === true,
            client_id: a.client_id || null,
            campaign_id: a.campaign_id || null,
          });
          done = { note: `Making a video for ${job.attributed_to} (US$${job.estimate_usd.toFixed(2)}, Higgsfield's price).`, jobId: job.id };
          break;
        }
        case "create_campaign_from_brief": {
          const c = await api.campaignFromBrief(s("client_id"), { text: s("text"), name: a.name ?? null, file_ids: [], asset_ids: [] });
          done = { note: `Created the campaign ${c.name} (id ${c.id}).`, href: `/campaigns/view/?id=${c.id}`, label: "Open the campaign" };
          break;
        }
        case "add_competitors": {
          // ADR-0072: added to the list already there, by name; links and notes are merged.
          const cid = s("client_id");
          const now = await api.competitors(cid);
          const list = [...(now.competitors.competitors ?? [])];
          const asked = (Array.isArray(raw.competitors) ? raw.competitors : []) as { name?: string; links?: unknown[]; note?: string }[];
          for (const c of asked) {
            const name = String(c.name ?? "").trim();
            if (!name) continue;
            const urls = (Array.isArray(c.links) ? c.links : []).map((l) => (typeof l === "string" ? l : String((l as { url?: string }).url ?? ""))).filter((u) => u.length >= 3);
            const links = urls.map((url) => ({ platform: "other" as const, url, label: "", note: "" }));
            const notes = c.note ? [{ text: String(c.note), by: "", at: "" }] : [];
            const same = list.findIndex((x) => x.name.toLowerCase() === name.toLowerCase());
            if (same >= 0) {
              const x = list[same]!;
              list[same] = { ...x, links: [...(x.links ?? []), ...links].slice(0, 8), observations: [...(x.observations ?? []), ...notes] };
            } else list.push({ name, handle: "", links, observations: notes });
          }
          await api.saveCompetitors(cid, { competitors: list.slice(0, 10).map((x) => ({ ...x, handle: x.handle ?? "" })) });
          done = { note: `The client now has ${Math.min(list.length, 10)} competitor(s).`, href: `/clients/view/?id=${cid}`, label: "Open the client" };
          break;
        }
        case "read_competitors":
          await api.collectCompetitors(s("client_id"));
          done = { note: "Reading started; the steps show below as they run.", href: `/clients/view/?id=${s("client_id")}`, label: "Open the client" };
          break;
        case "build_brand_library":
          await api.buildBrandLibrary(s("client_id"));
          done = { note: "Building started; the steps show below as they run.", href: `/clients/brand/?id=${s("client_id")}`, label: "Open the brand library" };
          break;
        case "add_pasted_text":
          await api.addPastedText(s("client_id"), { title: s("title") || "Pasted text", text: s("text"), purpose: "brief" });
          break;
        case "delete_campaign":
          await api.deleteCampaign(s("campaign_id"));
          break;
        case "approve_posts":
          await api.approvePosts(s("post_set_id"));
          break;
        case "plan_campaign":
          await api.planCampaign(s("campaign_id"), { start: a.start || null, end: a.end || null, cadence: {}, research: raw.research === true });
          done = { note: "Planning started; the steps show below as they run.", href: `/campaigns/view/?id=${s("campaign_id")}`, label: "Open the campaign" };
          break;
        case "pick_direction":
          await api.pickStrategy(s("campaign_id"), {
            direction_index: Number(raw.direction_index ?? 0),
            blend_with: raw.blend_with == null ? null : Number(raw.blend_with),
            edits: s("edits"),
            own_ideas: s("own_ideas"),
          });
          break;
        case "decide_post":
          await api.decideConcept(s("campaign_id"), s("concept_id"), {
            action: s("action") as "approve" | "reject" | "request_changes",
            stage: (a.stage as "internal" | "client" | undefined) ?? "internal",
            channel: (a.channel as "email" | "document" | "meeting" | undefined) ?? "app",
            quote: s("quote"),
            comment: s("comment"),
          });
          break;
        case "approve_gate1":
          await api.approveGateOne(s("campaign_id"));
          break;
        case "record_client_feedback":
          await api.confirmFeedback(s("campaign_id"), {
            channel: (a.channel as "email" | "document" | "meeting" | undefined) ?? "email",
            items: (raw.items as { concept_id: string; decision: "approve" | "request_changes" | "reject"; quote?: string; comment?: string }[]).map((i) => ({
              concept_id: i.concept_id,
              decision: i.decision,
              quote: i.quote ?? "",
              comment: i.comment ?? "",
            })),
            round_outcome: null,
          });
          break;
        case "split_round":
          await api.splitRound(s("campaign_id"), Number(raw.number), (raw.concept_ids as string[] | undefined) ?? [], (s("outcome") || null) as "include" | "billable" | "admin" | "decline" | null);
          break;
        case "close_round":
          await api.closeRound(s("campaign_id"), Number(raw.number));
          break;
        case "export_campaign":
          await api.exportCampaign(s("campaign_id"));
          break;
        case "edit_picture": {
          const { work_item_id: itemId, ...plan } = raw as { work_item_id: string } & Record<string, unknown>;
          await api.applyEdit(String(itemId), { summary: p.summary, ...plan } as Parameters<typeof api.applyEdit>[1]);
          break;
        }
        case "set_budget":
          await api.setClientBudget(s("client_id"), s("month"), raw.amount_usd == null ? null : Number(raw.amount_usd));
          break;
        case "localise_post":
          await api.localiseConcept(s("campaign_id"), s("concept_id"), s("language") as "zh" | "ms" | "ta");
          break;
        case "reopen_post":
          await api.reopenConcept(s("campaign_id"), s("concept_id"), {
            reason: s("reason"),
            hook: s("hook") || null,
            frames: (raw.frames as { headline: string; subline?: string }[] | undefined)?.map((f) => ({ headline: f.headline, subline: f.subline ?? "" })) ?? null,
            captions: (raw.captions as Record<string, string> | undefined) ?? null,
          });
          break;
        case "mark_post":
          await api.setPostState(s("post_id"), {
            state: s("state") as "scheduled" | "published" | "failed" | "cancelled" | "ready",
            external_ref: s("external_ref") || null,
            note: s("note"),
          });
          break;
      }
      const outcome: AssistantOutcome = {
        status: "applied",
        note: done.note ?? "",
        href: done.href ?? null,
        label: done.label ?? null,
        automatic,
        media_ids: done.mediaIds ?? [],
        job_id: done.jobId ?? null,
      };
      setStates((st) => ({ ...st, [id]: "done" }));
      record(id, outcome);
      // Refresh the pages behind the panel, but not the conversation: a refetch started now could land
      // after the next reply (Auto mode's carry-on) and put the older thread back on screen.
      void qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "assistant" });
      return outcome;
    } catch (e) {
      setStates((st) => ({ ...st, [id]: "error" }));
      record(id, { status: "failed", note: (e instanceof Error ? e.message : "It did not work.").slice(0, 300), href: null, label: null, automatic, media_ids: [], job_id: null });
      return null;
    }
  };

  type Thread = NonNullable<typeof thread.data>;

  /** Auto mode: apply what may apply by itself, then tell the assistant and let it carry on (bounded). */
  const carryOn = async (t: Thread, sentIn: AssistantAutonomy) => {
    const last = t.messages.at(-1);
    if (sentIn !== "auto" || !last || last.role !== "assistant" || !last.proposal || !last.auto_apply || last.outcome) return;
    const outcome = await apply(last.id, last.proposal, true);
    if (!outcome) return;
    let steps = 0;
    for (const m of [...t.messages].reverse()) {
      if (m.role !== "user") continue;
      if (!m.automatic) break;
      steps += 1;
    }
    if (steps >= MAX_AUTO_STEPS) return;
    send(
      `Applied: ${last.proposal.summary}. ${outcome.note} Carry on with the rest of my request, or reply if it is done.`,
      [],
      null,
      true,
    );
  };

  const send = (message: string, attachments: AssistantAttachment[], replaceFrom: string | null = null, automatic = false) => {
    const sentIn = autonomy;
    chat.mutate(
      { message, context: context(), mode, autonomy: sentIn, automatic, fileIds: attachments.map((a) => a.id), replaceFrom, attachments, threadId: threadId ?? null },
      { onSuccess: (t) => void carryOn(t, sentIn) },
    );
  };
  const resend = (m: AssistantMessage, text = m.text) => send(text, m.attachments ?? [], m.id);
  // "Ask Athena" on an error: send it once the conversation has loaded.
  const ready = open && Boolean(pending) && !chat.isPending && (thread.isFetched || thread.isError);
  useEffect(() => {
    if (!ready || !pending) return;
    const message = pending;
    clearPending();
    send(message, []);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready]);

  if (!open) return null;
  const lastAssistant = [...rows].reverse().find((r) => r.m.role === "assistant" && !r.pending)?.m.id;
  const lastRow = rows.at(-1);
  return (
    <aside
      id="assistant-drawer"
      role="dialog"
      aria-label="Assistant"
      className="fixed inset-y-0 right-0 z-40 flex w-[min(440px,100%)] flex-col border-l border-line bg-surface shadow-[-12px_0_40px_rgba(0,0,0,0.5)]"
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("Files")) {
          e.preventDefault();
          setDragging(true);
        }
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setDragging(false);
      }}
      onDrop={(e) => {
        if (!e.dataTransfer.files.length) return;
        e.preventDefault();
        setDragging(false);
        composer.current?.addFiles(Array.from(e.dataTransfer.files));
      }}
    >
      <header className="flex items-center gap-2 border-b border-line px-3.5 py-3">
        <Sparkles aria-hidden className="size-4 shrink-0 text-accent" />
        <b className="flex-1">Assistant</b>
        <ModeSwitch mode={mode} onChange={setMode} disabled={chat.isPending} />
        <Button type="button" variant="ghost" size="sm" aria-label="Conversations" aria-expanded={listing} onClick={() => setListing(!listing)} disabled={chat.isPending}>
          <History aria-hidden />
        </Button>
        <Button type="button" variant="ghost" size="sm" aria-label="New chat" onClick={() => start.mutate(undefined, { onSuccess: () => setListing(false) })} disabled={!messages.length || chat.isPending || start.isPending}>
          <SquarePen aria-hidden />
        </Button>
        <Button type="button" variant="ghost" size="sm" aria-label="Close the assistant" onClick={() => setOpen(false)}>
          <X aria-hidden />
        </Button>
      </header>
      <ThreadBar thread={thread.data} clientId={clientId} disabled={chat.isPending} />
      <div className="relative flex min-h-0 flex-1 flex-col">
      {listing ? <ThreadList clientId={clientId} currentId={threadId} onClose={() => setListing(false)} /> : null}
      <div className="relative flex flex-1 flex-col gap-4 overflow-y-auto p-3.5" aria-live="polite" aria-busy={chat.isPending}>
        {rows.length === 0 ? (
          <div className="rounded-2xl bg-raised px-3 py-2 text-[13px] leading-relaxed text-fg">
            I can see {page.campaignId ? "this campaign" : page.clientId ? "this client" : "the console"}. Ask me to fill in a brief, add a client, make a post picture, check a
            competitor&apos;s site or Instagram, or explain what needs you. Attach files or speak your message. In Manual mode changes wait on a card for
            your Apply; Auto applies them and carries on; Plan only lays out the steps.
          </div>
        ) : null}
        {rows.map(({ m, pending }) =>
          m.role === "user" ? (
            <UserMessage
              key={m.id}
              m={m}
              pending={pending}
              busy={chat.isPending}
              unanswered={!pending && lastRow?.m.id === m.id}
              onEdit={(t) => resend(m, t)}
              onRetry={() => resend(m)}
            />
          ) : (
            <AssistantReply
              key={m.id}
              m={m}
              onChoose={(text) => send(text, [])}
              last={m.id === lastAssistant && lastRow?.m.id === m.id}
              busy={chat.isPending}
              proposalState={states[m.id] ?? FROM_OUTCOME[(outcomes[m.id] ?? m.outcome)?.status ?? "none"]}
              outcome={outcomes[m.id]}
              autonomy={autonomy}
              onVideoSettled={(job) => {
                const before = outcomes[m.id] ?? m.outcome;
                const made = job.status === "done" ? job.result?.id : undefined;
                record(m.id, {
                  status: made ? "applied" : "failed",
                  note: made
                    ? `Made a video for ${job.attributed_to} (US$${job.cost_usd.toFixed(2)}; video id ${made}).`
                    : `The video was not made: ${job.error ?? "unknown reason"}. Nothing was charged for it.`,
                  href: null,
                  label: null,
                  automatic: before?.automatic ?? false,
                  media_ids: made ? [made] : [],
                  job_id: null,
                });
              }}
              revealed={revealed[m.id] ?? null}
              onApply={(secrets) => void (m.proposal && apply(m.id, m.proposal, false, secrets))}
              onDismiss={() => {
                setStates((st) => ({ ...st, [m.id]: "dismissed" }));
                record(m.id, { status: "dismissed", note: "", href: null, label: null, automatic: false, media_ids: [], job_id: null });
              }}
              onRetry={() => {
                const i = rows.findIndex((r) => r.m.id === m.id);
                const asked = rows
                  .slice(0, i)
                  .reverse()
                  .find((r) => r.m.role === "user")?.m;
                if (asked) resend(asked);
              }}
            />
          ),
        )}
        {chat.isPending ? (
          <div role="status" className="flex items-center gap-2 self-start rounded-2xl bg-raised px-3 py-2 text-[13px] text-muted">
            <LoaderCircle aria-hidden className="size-4 animate-spin text-accent" /> Thinking…
          </div>
        ) : null}
        {chat.error && chat.error instanceof TypeError ? (
          <div role="status" className="flex items-start gap-2 self-start rounded-2xl bg-raised px-3 py-2 text-[12.5px] text-muted">
            {recovering ? <LoaderCircle aria-hidden className="mt-0.5 size-4 shrink-0 animate-spin text-accent" /> : <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-warn" />}
            <span>
              {recovering
                ? "The connection dropped while waiting (switching apps can do this). Athena keeps working on the server; the answer appears here when it is ready."
                : "No answer arrived after the connection dropped. Use Retry on your message to ask again."}
            </span>
          </div>
        ) : chat.error ? (
          <p role="alert" className="text-[12px] text-bad">
            {chat.error.message}
          </p>
        ) : null}
        <div ref={end} />
        {dragging ? (
          <div className="pointer-events-none absolute inset-2 grid place-items-center rounded-2xl border-2 border-dashed border-accent bg-surface/90 text-sm font-medium text-fg">
            Drop files to attach them
          </div>
        ) : null}
      </div>
      </div>
      <Composer
        ref={composer}
        busy={chat.isPending}
        onSend={(text, files) => send(text, files)}
        footer={<AutonomySwitch value={autonomy} onChange={setAutonomy} disabled={chat.isPending} />}
      />
    </aside>
  );
}
