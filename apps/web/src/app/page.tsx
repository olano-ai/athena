"use client";

import { type Me, useOverview } from "@athena/api-client";
import { Plus } from "lucide-react";
import Link from "next/link";

import { AppShell, ClientInitial } from "@/components/app-shell";
import { ResultBox } from "@/components/result-box";
import { Button } from "@/components/ui/button";

const money = (n: number) => `$${n.toFixed(2)}`;

function Stat({ value, label, hi }: { value: string | number; label: string; hi?: boolean }) {
  return (
    <div className="flex flex-col gap-1 rounded-card border border-line bg-surface px-4 py-3.5">
      <span className={`display text-[32px] leading-none tabular-nums ${hi ? "text-accent" : "text-fg"}`}>{value}</span>
      <span className="text-[12.5px] text-muted">{label}</span>
    </div>
  );
}

/** The operations console's clients view, after the prototype (ADR-0044). */
function Console({ me }: { me: Me }) {
  const overview = useOverview();
  const o = overview.data;
  const today = new Date().toLocaleDateString("en-SG", { weekday: "short", day: "numeric", month: "short", year: "numeric" });
  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-col gap-1">
          <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-muted">
            {today} · Hello, {me.working_as ?? me.display_name}
          </p>
          <h1 className="display text-4xl sm:text-5xl">Clients</h1>
        </div>
        <Button asChild variant="secondary">
          <Link href="/clients/">
            <Plus aria-hidden /> Add a client
          </Link>
        </Button>
      </div>
      {overview.isError ? <ResultBox ok={false} title="Could not load" note={overview.error.message} /> : null}
      <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-5">
        <Stat value={o?.need_you ?? "–"} label="Need you" hi />
        <Stat value={o?.briefs_to_check ?? "–"} label="Briefs to check" />
        <Stat value={o?.posts_to_review ?? "–"} label="Posts to review" />
        <Stat value={o?.gates_waiting ?? "–"} label="Campaigns waiting for you" />
        <Stat
          value={o ? money(o.month_spend_usd) : "–"}
          label={o?.month_budget_usd != null ? `Spent of ${money(o.month_budget_usd)} this month` : "Spent this month"}
        />
      </div>
      <div className="overflow-hidden rounded-card border border-line bg-surface">
        {o && o.clients.length === 0 ? (
          <div className="flex flex-col items-start gap-3 p-6">
            <p className="text-fg">No clients yet.</p>
            <p className="text-sm text-muted">Add the first one: its website, social pages and brand files make its brand library.</p>
            <Button asChild variant="primary">
              <Link href="/clients/">Add a client</Link>
            </Button>
          </div>
        ) : (
          <div className="relative overflow-x-auto">
            <table className="w-full border-collapse text-[13.5px]">
              <thead>
                <tr className="text-left text-[11.5px] uppercase tracking-[0.04em] text-muted">
                  <th className="border-b border-line px-4 py-2.5 font-medium">Client</th>
                  <th className="border-b border-line px-4 py-2.5 font-medium">Needs you</th>
                  <th className="hidden border-b border-line px-4 py-2.5 font-medium md:table-cell">This month&apos;s spend</th>
                </tr>
              </thead>
              <tbody>
                {(o?.clients ?? []).map((c) => {
                  const share = c.month_budget_usd ? c.month_spend_usd / c.month_budget_usd : 0;
                  return (
                    <tr key={c.id} className="group border-b border-line last:border-b-0 hover:bg-raised">
                      <td className="px-4 py-3.5 align-top">
                        <Link href={`/clients/view/?id=${c.id}`} className="flex items-start gap-2.5">
                          <ClientInitial name={c.name} size="md" />
                          <span className="min-w-0">
                            <b className="block font-semibold text-fg group-hover:text-accent">{c.name}</b>
                            <span className="text-[12.5px] text-muted">{c.detail}</span>
                          </span>
                        </Link>
                      </td>
                      <td className="px-4 py-3.5 align-top">
                        <ul className="flex flex-col gap-1">
                          {c.needs.map((n, i) => (
                            <li key={i} className="flex items-center gap-2">
                              <span aria-hidden className={`size-2 shrink-0 rounded-full ${c.tone === "action" ? "bg-warn" : c.tone === "waiting" ? "bg-info" : "bg-ok"}`} />
                              <span className={i === 0 ? "font-medium text-fg" : "text-muted"}>{n}</span>
                            </li>
                          ))}
                        </ul>
                      </td>
                      <td className="hidden px-4 py-3.5 align-top md:table-cell">
                        <div className="flex min-w-[150px] flex-col gap-1.5">
                          <div className="flex justify-between gap-2 font-mono text-xs">
                            <span className="text-fg">{money(c.month_spend_usd)}</span>
                            <span className="text-muted">{c.month_budget_usd != null ? `of ${money(c.month_budget_usd)}` : "no budget set"}</span>
                          </div>
                          <div className="h-1.5 overflow-hidden rounded-full bg-raised">
                            <i
                              className={`block h-full rounded-full ${share > 0.8 ? "bg-warn" : "bg-accent"}`}
                              style={{ width: `${c.month_budget_usd ? Math.min(100, share * 100) : c.month_spend_usd ? 4 : 0}%` }}
                            />
                          </div>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}

export default function HomePage() {
  return <AppShell>{(me: Me) => <Console me={me} />}</AppShell>;
}
