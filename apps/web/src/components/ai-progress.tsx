"use client";

import { useActionView, useApi } from "@athena/api-client";
import { Check, CircleSlash, LoaderCircle, SkipForward, X } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";

const ICON = {
  running: { Icon: LoaderCircle, cls: "bg-accent-soft text-accent", said: "Working on it now" },
  succeeded: { Icon: Check, cls: "bg-ok/15 text-ok", said: "Done" },
  failed: { Icon: X, cls: "bg-bad/15 text-bad", said: "Did not work" },
  skipped: { Icon: SkipForward, cls: "bg-raised text-faint", said: "Skipped" },
  cancelled: { Icon: CircleSlash, cls: "bg-raised text-faint", said: "Cancelled" },
} as const;

function secs(from: string, to: number): string {
  const s = Math.max(0, Math.round((to - Date.parse(from)) / 1000));
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
}

/**
 * ADR-0067 for a button a person waits on (Tidy with AI, Suggest answers, Read the feedback…): its
 * live steps as the server reports them (which AI model it is asking, retries, falling back to the
 * next model), the time so far, and Cancel. Pass the tracked mutation from the hook.
 */
export function AiProgress({
  action,
  what,
}: {
  action: { actionId: string; isPending: boolean; reset: () => void };
  /** What is running, in a few words: "Tidying the text". */
  what: string;
}) {
  const api = useApi();
  const view = useActionView(action.actionId, action.isPending);
  const [now, setNow] = useState(() => Date.now());
  const [started] = useState(() => new Date().toISOString());
  const [stoppedFor, setStoppedFor] = useState<string | null>(null);
  const stopping = stoppedFor === action.actionId;
  useEffect(() => {
    if (!action.isPending) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [action.isPending]);
  if (!action.isPending) return null;
  const steps = view.data?.steps ?? [];
  const since = view.data?.started_at ?? started;
  return (
    <div className="flex w-full basis-full flex-col gap-2 rounded-control border border-accent-line bg-sunken p-3 text-sm" role="status" aria-live="polite" aria-label={what}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="flex items-center gap-2 font-medium text-fg">
          <LoaderCircle aria-hidden className="size-4 animate-spin text-accent motion-reduce:animate-none" />
          {what} · {secs(since, now)}
        </span>
        <Button
          size="sm"
          variant="ghost"
          disabled={stopping}
          onClick={() => {
            setStoppedFor(action.actionId);
            void api.cancelAction(action.actionId).catch(() => undefined);
            action.reset();
          }}
        >
          {stopping ? "Cancelling…" : "Cancel"}
        </Button>
      </div>
      {steps.length ? (
        <ol className="flex flex-col gap-1.5" aria-label={`Steps: ${what}`}>
          {steps.map((s, i) => {
            const k = (s.status in ICON ? s.status : "running") as keyof typeof ICON;
            const { Icon, cls, said } = ICON[k];
            return (
              <li key={i} className="flex items-start gap-2">
                <span aria-hidden className={`grid size-5 shrink-0 place-items-center rounded-full ${cls}`}>
                  <Icon className={`size-3 ${k === "running" ? "animate-spin motion-reduce:animate-none" : ""}`} />
                </span>
                <span className="flex min-w-0 flex-col">
                  <span className="flex flex-wrap items-baseline gap-x-2">
                    <span className={k === "failed" ? "font-medium text-bad" : "font-medium text-fg"}>
                      {s.title}
                      <span className="sr-only">: {said}</span>
                    </span>
                    <span className="text-xs text-muted">{secs(s.started_at, s.finished_at ? Date.parse(s.finished_at) : now)}</span>
                  </span>
                  {s.note ? <span className="text-xs text-muted">{s.note}</span> : null}
                </span>
              </li>
            );
          })}
        </ol>
      ) : (
        <p className="text-xs text-muted">Starting…</p>
      )}
      <p className="text-xs text-muted">If a model is slow, Athena tries again once and then asks the next model, so this can take a minute or two. Cancel stops it before its next try; nothing is saved.</p>
    </div>
  );
}
