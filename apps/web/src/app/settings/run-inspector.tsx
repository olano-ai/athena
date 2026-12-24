"use client";

import { useRunInspector } from "@athena/api-client";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { ResultBox } from "@/components/result-box";
import { Card } from "@/components/ui/card";

const T = (d?: string | null) => (d ? new Date(d).toLocaleTimeString("en-SG", { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—");
const AGO = (d: string | null | undefined, now: number) => {
  if (!d) return "never";
  const s = Math.max(0, Math.round((now - Date.parse(d)) / 1000));
  return s < 90 ? `${s} s ago` : `${Math.round(s / 60)} min ago`;
};

/**
 * The run inspector (ADR-0021, ADR-0067): the standard place to see why something is slow or stopped,
 * in development and production. Every state change of a run, and every attempt of every step with
 * its heartbeat, the worker that held it, its error and its AI log, refreshed every few seconds.
 */
export function RunInspector() {
  const asked = useSearchParams().get("run");
  const [picked, setPicked] = useState<string | null>(null);
  const runId = picked ?? asked;
  const { runs, run } = useRunInspector(runId);
  const v = run.data;
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 5000);
    return () => clearInterval(t);
  }, []);
  return (
    <Card id="run-inspector" className="section-target flex flex-col gap-3">
      <label className="flex flex-col gap-1 text-sm">
        <span className="font-medium">Look into a run</span>
        <select
          className="h-11 w-full min-w-0 rounded-control border border-line-strong bg-sunken px-3 text-base text-fg"
          value={runId ?? ""}
          onChange={(e) => setPicked(e.target.value || null)}
        >
          <option value="">Choose a run…</option>
          {runId && !(runs.data ?? []).some((r) => r.id === runId) ? <option value={runId}>This run</option> : null}
          {(runs.data ?? []).map((r) => (
            <option key={r.id} value={r.id}>
              {r.label} · {r.kind.replace(/_/g, " ")} · {r.state.replace(/_/g, " ")} · {AGO(r.updated_at, now)}
            </option>
          ))}
        </select>
      </label>
      {run.error ? <ResultBox ok={false} title="Could not open the run" note={run.error.message} /> : null}
      {v ? (
        <div className="flex flex-col gap-3 text-sm" aria-label="Run details">
          <p>
            <b className="font-medium">{v.label}</b> · {v.kind.replace(/_/g, " ")} · now <b className="font-medium">{v.state.replace(/_/g, " ")}</b> · started {T(v.created_at)} · last change {AGO(v.updated_at, now)}
          </p>
          <section className="flex flex-col gap-1">
            <h3 className="text-xs font-medium uppercase tracking-wide text-muted">Steps, every attempt</h3>
            <ol className="flex flex-col gap-2" aria-label="Step attempts">
              {(v.steps ?? []).map((s) => {
                const silent = s.status === "running" && s.heartbeat_at && now - Date.parse(s.heartbeat_at) > v.stale_after_s * 1000;
                return (
                  <li key={s.id} className="flex flex-col gap-1 rounded-control border border-line p-2">
                    <span className="flex flex-wrap items-baseline gap-x-2">
                      <span className="font-mono text-xs">{s.step}</span>
                      <span className={s.status === "failed" ? "text-bad" : s.status === "running" ? "text-accent" : "text-muted"}>{s.status}</span>
                      <span className="text-xs text-muted">
                        try {s.attempt + 1} · queued {T(s.queued_at)} · started {T(s.started_at)} · {s.status === "running" ? `heartbeat ${AGO(s.heartbeat_at, now)}` : `finished ${T(s.finished_at)}`}
                        {s.claimed_by ? ` · worker ${s.claimed_by}` : ""}
                      </span>
                    </span>
                    {silent ? <span className="text-xs text-warn">No heartbeat for a while: the worker may have stopped; it is restarted automatically within a minute.</span> : null}
                    {s.error ? <span className="text-xs text-bad">Error: {s.error}</span> : null}
                    {s.note ? <span className="text-xs text-muted">{s.note}</span> : null}
                    {s.log?.length ? (
                      <ul className="flex flex-col gap-0.5 border-l border-line pl-2 text-xs" aria-label={`${s.step} log`}>
                        {s.log.map((l, i) => (
                          <li key={i}>
                            <span className="text-fg">{String(l.title ?? "")}</span> <span className="text-muted">({String(l.status ?? "")}{l.started_at ? `, ${T(String(l.started_at))}` : ""})</span>
                            {l.note ? <span className="text-muted">: {String(l.note)}</span> : null}
                          </li>
                        ))}
                      </ul>
                    ) : null}
                  </li>
                );
              })}
            </ol>
          </section>
          <section className="flex flex-col gap-1">
            <h3 className="text-xs font-medium uppercase tracking-wide text-muted">State changes</h3>
            <ol className="flex flex-col gap-0.5 text-xs" aria-label="State changes">
              {(v.events ?? []).map((e, i) => (
                <li key={i}>
                  {T(e.at)} · <span className="font-mono">{e.event}</span>
                  {e.to_state ? ` → ${e.to_state.replace(/_/g, " ")}` : ""}
                  {e.detail ? <span className="text-muted"> · {e.detail}</span> : null}
                </li>
              ))}
            </ol>
          </section>
        </div>
      ) : null}
    </Card>
  );
}
