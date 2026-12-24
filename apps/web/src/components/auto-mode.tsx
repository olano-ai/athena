"use client";

import { type Client, useAutoDigest, useUpdateClient } from "@athena/api-client";
import { Bot } from "lucide-react";

import { ResultBox } from "@/components/result-box";
import { SectionTitle } from "@/components/section-title";
import { Card } from "@/components/ui/card";

const HOURS = [12, 24, 48, 72];

function Switch({ id, label, note, checked, disabled, onChange }: { id: string; label: string; note: string; checked: boolean; disabled?: boolean; onChange: (v: boolean) => void }) {
  return (
    <label htmlFor={id} className="flex items-start gap-3">
      <input id={id} type="checkbox" className="mt-1 accent-[var(--athena-accent)]" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span className="flex flex-col">
        <span className="text-sm font-medium">{label}</span>
        <span className="text-xs text-muted">{note}</span>
      </span>
    </label>
  );
}

/**
 * Auto mode for one client (ADR-0034). Off by default. It clears the internal stage only, within the
 * budgets; the client's first campaign, flagged copy and anything over budget wait for a person.
 * Export and anything sent to the client always wait for a person.
 */
export function AutoMode({ c }: { c: Client }) {
  const update = useUpdateClient(c.id);
  const digest = useAutoDigest(c.id);
  const save = (body: Parameters<typeof update.mutate>[0]) => update.mutate(body, { onSuccess: () => void digest.refetch() });
  const clientGate1 = c.client_review === "gate_1_and_2";
  const events = digest.data?.events ?? [];
  return (
    <Card className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <SectionTitle icon={Bot}>Auto mode</SectionTitle>
        <p className="text-sm text-muted">
          Lets Athena move this client&apos;s work along when nobody has looked at it, within the budgets. It never exports, publishes or sends anything to the client.
        </p>
      </div>
      <Switch
        id={`auto1-${c.id}`}
        label="Approve Gate 1 after a waiting time"
        note={
          clientGate1
            ? "Off while the client reviews Gate 1."
            : "Not for the client's first campaign, or when a post's copy checks flag something."
        }
        checked={Boolean(c.auto_gate1)}
        disabled={clientGate1 || update.isPending}
        onChange={(v) => save({ auto_gate1: v })}
      />
      {c.auto_gate1 ? (
        <label className="ml-7 flex items-center gap-2 text-sm">
          Wait
          <select
            className="h-9 rounded-control border border-line bg-sunken px-2"
            value={c.auto_gate1_hours ?? 24}
            onChange={(e) => save({ auto_gate1_hours: Number(e.target.value) })}
            aria-label="Hours to wait before approving Gate 1"
          >
            {HOURS.map((h) => (
              <option key={h} value={h}>
                {h} hours
              </option>
            ))}
          </select>
        </label>
      ) : null}
      <Switch
        id={`auto2-${c.id}`}
        label="Pick finished posts at Gate 2"
        note="Posts whose pictures all pass every check are approved by the team stage; you still export."
        checked={Boolean(c.auto_gate2)}
        disabled={update.isPending}
        onChange={(v) => save({ auto_gate2: v })}
      />
      <Switch
        id={`autor-${c.id}`}
        label="Regenerate out-of-date pictures"
        note="After a brand change, within the month's and each campaign's budget."
        checked={Boolean(c.auto_regenerate)}
        disabled={update.isPending}
        onChange={(v) => save({ auto_regenerate: v })}
      />
      {update.error ? <ResultBox ok={false} title="Could not do that" note={update.error.message} /> : null}
      <div className="flex flex-col gap-1 border-t border-line pt-3">
        <span className="text-sm font-medium">Last 7 days</span>
        {events.length ? (
          <ul className="flex flex-col gap-1 text-sm">
            {events.map((e, i) => (
              <li key={i} className="flex flex-wrap gap-2">
                <span className="font-mono text-xs text-muted">{new Date(e.at).toLocaleString("en-SG", { timeZone: "Asia/Singapore", dateStyle: "medium", timeStyle: "short" })}</span>
                <span>{e.what}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-muted">Auto mode has not done anything for this client.</p>
        )}
        {digest.data?.spent_estimate_usd ? <p className="text-xs text-muted">Up to US${digest.data.spent_estimate_usd.toFixed(2)} of generation started.</p> : null}
      </div>
    </Card>
  );
}
