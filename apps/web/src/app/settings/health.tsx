"use client";

import { Sparkles } from "lucide-react";
import { type Attention, type OpsHealth, useMe, useOpsHealth, useQueueActions } from "@athena/api-client";
import Link from "next/link";
import { useState } from "react";

import { ErrorHelp } from "@/components/error-help";
import { Loading } from "@/components/loading";
import { ResultBox } from "@/components/result-box";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

const pct = (n: number) => `${Math.round(n * 100)}%`;

const SINCE = (d: string) => {
  const mins = Math.round((Date.now() - new Date(d).getTime()) / 60_000);
  if (mins < 60) return `${Math.max(1, mins)} min ago`;
  const hours = Math.round(mins / 60);
  return hours < 48 ? `${hours} h ago` : `${Math.round(hours / 24)} days ago`;
};

const TIME = (d: string) => new Date(d).toLocaleTimeString("en-SG", { hour: "2-digit", minute: "2-digit" });

/** ADR-0006, ADR-0044: AI models with recent outages; an open breaker means Athena uses the fallback. */
function Breakers({ items }: { items: NonNullable<OpsHealth["breakers"]> }) {
  if (!items.length) return null;
  return (
    <section aria-labelledby="breakers-title" className="flex flex-col gap-2">
      <h3 id="breakers-title" className="text-sm font-medium">
        AI providers having trouble ({items.length})
      </h3>
      <ul className="flex flex-col gap-1 text-sm" aria-label="AI providers having trouble">
        {items.map((b) => (
          <li key={`${b.provider}/${b.model}`} className="flex flex-col gap-0.5 rounded-control bg-sunken px-3 py-2">
            <span>
              <b className="font-medium">{b.provider}</b> <span className="font-mono text-xs">{b.model}</span>
              {" · "}
              <span className={b.state === "closed" ? "text-muted" : "text-warn"}>
                {b.state === "open"
                  ? `skipped until ${b.until ? TIME(b.until) : "the cool-down ends"}: the next model in its route answers instead`
                  : b.state === "half_open"
                    ? "being tried again with the next call"
                    : `${b.failures} failure${b.failures === 1 ? "" : "s"} in a row, still in use`}
              </span>
            </span>
            {b.last_error ? <span className="text-xs text-muted">Last error: {b.last_error}</span> : null}
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted">Nothing to do unless it stays: Athena switches back by itself once the provider answers. Check the key under Providers if the error says it was rejected.</p>
    </section>
  );
}

/** ADR-0044: what stopped and needs a person, each with its next move. */
function NeedsAttention({ items }: { items: Attention[] }) {
  return (
    <section aria-labelledby="attention-title" className="flex flex-col gap-2">
      <h3 id="attention-title" className="text-sm font-medium">
        Needs attention ({items.length})
      </h3>
      {items.length ? (
        <ul className="flex flex-col gap-2" aria-label="Stopped work">
          {items.map((a) => (
            <AttentionRow key={a.key} a={a} />
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted">Nothing has stopped.</p>
      )}
    </section>
  );
}

function AttentionRow({ a }: { a: Attention }) {
  const me = useMe();
  const act = useQueueActions();
  const [confirming, setConfirming] = useState(false);
  const admin = me.data?.role === "admin";
  const busy = act.retryRun.isPending || act.retryItem.isPending || act.cancel.isPending || act.handled.isPending;
  const error = act.retryRun.error ?? act.retryItem.error ?? act.cancel.error ?? act.handled.error;
  const titleId = `att-${a.key.replace(/[^a-z0-9]/gi, "-")}`;
  return (
    <li className="flex flex-col gap-2 rounded-control border border-line p-3 text-sm" aria-labelledby={titleId}>
      <div className="flex flex-wrap items-baseline gap-x-2">
        {a.href ? (
          <Link id={titleId} href={a.href} className="font-medium underline">
            {a.title}
          </Link>
        ) : (
          <span id={titleId} className="font-medium">
            {a.title}
          </span>
        )}
        <span className="text-muted">
          {a.client ? `${a.client} · ` : ""}
          {SINCE(a.since)}
        </span>
      </div>
      <p className="text-muted">{a.detail}</p>
      {confirming ? (
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Confirm cancelling">
          <span>Cancel this run for good? What it made so far stays; nothing runs on.</span>
          <Button variant="primary" disabled={busy} onClick={() => act.cancel.mutate(a.run_id, { onSuccess: () => setConfirming(false) })}>
            {act.cancel.isPending ? "Cancelling…" : "Yes, cancel it"}
          </Button>
          <Button variant="ghost" onClick={() => setConfirming(false)}>
            Keep it
          </Button>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2" role="group" aria-labelledby={titleId}>
          {a.can_retry ? (
            <Button
              variant="ai"
              disabled={busy}
              aria-describedby={titleId}
              onClick={() => (a.kind === "picture" && a.item_id ? act.retryItem.mutate(a.item_id) : act.retryRun.mutate(a.run_id))}
            >
              <Sparkles aria-hidden />
              {act.retryRun.isPending || act.retryItem.isPending ? "Starting…" : "Try again"}
            </Button>
          ) : null}
          {a.can_cancel && admin ? (
            <Button variant="ghost" disabled={busy} aria-describedby={titleId} onClick={() => setConfirming(true)}>
              Cancel run
            </Button>
          ) : null}
          <Button variant="ghost" disabled={busy} aria-describedby={titleId} onClick={() => act.handled.mutate(a.key)}>
            Mark handled
          </Button>
        </div>
      )}
      {error ? <ErrorHelp message={error.message} /> : null}
    </li>
  );
}

/** How Athena's work has been running (ADR-0021): failures, waits and stuck steps, last 24 hours. */
export function SystemHealth() {
  const q = useOpsHealth(24);
  const v = q.data;
  if (q.isError) return <ResultBox ok={false} title="Could not do that" note={q.error.message} />;
  if (!v) return <Loading label="Checking the system" />;
  const steps = v.steps ?? [];
  const waiting = v.waiting ?? [];
  const runs = v.runs_by_state ?? [];
  return (
    <Card className="flex flex-col gap-3">
      <p className="text-sm text-muted">
        Last {v.hours} hours: {steps.reduce((n, s) => n + s.runs, 0)} steps run, {pct(v.failure_rate ?? 0)} failed.
      </p>
      {/* ADR-0044 queue view: who is waiting for a person, longest first, and what is still running. */}
      <section aria-labelledby="waiting-title" className="flex flex-col gap-2">
        <h3 id="waiting-title" className="text-sm font-medium">
          Waiting for a person ({waiting.length})
        </h3>
        {waiting.length ? (
          <ul className="flex flex-col gap-1 text-sm" aria-label="Campaigns waiting for a person">
            {waiting.map((w) => (
              <li key={w.campaign_id} className="flex flex-wrap items-baseline gap-x-2">
                <Link href={`/campaigns/view/?id=${w.campaign_id}`} className="underline">
                  {w.campaign}
                </Link>
                <span className="text-muted">
                  {w.client}: {w.waiting_for}
                </span>
                <span>
                  {w.stage === "client" ? "Chasing the client: " : "Waiting for "}
                  <b className="font-medium">{w.holder}</b>
                </span>
                <span className={w.days >= 2 ? "text-warn" : "text-muted"}>{w.days ? `${w.days} day${w.days === 1 ? "" : "s"}` : "today"}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted">Nothing is waiting for a person.</p>
        )}
        {runs.length ? (
          <p className="text-xs text-muted">
            Open runs: {runs.map((r) => `${r.runs} ${r.kind.replace("_", " ")} ${r.state.replace(/_/g, " ")}`).join(" · ")}
          </p>
        ) : null}
      </section>
      <NeedsAttention items={v.attention ?? []} />
      <Breakers items={v.breakers ?? []} />
      {steps.length ? (
        <div className="relative overflow-x-auto" tabIndex={0} role="region" aria-label="Steps in the last day">
          <table className="w-full min-w-[480px] text-left text-sm">
            <caption className="sr-only">Steps in the last {v.hours} hours</caption>
            <thead className="text-xs text-muted">
              <tr>
                <th scope="col" className="py-1 pr-3 font-medium">Step</th>
                <th scope="col" className="py-1 pr-3 font-medium">Runs</th>
                <th scope="col" className="py-1 pr-3 font-medium">Failed</th>
                <th scope="col" className="py-1 pr-3 font-medium">Wait</th>
                <th scope="col" className="py-1 pr-3 font-medium">Time</th>
                <th scope="col" className="py-1 font-medium">Last error</th>
              </tr>
            </thead>
            <tbody>
              {steps.map((s) => (
                <tr key={s.step} className="border-t border-line">
                  <td className="py-1 pr-3 font-mono text-xs">{s.step}</td>
                  <td className="py-1 pr-3">{s.runs}</td>
                  <td className={`py-1 pr-3 ${s.failed ? "text-warn" : ""}`}>{s.failed ? `${s.failed} (${pct(s.failure_rate)})` : "0"}</td>
                  <td className="py-1 pr-3">{s.avg_wait_s}s</td>
                  <td className="py-1 pr-3">{s.avg_run_s}s</td>
                  <td className="py-1 text-xs text-muted">{s.last_error ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-sm text-muted">Nothing has run in this time.</p>
      )}
    </Card>
  );
}
