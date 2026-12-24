"use client";

import { type BatchInfo, useBatchPrice, useMakeBatch, usePickBatch, usePresetsInfo } from "@athena/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { LayoutGrid, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";

import { ErrorHelp } from "@/components/error-help";
import { ResultBox } from "@/components/result-box";
import { RunSteps } from "@/components/run-steps";
import { Button } from "@/components/ui/button";

const DEFS = [{ step: "preset.batch", title: "Ask Higgsfield for options", doing: "Higgsfield's Ads Studio is making the options from Athena's own brief. A minute or two." }];

function Batch({ itemId, batch }: { itemId: string; batch: BatchInfo }) {
  const pick = usePickBatch(itemId);
  const stopped = batch.state === "needs_attention";
  return (
    <div className="flex flex-col gap-2">
      {batch.state === "generating" || stopped ? <RunSteps defs={DEFS} steps={batch.steps ?? []} failed={stopped} compact label="How the options are being made" /> : null}
      {stopped && batch.error ? <ErrorHelp title="The options stopped" message={batch.error} tone="warn" /> : null}
      {batch.candidates?.length ? (
        <>
          <p className="text-xs text-muted">
            {batch.candidates.length} options{batch.cost_usd ? ` · US$${batch.cost_usd.toFixed(2)}` : ""}. Choosing one makes a new version with your text and logo laid over it, then checks it like any picture.
          </p>
          <ul className="grid grid-cols-2 gap-2" aria-label="Options">
            {batch.candidates.map((c) => (
              <li key={c.index} className="flex flex-col gap-1">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={c.url} alt={`Option ${c.index + 1}`} className="w-full rounded-control border border-line" />
                <Button size="sm" variant="secondary" disabled={pick.isPending} onClick={() => pick.mutate({ batchId: batch.id, index: c.index })}>
                  Use option {c.index + 1}
                </Button>
              </li>
            ))}
          </ul>
        </>
      ) : null}
      {pick.error ? <ResultBox ok={false} title="Could not do that" note={pick.error.message} /> : null}
    </div>
  );
}

/**
 * More options for a finished picture from Higgsfield's Ads Studio (ADR-0048): up to eight candidates in one
 * request, priced first (ADR-0064). Shown only when the owner has switched templates and batches on.
 */
export function BatchOptions({ itemId, batches = [] }: { itemId: string; batches?: BatchInfo[] }) {
  const info = usePresetsInfo();
  const make = useMakeBatch(itemId);
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [count, setCount] = useState(4);
  const price = useBatchPrice(itemId, count, open && Boolean(info.data?.available));
  const waiting = batches.some((b) => b.state === "generating");
  useEffect(() => {
    if (!waiting) return;
    const t = setInterval(() => void qc.invalidateQueries({ queryKey: ["post-set"] }), 10_000);
    return () => clearInterval(t);
  }, [waiting, qc]);
  if (!info.data?.available && !batches.length) return null;
  return (
    <div className="flex flex-col gap-2">
      {batches.map((b) => (
        <Batch key={b.id} itemId={itemId} batch={b} />
      ))}
      {info.data?.available ? (
        open ? (
          <div className="flex flex-col gap-2 rounded-control border border-line p-2">
            <label className="flex items-center gap-2 text-sm">
              How many options
              <select className="h-8 rounded-control border border-line bg-sunken px-2" value={count} onChange={(e) => setCount(Number(e.target.value))}>
                {Array.from({ length: info.data.max_concepts }, (_, i) => i + 1).map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <p className="text-xs text-muted" aria-live="polite">
              {price.data ? `Higgsfield's price: US$${price.data.usd.toFixed(2)} for ${price.data.count} options.` : price.error ? `Higgsfield did not give a price: ${price.error.message}` : "Asking Higgsfield for the price…"}
            </p>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="ai" disabled={make.isPending} onClick={() => make.mutate(count, { onSuccess: () => setOpen(false) })}>
                <Sparkles aria-hidden /> {make.isPending ? "Starting…" : `Ask for options${price.data ? ` (US$${price.data.usd.toFixed(2)})` : ""}`}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
                Cancel
              </Button>
            </div>
            {make.error ? <ResultBox ok={false} title="Could not do that" note={make.error.message} /> : null}
          </div>
        ) : (
          <div>
            <Button size="sm" variant="ghost" onClick={() => setOpen(true)}>
              <LayoutGrid aria-hidden /> More options from Higgsfield
            </Button>
          </div>
        )
      ) : null}
    </div>
  );
}
