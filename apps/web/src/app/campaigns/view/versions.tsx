"use client";

import { type StepVersion, useStepVersions } from "@athena/api-client";
import { History } from "lucide-react";
import { useState } from "react";

import { Loading } from "@/components/loading";
import { ResultBox } from "@/components/result-box";
import { Button } from "@/components/ui/button";

type Step = "alignment" | "strategy" | "calendar";
const when = (iso: string) => new Date(iso).toLocaleString("en-SG", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

const label = (k: string) => {
  const s = k.replaceAll("_", " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
};

function show(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (Array.isArray(v)) {
    if (v.length && typeof v[0] === "object") return `${v.length} item${v.length === 1 ? "" : "s"}`;
    return v.join(", ");
  }
  if (typeof v === "object") return Object.values(v as Record<string, unknown>).map(show).filter((x) => x !== "—").join(" · ");
  return String(v);
}

/** The fields that differ between two versions, side by side. Calendars also compare post by post. */
function Compare({ a, b }: { a: StepVersion; b: StepVersion }) {
  const keys = [...new Set([...Object.keys(a.body), ...Object.keys(b.body)])].filter((k) => k !== "edited_by" && JSON.stringify(a.body[k]) !== JSON.stringify(b.body[k]));
  const slotsA = (a.body.slots as { id: string; date: string; theme?: string }[] | undefined) ?? null;
  const slotsB = (b.body.slots as { id: string; date: string; theme?: string }[] | undefined) ?? null;
  if (!keys.length) return <p className="text-sm text-muted">These two versions are the same.</p>;
  return (
    // A focusable, labelled region: on a phone the comparison scrolls sideways, and keyboards must reach it.
    <div className="relative overflow-x-auto" tabIndex={0} role="region" aria-label={`Version ${a.version} compared with version ${b.version}`}>
      <table className="w-full min-w-[28rem] text-left text-sm">
        <caption className="sr-only">Differences between version {a.version} and version {b.version}</caption>
        <thead>
          <tr className="text-muted">
            <th scope="col" className="py-1 pr-3 font-medium">Field</th>
            <th scope="col" className="py-1 pr-3 font-medium">Version {a.version}</th>
            <th scope="col" className="py-1 font-medium">Version {b.version}</th>
          </tr>
        </thead>
        <tbody>
          {keys
            .filter((k) => k !== "slots")
            .map((k) => (
              <tr key={k} className="border-t border-line align-top">
                <th scope="row" className="py-1 pr-3 font-medium">{label(k)}</th>
                <td className="py-1 pr-3">{show(a.body[k])}</td>
                <td className="py-1">{show(b.body[k])}</td>
              </tr>
            ))}
          {slotsA && slotsB
            ? [...new Set([...slotsA.map((s) => s.id), ...slotsB.map((s) => s.id)])]
                .map((id) => [slotsA.find((s) => s.id === id), slotsB.find((s) => s.id === id)] as const)
                .filter(([x, y]) => JSON.stringify(x) !== JSON.stringify(y))
                .map(([x, y], i) => (
                  <tr key={`s-${i}`} className="border-t border-line align-top">
                    <th scope="row" className="py-1 pr-3 font-medium">Post</th>
                    <td className="py-1 pr-3">{x ? `${x.date}: ${x.theme || "—"}` : "Not in this version"}</td>
                    <td className="py-1">{y ? `${y.date}: ${y.theme || "—"}` : "Not in this version"}</td>
                  </tr>
                ))
            : null}
        </tbody>
      </table>
    </div>
  );
}

/** ADR-0063: earlier versions of a step, compared two at a time, and restored as a new version. */
export function Versions({ campaignId, step, canRestore }: { campaignId: string; step: Step; canRestore: boolean }) {
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState<number[]>([]);
  const { list, restore } = useStepVersions(campaignId, step, open);
  const rows = list.data ?? [];
  const pair = picked.length === 2 ? picked.map((n) => rows.find((r) => r.version === n)).filter(Boolean) as StepVersion[] : [];
  return (
    <div className="flex flex-col gap-2">
      <div>
        <Button variant="ghost" size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>
          <History aria-hidden className="size-4" />
          Versions
        </Button>
      </div>
      {open ? (
        list.isLoading ? (
          <Loading label="Loading the versions" />
        ) : (
          <div className="flex flex-col gap-2 rounded-control border border-line p-2">
            <p className="text-xs text-muted">Tick two versions to compare them.</p>
            <ul className="flex flex-col gap-1 text-sm" aria-label={`Versions of the ${step}`}>
              {rows.map((v, i) => (
                <li key={v.version} className="flex flex-wrap items-center gap-2">
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      className="accent-[var(--athena-accent)]"
                      checked={picked.includes(v.version)}
                      onChange={(e) => setPicked(e.target.checked ? [...picked, v.version].slice(-2) : picked.filter((x) => x !== v.version))}
                    />
                    Version {v.version}
                  </label>
                  <span className="text-xs text-muted">
                    {v.by} · {when(v.created_at)}
                    {i === 0 ? " · current" : ""}
                  </span>
                  {i > 0 && canRestore ? (
                    <Button variant="ghost" size="sm" disabled={restore.isPending} onClick={() => restore.mutate(v.version)}>
                      Restore version {v.version}
                    </Button>
                  ) : null}
                </li>
              ))}
            </ul>
            {pair.length === 2 ? <Compare a={pair[0]!} b={pair[1]!} /> : null}
            {restore.error ? <ResultBox ok={false} title="Could not do that" note={restore.error.message} /> : null}
          </div>
        )
      ) : null}
    </div>
  );
}
