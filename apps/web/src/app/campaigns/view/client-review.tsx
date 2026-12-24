"use client";

import { type CampaignDetail, type FeedbackReading, type FileInfo, type PlanView, useCloseRound, useConfirmFeedback, useDecideConcept, useReadFeedback, useSplitRound, useUploadFile } from "@athena/api-client";
import { FileText, MessagesSquare, Paperclip, Repeat, Sparkles, X } from "lucide-react";
import { useState } from "react";

import { AiProgress } from "@/components/ai-progress";
import { AREA, FIELD, Field, Pill, Section } from "@/components/brief-parts";
import { ResultBox } from "@/components/result-box";
import { Button } from "@/components/ui/button";

type Concept = NonNullable<PlanView["concepts"]>[number];
type Decision = "approve" | "request_changes" | "reject";
type Channel = "email" | "document" | "meeting" | "link" | "app";

const CHANNELS: { value: Channel; label: string }[] = [
  { value: "email", label: "Email or message" },
  { value: "document", label: "Marked-up document" },
  { value: "meeting", label: "Meeting or call" },
];
const DECISION_LABEL: Record<Decision, string> = { approve: "Approved", request_changes: "Wants changes", reject: "Rejected" };
const OUTCOMES = [
  { value: "billable", label: "Note it as billable" },
  { value: "include", label: "Include it (goodwill)" },
  { value: "admin", label: "Needs admin approval" },
  { value: "decline", label: "Decline and reply" },
] as const;

export function needsClient(review: string | undefined, state: string) {
  const gate = state === "awaiting_gate_1" ? 1 : state === "awaiting_gate_2" ? 2 : 0;
  return gate === 2 ? review !== "none" : gate === 1 ? review === "gate_1_and_2" : false;
}

/** The client's decision on one post, recorded by staff from a call, email or meeting. */
export function ClientDecision({ campaignId, v, state }: { campaignId: string; v: Concept; state: string }) {
  const decide = useDecideConcept(campaignId);
  const [channel, setChannel] = useState<Channel>("email");
  const [comment, setComment] = useState("");
  const internal = state === "awaiting_gate_1" ? v.gate1 : v.gate2;
  const current = state === "awaiting_gate_1" ? v.client1 : v.client2;
  if (internal !== "approve") return <p className="text-xs text-muted">The client sees this post once the team approves it.</p>;
  const send = (action: Decision) => decide.mutate({ conceptId: v.concept.id, body: { action, stage: "client", channel, comment, quote: comment } });
  return (
    <div className="flex flex-col gap-2 rounded-control border border-line p-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <b className="text-fg">Client</b>
        {current ? <Pill tone={current === "approve" ? "answered" : "open"}>{DECISION_LABEL[current as Decision] ?? current}</Pill> : <span className="text-muted">no decision yet</span>}
        {v.client_quote ? <span className="text-xs text-muted">“{v.client_quote}”</span> : null}
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <Field id={`ch-${v.concept.id}`} label="How they told us">
          <select id={`ch-${v.concept.id}`} className={`h-9 rounded-control border px-2 text-sm text-fg ${FIELD}`} value={channel} onChange={(e) => setChannel(e.target.value as Channel)}>
            {CHANNELS.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </select>
        </Field>
        <Field id={`cw-${v.concept.id}`} label="Their words (optional)">
          <input id={`cw-${v.concept.id}`} className={`h-9 rounded-control border px-2 text-sm text-fg ${FIELD}`} value={comment} onChange={(e) => setComment(e.target.value)} />
        </Field>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="secondary" disabled={decide.isPending} onClick={() => send("approve")}>
          Client approved
        </Button>
        <Button size="sm" variant="ghost" disabled={decide.isPending} onClick={() => send("request_changes")}>
          Client wants changes
        </Button>
        <Button size="sm" variant="ghost" disabled={decide.isPending} onClick={() => send("reject")}>
          Client rejected
        </Button>
      </div>
      {decide.error ? <ResultBox ok={false} title="Could not do that" note={decide.error.message} /> : null}
    </div>
  );
}

/** ADR-0054: a round's posts can be split into a round of their own, e.g. when one post needs more work. */
function SplitRound({ c, number, conceptIds, hook, beyond }: { c: CampaignDetail; number: number; conceptIds: string[]; hook: (id: string) => string; beyond: boolean }) {
  const split = useSplitRound(c.id);
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const [outcome, setOutcome] = useState<(typeof OUTCOMES)[number]["value"] | "">("");
  if (!open)
    return (
      <Button size="sm" variant="ghost" onClick={() => setOpen(true)}>
        Split the round
      </Button>
    );
  return (
    <fieldset className="flex w-full flex-col gap-2 rounded-control border border-line p-3">
      <legend className="text-sm font-medium">Posts to move into round {number + 1}</legend>
      {conceptIds.map((id) => (
        <label key={id} className="flex min-h-11 items-center gap-2 text-sm">
          <input type="checkbox" className="accent-[var(--athena-accent)]" checked={picked.includes(id)} onChange={(e) => setPicked(e.target.checked ? [...picked, id] : picked.filter((x) => x !== id))} />
          {hook(id)}
        </label>
      ))}
      {beyond ? (
        <Field id={`split-outcome-${number}`} label="The new round is beyond the included rounds. What should happen?">
          <select id={`split-outcome-${number}`} className={`h-10 rounded-control border px-3 text-sm text-fg ${FIELD}`} value={outcome} onChange={(e) => setOutcome(e.target.value as typeof outcome)}>
            <option value="">The client&apos;s default</option>
            {OUTCOMES.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </Field>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <Button
          size="sm"
          variant="secondary"
          disabled={split.isPending || !picked.length || picked.length === conceptIds.length}
          onClick={() => split.mutate({ number, conceptIds: picked, outcome: outcome || null }, { onSuccess: () => setOpen(false) })}
        >
          {split.isPending ? "Splitting…" : `Move ${picked.length || ""} to round ${number + 1}`.replace("  ", " ")}
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
      {picked.length === conceptIds.length ? <p className="text-xs text-muted">Leave at least one post in round {number}.</p> : null}
      {split.error ? <ResultBox ok={false} title="Could not split it" note={split.error.message} /> : null}
    </fieldset>
  );
}

/** Paste or attach the client's feedback, read it into proposals, confirm them; and the rounds. */
export function ClientFeedback({ c, plan }: { c: CampaignDetail; plan: PlanView }) {
  const read = useReadFeedback(c.id);
  const confirm = useConfirmFeedback(c.id);
  const close = useCloseRound(c.id);
  const upload = useUploadFile(c.client_id);
  const [files, setFiles] = useState<FileInfo[]>([]); // ADR-0054: the client's own files, kept with the decisions
  const [text, setText] = useState("");
  const [channel, setChannel] = useState<Channel>("email");
  const [items, setItems] = useState<(NonNullable<FeedbackReading["items"]>[number] & { keep: boolean })[]>([]);
  const [unmatched, setUnmatched] = useState<string[]>([]);
  const [outcome, setOutcome] = useState<(typeof OUTCOMES)[number]["value"] | "">("");
  const concepts = plan.concepts ?? [];
  const hook = (id: string) => concepts.find((v) => v.concept.id === id)?.concept.hook ?? id;
  const rounds = plan.rounds ?? [];
  const open = rounds.find((r) => r.status === "open");
  const nextNumber = open ? open.number : rounds.length + 1;
  const beyond = nextNumber > (plan.round_allowance ?? 2);
  const asksChanges = items.some((i) => i.keep && i.decision === "request_changes");
  return (
    <Section
      icon={MessagesSquare}
      title="Client feedback"
      description="Paste what the client said (email, chat, notes from a call) or attach their file. Athena proposes a decision per post with their words quoted; you confirm each one. Changes they ask for are counted as revision rounds."
    >
      <Field id="fb-text" label="What the client said">
        <textarea id="fb-text" rows={5} className={AREA} value={text} onChange={(e) => setText(e.target.value)} placeholder="Paste the email or message here" />
      </Field>
      <div className="flex flex-col gap-2">
        <label htmlFor="fb-files" className="flex w-fit cursor-pointer items-center gap-2 text-sm font-medium text-fg">
          <Paperclip aria-hidden className="size-4 text-accent" /> Attach their file (PDF, PowerPoint, Word or a saved email)
        </label>
        <input
          id="fb-files"
          type="file"
          multiple
          accept=".pdf,.pptx,.docx,.eml,.txt,application/pdf"
          className="text-sm text-muted file:mr-3 file:min-h-11 file:rounded-control file:border file:border-line-strong file:bg-sunken file:px-3 file:text-fg"
          disabled={upload.isPending}
          onChange={async (e) => {
            const picked = Array.from(e.target.files ?? []);
            e.target.value = "";
            for (const file of picked) {
              const f = await upload.mutateAsync({ file, purpose: "feedback" }).catch(() => null);
              if (f) setFiles((now) => [...now, f]);
            }
            if (picked.some((f) => /\.(pdf|pptx|docx)$/i.test(f.name))) setChannel("document");
          }}
        />
        {upload.isPending ? <p className="text-sm text-muted" role="status">Reading the file…</p> : null}
        {upload.error ? <ResultBox ok={false} title="Could not add the file" note={upload.error.message} /> : null}
        {files.length ? (
          <ul className="flex flex-wrap gap-2" aria-label="The client's files">
            {files.map((f) => (
              <li key={f.id} className="flex min-h-11 items-center gap-2 rounded-control border border-line bg-sunken pl-3 text-sm">
                <FileText aria-hidden className="size-4 text-muted" /> {f.filename}
                <Button size="sm" variant="ghost" aria-label={`Remove ${f.filename}`} onClick={() => setFiles(files.filter((x) => x.id !== f.id))}>
                  <X aria-hidden />
                </Button>
              </li>
            ))}
          </ul>
        ) : null}
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <Field id="fb-channel" label="How it came in">
          <select id="fb-channel" className={`h-10 rounded-control border px-3 text-sm text-fg ${FIELD}`} value={channel} onChange={(e) => setChannel(e.target.value as Channel)}>
            {CHANNELS.map((x) => (
              <option key={x.value} value={x.value}>
                {x.label}
              </option>
            ))}
          </select>
        </Field>
        <Button
          variant="ai"
          disabled={read.isPending || (!text.trim() && !files.length)}
          onClick={() =>
            read.mutate(
              { text, fileIds: files.map((f) => f.id) },
              {
                onSuccess: (r) => {
                  setItems((r.items ?? []).map((i) => ({ ...i, keep: true })));
                  setUnmatched(r.unmatched ?? []);
                },
              },
            )
          }
        >
          <Sparkles aria-hidden /> {read.isPending ? "Reading…" : "Read the feedback with AI"}
        </Button>
        <AiProgress action={read} what="Reading the feedback" />
      </div>
      {read.error ? <ResultBox ok={false} title="Could not read it" note={read.error.message} /> : null}
      {items.length ? (
        <ul className="flex flex-col gap-2" aria-label="Proposed client decisions">
          {items.map((it, i) => (
            <li key={`${it.concept_id}-${i}`} className="flex flex-col gap-1 rounded-control border border-line p-3 text-sm">
              <label className="flex items-center gap-2">
                <input type="checkbox" className="accent-[var(--athena-accent)]" checked={it.keep} onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, keep: e.target.checked } : x)))} />
                <b className="text-fg">{hook(it.concept_id)}</b>
              </label>
              <span className="text-muted">
                “{it.quote}” {it.verified ? null : <span className="text-warn">(not found word for word in the feedback; check it)</span>}
              </span>
              <label className="flex items-center gap-2 text-xs">
                Decision
                <select
                  className={`h-8 rounded-control border px-2 text-sm text-fg ${FIELD}`}
                  value={it.decision}
                  onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, decision: e.target.value as Decision } : x)))}
                >
                  <option value="approve">Approved</option>
                  <option value="request_changes">Wants changes</option>
                  <option value="reject">Rejected</option>
                </select>
                {it.summary ? <span className="text-muted">{it.summary}</span> : null}
              </label>
            </li>
          ))}
        </ul>
      ) : null}
      {unmatched.length ? <p className="text-sm text-muted">Not tied to a post: {unmatched.map((u) => `“${u}”`).join(" ")}</p> : null}
      {items.length ? (
        <div className="flex flex-col gap-2">
          {asksChanges && beyond ? (
            <Field id="fb-outcome" label={`This opens round ${nextNumber}, beyond the ${plan.round_allowance} included. What should happen?`}>
              <select id="fb-outcome" className={`h-10 rounded-control border px-3 text-sm text-fg ${FIELD}`} value={outcome} onChange={(e) => setOutcome(e.target.value as typeof outcome)}>
                <option value="">The client&apos;s default</option>
                {OUTCOMES.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </Field>
          ) : null}
          <div>
            <Button
              variant="primary"
              disabled={confirm.isPending || !items.some((i) => i.keep)}
              onClick={() =>
                confirm.mutate(
                  {
                    channel,
                    round_outcome: outcome || null,
                    file_ids: files.map((f) => f.id),
                    items: items.filter((i) => i.keep).map((i) => ({ concept_id: i.concept_id, decision: i.decision, quote: i.quote, comment: i.summary ?? "" })),
                  },
                  {
                    onSuccess: () => {
                      setItems([]);
                      setText("");
                      setFiles([]);
                      setUnmatched([]);
                    },
                  },
                )
              }
            >
              Record these decisions
            </Button>
          </div>
          {confirm.error ? <ResultBox ok={false} title="Could not record them" note={confirm.error.message} /> : null}
        </div>
      ) : null}
      {rounds.length ? (
        <div className="flex flex-col gap-2">
          <h3 className="flex items-center gap-2 font-medium text-fg">
            <Repeat aria-hidden className="size-4 text-accent" /> Revision rounds: {rounds.length} of {plan.round_allowance} included
          </h3>
          <ul className="flex flex-col gap-1 text-sm" aria-label="Revision rounds">
            {rounds.map((r) => (
              <li key={r.number} className="flex flex-wrap items-center gap-2 rounded-control bg-sunken px-3 py-2">
                <b>Round {r.number}</b>
                <span className="text-muted">
                  {r.concept_ids.length} post{r.concept_ids.length === 1 ? "" : "s"} · {r.within_allowance ? "included" : r.outcome} · {r.status}
                </span>
                {Array.from(new Set((r.feedback ?? []).flatMap((f) => ((f as { files?: { filename: string }[] }).files ?? []).map((x) => x.filename)))).map((name) => (
                  <span key={name} className="flex items-center gap-1 text-xs text-muted">
                    <FileText aria-hidden className="size-3" /> {name}
                  </span>
                ))}
                <span className="flex-1" />
                {r.status === "open" && r.concept_ids.length > 1 ? <SplitRound c={c} number={r.number} conceptIds={r.concept_ids} hook={hook} beyond={rounds.length + 1 > (plan.round_allowance ?? 2)} /> : null}
                {r.status === "open" ? (
                  <Button size="sm" variant="ghost" disabled={close.isPending} onClick={() => close.mutate(r.number)}>
                    Close the round
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </Section>
  );
}
