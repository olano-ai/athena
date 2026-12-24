"use client";

import { type CampaignDetail, type PlanView, useRerunStep } from "@athena/api-client";
import { Sparkles } from "lucide-react";
import { useId, useState } from "react";

import { AREA } from "@/components/brief-parts";
import { ResultBox } from "@/components/result-box";
import { Button } from "@/components/ui/button";

type Option = NonNullable<PlanView["rerun"]>[number];

/** What runs again after each step, up to the next stop where a person decides (ADR-0063). */
const RUNS_UNTIL: Record<string, string> = {
  research: "Research and the creative directions run again; the plan stops at the strategy pick.",
  directions: "The creative directions are written again; the plan stops at the strategy pick.",
  strategy: "The strategy, calendar, posts and captions are written again, up to Gate 1.",
  calendar: "The calendar, posts and captions are written again, up to Gate 1. The strategy stays.",
  posts: "The posts and their captions are written again, up to Gate 1. The calendar stays.",
  captions: "The captions are written again for the same posts, up to Gate 1.",
};

export function rerunOption(plan: PlanView, key: string): Option | undefined {
  return (plan.rerun ?? []).find((o) => o.key === key);
}

/** The form: what should change, what it runs and costs, and the button. */
export function RegenerateForm({ c, option, retry, onClose }: { c: CampaignDetail; option: Option; retry?: boolean; onClose?: () => void }) {
  const rerun = useRerunStep(c.id);
  const [text, setText] = useState("");
  const [only, setOnly] = useState(false);
  const id = useId();
  const verb = retry ? `Try ${option.label.toLowerCase()} again` : `Regenerate ${option.label.toLowerCase()}`;
  return (
    <div className="flex flex-col gap-3 rounded-control border border-accent-line bg-sunken p-4">
      <label htmlFor={id} className="text-sm font-semibold text-fg">
        {retry ? "Anything to change this time? (optional)" : `What should change in the ${option.label.toLowerCase()}? (optional)`}
      </label>
      <textarea
        id={id}
        rows={3}
        maxLength={1500}
        className={AREA}
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="e.g. warmer, more about the morning queue, fewer promotional posts"
      />
      {option.only && !retry ? (
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-1 accent-[var(--athena-accent)]" checked={only} onChange={(e) => setOnly(e.target.checked)} />
          <span>
            Only the {option.label.toLowerCase()}
            <span className="block text-xs text-muted">Keep the later steps as they are; they are marked out of date until you regenerate them.</span>
          </span>
        </label>
      ) : null}
      <p className="text-xs text-muted">
        {only ? `Only this step runs again (${option.label.toLowerCase()}); the plan comes back to Gate 1 with the later steps kept and marked out of date.` : (RUNS_UNTIL[option.key] ?? "This step runs again.")} The current version stays in the history. Up to US${option.estimate_usd.toFixed(2)} of AI time.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="ai"
          disabled={rerun.isPending}
          onClick={() => rerun.mutate({ step: option.key, instructions: text, only: only && Boolean(option.only) }, { onSuccess: () => (setText(""), onClose?.()) })}
        >
          <Sparkles aria-hidden className="size-4" />
          {rerun.isPending ? "Starting…" : verb}
        </Button>
        {onClose ? (
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
        ) : null}
      </div>
      {rerun.error ? <ResultBox ok={false} title="Could not do that" note={rerun.error.message} /> : null}
    </div>
  );
}

/** A "Not right?" footer for a step's card that opens the form. Hidden when the step cannot be regenerated now. */
export function Regenerate({ c, plan, step }: { c: CampaignDetail; plan: PlanView; step: string }) {
  const [open, setOpen] = useState(false);
  const option = rerunOption(plan, step);
  if (!option?.allowed) return null;
  return open ? (
    <RegenerateForm c={c} option={option} onClose={() => setOpen(false)} />
  ) : (
    <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3 text-sm text-muted">
      <span>Not right?</span>
      <Button variant="ai" size="sm" onClick={() => setOpen(true)}>
        <Sparkles aria-hidden className="size-4" /> Regenerate {option.label.toLowerCase()}
      </Button>
    </div>
  );
}
