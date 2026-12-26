"use client";

import { useContinueOnAgency, useFiles, useRetryItem } from "@athena/api-client";
import { Image as ImageIcon, Sparkles, TriangleAlert } from "lucide-react";
import { useState } from "react";

import { Button, wrapOnPhone } from "@/components/ui/button";
import { ErrorHelp } from "@/components/error-help";

export const FAILED = new Set(["needs_attention", "blocked"]);

/**
 * A picture that could not be made: says so plainly (no endless spinner), and offers to try again or to
 * use another of the client's photos. A photo missing from storage is caught before anything starts.
 */
export function FailedFrame({ itemId, clientId, canRetry, onPlan = false, agencyUsd }: { itemId: string; clientId?: string; canRetry: boolean; onPlan?: boolean; agencyUsd?: number | null }) {
  const retry = useRetryItem(itemId);
  const agency = useContinueOnAgency(itemId);
  const [picking, setPicking] = useState(false);
  const files = useFiles(picking && clientId ? clientId : null);
  const photos = (files.data ?? []).filter((f) => f.kind === "image");
  return (
    <div className="flex flex-col gap-2">
      <span className="grid aspect-[4/5] place-items-center gap-1 rounded-control border border-warn/40 bg-warn/5 p-3 text-center text-warn">
        <TriangleAlert aria-hidden className="size-6" />
        <span className="text-xs font-semibold">Not made</span>
      </span>
      {canRetry ? (
        <div className="flex flex-wrap gap-1.5">
          <Button size="sm" variant="ai" disabled={retry.isPending} onClick={() => retry.mutate(null)}>
            <Sparkles aria-hidden className="size-3.5" /> {retry.isPending ? "Starting…" : "Try again"}
          </Button>
          {clientId ? (
            <Button size="sm" variant="ghost" aria-expanded={picking} onClick={() => setPicking(!picking)}>
              <ImageIcon aria-hidden className="size-3.5" /> Use another photo
            </Button>
          ) : null}
        </div>
      ) : null}
      {onPlan ? (
        <div className="flex flex-col gap-1">
          <p className="text-xs text-muted">This picture was set to use your own Higgsfield plan. Athena does not move it to the agency&apos;s account by itself.</p>
          <Button size="sm" variant="secondary" className={wrapOnPhone} disabled={agency.isPending} onClick={() => agency.mutate()}>
            {agency.isPending ? "Starting…" : `Continue with the agency's account${agencyUsd ? ` (about US$${agencyUsd.toFixed(2)})` : ""}`}
          </Button>
          {agency.error ? <ErrorHelp title="Could not do that" message={agency.error.message} /> : null}
        </div>
      ) : null}
      {picking ? (
        files.isLoading ? (
          <span className="text-muted">Loading the client&apos;s photos…</span>
        ) : photos.length ? (
          <ul className="grid grid-cols-3 gap-1.5" aria-label="The client's photos">
            {photos.map((f) => (
              <li key={f.id}>
                <button
                  type="button"
                  disabled={retry.isPending}
                  onClick={() => retry.mutate(f.id, { onSuccess: () => setPicking(false) })}
                  className="block w-full overflow-hidden rounded-control border border-line hover:border-accent focus-visible:border-accent"
                  title={f.filename}
                >
                  {f.thumb_url ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={f.thumb_url} alt={`Use ${f.filename}`} className="aspect-square w-full object-cover" />
                  ) : (
                    <span className="block aspect-square w-full truncate p-1 text-[10px]">{f.filename}</span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <span className="text-muted">This client has no photos yet. Upload one under the client&apos;s files.</span>
        )
      ) : null}
      {retry.error ? <ErrorHelp title="Could not start again" message={retry.error.message} /> : null}
    </div>
  );
}
