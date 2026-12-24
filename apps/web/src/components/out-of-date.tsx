"use client";

import { type OutOfDateView, useOutOfDate, useResolveOutOfDate } from "@athena/api-client";
import { RefreshCw, Sparkles } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ResultBox } from "@/components/result-box";
import { SectionTitle } from "@/components/section-title";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const usd = (n: number) => `US$${n.toFixed(2)}`;

type Item = NonNullable<OutOfDateView["items"]>[number];

function where(i: Item) {
  if (i.campaign_id) return { href: `/campaigns/view/?id=${i.campaign_id}`, label: i.campaign_name ?? "Campaign" };
  if (i.post_set_id) return { href: `/posts/view/?id=${i.post_set_id}`, label: "Post" };
  return null;
}

/** A small badge on a picture that a brand library change left out of date (ADR-0031). */
export function OutOfDateBadge({ reasons }: { reasons?: string[] | null }) {
  if (!reasons?.length) return null;
  return (
    <span className="w-fit rounded-full border border-warn/40 bg-warn/10 px-2 py-0.5 text-xs text-warn" title={reasons.join("; ")}>
      Out of date: {reasons.join("; ")}
    </span>
  );
}

/**
 * Pictures a brand library change left out of date (ADR-0031), grouped by cause with the cost of
 * regenerating them. Free changes were already re-laid out; these need generation. Nothing is spent
 * without the person seeing the total, and the server refuses if the total changed.
 */
export function OutOfDate({ clientId }: { clientId: string }) {
  const q = useOutOfDate(clientId);
  const { regenerate, keep } = useResolveOutOfDate(clientId);
  const [picked, setPicked] = useState<string[]>([]);
  const [confirming, setConfirming] = useState<"selected" | "all" | null>(null);
  const [keeping, setKeeping] = useState(false);
  const [reason, setReason] = useState("");
  const v = q.data;
  const items = v?.items ?? [];
  const groups = v?.groups ?? [];
  if (!v || (!items.length && !regenerate.data)) return null;
  const chosen = items.filter((i) => picked.includes(i.work_item_id));
  const selectedTotal = Math.round(chosen.reduce((s, i) => s + i.cost_usd, 0) * 100) / 100;
  const total = confirming === "all" ? v.total_usd : selectedTotal;
  const toggle = (id: string) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));
  const done = () => {
    setPicked([]);
    setConfirming(null);
    setKeeping(false);
    setReason("");
  };
  return (
    <Card className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <SectionTitle icon={RefreshCw}>Out of date</SectionTitle>
        <p className="text-sm text-muted">
          The brand library changed. Logo, font and template colour changes were re-laid out for free; these pictures need generating again to match.
          Earlier versions and exported files stay as they were.
        </p>
      </div>
      {regenerate.data ? (
        <ResultBox ok title="Queued" note={`${regenerate.data.queued} picture${regenerate.data.queued === 1 ? " is" : "s are"} being made again (up to ${usd(regenerate.data.total_usd)}). They come back for review.`} />
      ) : null}
      {items.length ? (
        <>
          <ul className="flex flex-wrap gap-2 text-sm" aria-label="Causes">
            {groups.map((g) => (
              <li key={g.key} className="rounded-full border border-line px-3 py-1">
                {g.label}: {g.count}
                {g.cost_usd ? `, ${usd(g.cost_usd)}` : ""}
              </li>
            ))}
          </ul>
          <ul className="flex flex-col gap-2">
            {items.map((i) => {
              const link = where(i);
              const id = `ood-${i.work_item_id}`;
              return (
                <li key={i.work_item_id} className="flex min-w-0 items-start gap-3 rounded-control border border-line p-2">
                  <input id={id} type="checkbox" className="mt-1 accent-[var(--athena-accent)]" checked={picked.includes(i.work_item_id)} onChange={() => toggle(i.work_item_id)} />
                  {i.url ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={i.url} alt="" className="size-14 shrink-0 rounded-control object-cover" />
                  ) : null}
                  <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <label htmlFor={id} className="truncate font-medium">
                      {i.label} <span className="text-muted">({i.ratio})</span>
                    </label>
                    <span className="text-xs text-muted">{i.causes.map((c) => c.label).join("; ")}</span>
                    {link ? (
                      <Link href={link.href} className="w-fit text-xs underline">
                        {link.label}
                      </Link>
                    ) : null}
                  </div>
                  <span className="shrink-0 text-sm">{i.cost_usd ? usd(i.cost_usd) : "free"}</span>
                </li>
              );
            })}
          </ul>
          {confirming ? (
            <div className="flex flex-col gap-2 rounded-control border border-accent-line p-3">
              <p className="text-sm">
                {confirming === "all" ? `Regenerate all ${items.length} picture${items.length === 1 ? "" : "s"}` : `Regenerate ${chosen.length} picture${chosen.length === 1 ? "" : "s"}`} for up to{" "}
                <span className="font-semibold">{usd(total)}</span> on the agency&apos;s account. The budget is checked once.
              </p>
              <div className="flex flex-wrap gap-2">
                <Button
                  variant="ai"
                  disabled={regenerate.isPending}
                  onClick={() => regenerate.mutate({ ids: confirming === "all" ? null : picked, total }, { onSuccess: done })}
                >
                  <Sparkles aria-hidden />
                  {regenerate.isPending ? "Queuing…" : `Confirm, up to ${usd(total)}`}
                </Button>
                <Button variant="ghost" onClick={() => setConfirming(null)}>
                  Cancel
                </Button>
              </div>
            </div>
          ) : keeping ? (
            <form
              className="flex flex-col gap-2 rounded-control border border-line p-3"
              onSubmit={(e) => {
                e.preventDefault();
                keep.mutate({ ids: picked, reason }, { onSuccess: done });
              }}
            >
              <Label htmlFor="keep-reason">Why keep {picked.length === 1 ? "it" : "them"} as {picked.length === 1 ? "it is" : "they are"}?</Label>
              <Input id="keep-reason" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="The client approved this version" />
              <div className="flex flex-wrap gap-2">
                <Button type="submit" variant="secondary" disabled={reason.trim().length < 3 || keep.isPending}>
                  Keep as is
                </Button>
                <Button type="button" variant="ghost" onClick={() => setKeeping(false)}>
                  Cancel
                </Button>
              </div>
            </form>
          ) : (
            <div className="flex flex-wrap gap-2">
              <Button variant="ai" onClick={() => setConfirming("all")}>
                <Sparkles aria-hidden />
                Regenerate all ({usd(v.total_usd)})
              </Button>
              <Button variant="ai" disabled={!picked.length} onClick={() => setConfirming("selected")}>
                <Sparkles aria-hidden />
                Regenerate selected{picked.length ? ` (${usd(selectedTotal)})` : ""}
              </Button>
              <Button variant="ghost" disabled={!picked.length} onClick={() => setKeeping(true)}>
                Keep as is
              </Button>
            </div>
          )}
        </>
      ) : null}
      {v.kept ? <p className="text-xs text-muted">{v.kept} kept as they are for this version of the library.</p> : null}
      {regenerate.error ? <ResultBox ok={false} title="Could not do that" note={regenerate.error.message} /> : null}
      {keep.error ? <ResultBox ok={false} title="Could not do that" note={keep.error.message} /> : null}
    </Card>
  );
}
