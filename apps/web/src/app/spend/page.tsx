"use client";

import { type SpendView, useSetAgencyCap, useSetBudget, useSpend } from "@athena/api-client";
import { Building2, Download, PiggyBank, Wallet } from "lucide-react";
import { useState } from "react";

import { AppShell } from "@/components/app-shell";
import { ListLoading } from "@/components/loading";
import { ResultBox } from "@/components/result-box";
import { SectionTitle } from "@/components/section-title";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

type Client = SpendView["clients"][number];
const usd = (n: number) => `US$${n.toFixed(2)}`;
const thisMonth = () => new Date().toISOString().slice(0, 7);

function Bar({ spent, budget }: { spent: number; budget: number | null | undefined }) {
  if (!budget) return <span className="text-xs text-muted">No budget set</span>;
  const pct = Math.min(100, Math.round((spent / budget) * 100));
  const tone = pct >= 100 ? "bg-bad" : pct >= 80 ? "bg-warn" : "bg-accent";
  return (
    <div className="flex items-center gap-2" aria-label={`${pct}% of the budget used`}>
      <div className="h-2 w-28 overflow-hidden rounded-full bg-sunken">
        <div className={`h-full ${tone}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="font-mono text-xs text-muted">{pct}%</span>
    </div>
  );
}

function BudgetEditor({ label, value, onSave, pending }: { label: string; value: number | null | undefined; onSave: (v: number | null) => void; pending: boolean }) {
  const [text, setText] = useState(value == null ? "" : String(value));
  const id = `b-${label.replace(/\W+/g, "-")}`;
  return (
    <form
      className="flex items-center gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        onSave(text.trim() === "" ? null : Number(text));
      }}
    >
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <span className="text-xs text-muted">US$</span>
      <Input id={id} inputMode="decimal" className="h-9 w-24 border-accent-line" value={text} onChange={(e) => setText(e.target.value.replace(/[^\d.]/g, ""))} placeholder="none" />
      <Button type="submit" size="sm" variant="secondary" disabled={pending}>
        Save
      </Button>
    </form>
  );
}

function ClientCard({ c, month }: { c: Client; month: string }) {
  const set = useSetBudget();
  return (
    <Card className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h3 className="display text-lg text-accent">{c.name}</h3>
          <p className="text-sm">
            <b className="font-mono text-fg">{usd(c.spent_usd)}</b> <span className="text-muted">this month{c.budget_usd != null ? ` of ${usd(c.budget_usd)}` : ""}</span>
          </p>
          <Bar spent={c.spent_usd} budget={c.budget_usd} />
          {c.over_soft_alert ? <span className="text-xs text-warn">Past {c.soft_alert_pct}% of the budget.</span> : null}
          {c.rounds ? (
            <span className={`text-xs ${c.rounds_beyond ? "text-warn" : "text-muted"}`}>
              {c.rounds} revision round{c.rounds === 1 ? "" : "s"}
              {c.rounds_beyond ? `, ${c.rounds_beyond} beyond those included` : ""}
            </span>
          ) : null}
        </div>
        <BudgetEditor key={`${c.id}-${c.budget_usd}`} label={`Monthly budget for ${c.name}`} value={c.budget_usd} pending={set.isPending} onSave={(v) => set.mutate({ clientId: c.id, month, amountUsd: v })} />
      </div>
      {c.by_step?.length ? (
        <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-3">
          {c.by_step.map((l) => (
            <div key={l.name} className="flex justify-between gap-2 border-b border-line py-1">
              <dt className="text-muted">{l.name}</dt>
              <dd className="font-mono">{usd(l.spent_usd)}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      {c.campaigns?.length ? (
        <ul className="flex flex-col gap-2 text-sm" aria-label={`Campaigns of ${c.name}`}>
          {c.campaigns.map((k) => (
            <li key={k.id} className="flex flex-wrap items-center justify-between gap-2 rounded-control bg-sunken px-3 py-2">
              <span className="min-w-0 flex-1 truncate">
                {k.name}
                {k.rounds ? <span className={`ml-2 text-xs ${k.rounds_beyond ? "text-warn" : "text-muted"}`}>{`${k.rounds} round${k.rounds === 1 ? "" : "s"}${k.rounds_beyond ? ` (${k.rounds_beyond} extra)` : ""}`}</span> : null}
              </span>
              <span className="font-mono text-xs">
                {usd(k.spent_usd)}
                {k.estimate_usd != null ? <span className="text-muted">{` of ${usd(k.estimate_usd)} estimated at Gate 1`}</span> : null}
              </span>
              <Bar spent={k.spent_usd} budget={k.budget_usd} />
              <BudgetEditor
                key={`${k.id}-${k.budget_usd}`}
                label={`Budget for campaign ${k.name}`}
                value={k.budget_usd}
                pending={set.isPending}
                onSave={(v) => set.mutate({ campaignId: k.id, month, amountUsd: v })}
              />
            </li>
          ))}
        </ul>
      ) : null}
      {set.error ? <ResultBox ok={false} title="Could not save the budget" note={set.error.message} /> : null}
    </Card>
  );
}

/** The agency's own work (no client) and its optional monthly cap on everything (ADR-0058). */
function AgencyCard({ v }: { v: SpendView }) {
  const cap = useSetAgencyCap();
  return (
    <Card className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h3 className="display text-lg text-accent">The agency</h3>
          <p className="text-sm">
            <b className="font-mono text-fg">{usd(v.agency.spent_usd)}</b> <span className="text-muted">on work for no client this month</span>
          </p>
          <p className="text-sm">
            <b className="font-mono text-fg">{usd(v.all_usd)}</b>{" "}
            <span className="text-muted">in all, on the agency&apos;s keys{v.cap_usd != null ? ` of a ${usd(v.cap_usd)} cap` : ""}</span>
          </p>
          <Bar spent={v.all_usd} budget={v.cap_usd} />
          {v.over_cap_alert ? <span className="text-xs text-warn">Past 80% of the agency&apos;s cap.</span> : null}
        </div>
        <div className="flex flex-col items-end gap-1">
          <BudgetEditor key={`agency-${v.cap_usd}`} label="The agency's monthly cap on all spend" value={v.cap_usd} pending={cap.isPending} onSave={(n) => cap.mutate({ month: v.month, amountUsd: n })} />
          <span className="text-xs text-muted">Optional. Empty: no cap, only tracking.</span>
        </div>
      </div>
      {v.agency.by_kind?.length ? (
        <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-3">
          {v.agency.by_kind.map((l) => (
            <div key={l.name} className="flex justify-between gap-2 border-b border-line py-1">
              <dt className="text-muted">{l.name}</dt>
              <dd className="font-mono">{usd(l.spent_usd)}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      {cap.error ? <ResultBox ok={false} title="Could not save the cap" note={cap.error.message} /> : null}
    </Card>
  );
}

function Spend() {
  const [month, setMonth] = useState(thisMonth());
  const spend = useSpend(month);
  const v = spend.data;
  return (
    <>
      <h1 className="display text-4xl sm:text-5xl">Spend</h1>
      <p className="max-w-2xl text-muted">
        What Athena spent on AI, pictures and videos: the agency&apos;s own work and each client&apos;s, by campaign. It is all on the agency&apos;s keys, so budgets are optional:
        set a client, campaign or agency cap only where you want work to stop and wait for you. Amounts are in US dollars, from every metered call.
      </p>
      <Card className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-2">
          <SectionTitle icon={Wallet}>{v ? `${usd(v.all_usd)} in ${v.month}` : "This month"}</SectionTitle>
          <p className="text-sm text-muted">
            {v ? `Clients ${usd(v.total_usd)} · agency ${usd(v.agency.spent_usd)}. ` : ""}
            {v?.budget_usd != null ? `Client budgets set: ${usd(v.budget_usd)}. ` : ""}
            {v?.by_provider?.map((p) => `${p.name} ${usd(p.spent_usd)}`).join(" · ")}
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-2">
          <div className="flex flex-col gap-1">
            <label htmlFor="month" className="text-sm font-medium">
              Month
            </label>
            <Input id="month" type="month" className="h-10 border-accent-line" value={month} onChange={(e) => setMonth(e.target.value || thisMonth())} />
          </div>
          <Button asChild variant="secondary">
            <a href={`/api/spend/report.csv?month=${month}`}>
              <Download aria-hidden /> Report (CSV)
            </a>
          </Button>
        </div>
      </Card>
      {spend.error ? <ResultBox ok={false} title="Could not load spend" note={spend.error.message} /> : null}
      {v ? (
        <section className="flex flex-col gap-3" aria-labelledby="agency-spend">
          <SectionTitle icon={Building2} id="agency-spend">
            The agency
          </SectionTitle>
          <AgencyCard v={v} />
        </section>
      ) : null}
      <section className="flex flex-col gap-3" aria-labelledby="clients-spend">
        <SectionTitle icon={PiggyBank} id="clients-spend">
          By client
        </SectionTitle>
        {v ? v.clients.map((c) => <ClientCard key={c.id} c={c} month={v.month} />) : <ListLoading label="Adding up this month's spend" />}
      </section>
    </>
  );
}

export default function SpendPage() {
  return <AppShell>{() => <Spend />}</AppShell>;
}
