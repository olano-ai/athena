"use client";

import { LoaderCircle } from "lucide-react";
import { useEffect, useState } from "react";

/** A grey placeholder in the shape of what is coming; pulses gently unless motion is reduced. */
export function Skeleton({ className = "" }: { className?: string }) {
  return <div aria-hidden className={`rounded-control bg-sunken motion-safe:animate-pulse ${className}`} />;
}

/** True once ``ms`` have passed: for a calm "still working" note when the server is slow to wake. */
function useSlow(ms = 4000): boolean {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setSlow(true), ms);
    return () => clearTimeout(t);
  }, [ms]);
  return slow;
}

/** A spinner and what is loading, announced to screen readers; a reassuring note if it takes a while. */
export function Loading({ label = "Loading", className = "" }: { label?: string; className?: string }) {
  const slow = useSlow();
  return (
    <div role="status" aria-live="polite" className={`flex flex-col gap-1 text-sm text-muted ${className}`}>
      <span className="flex items-center gap-2">
        <LoaderCircle aria-hidden className="size-4 shrink-0 motion-safe:animate-spin text-accent" />
        {label}…
      </span>
      {slow ? <span className="text-xs">Still working on it. The server can take a few seconds to wake up.</span> : null}
    </div>
  );
}

/** A whole page on its way: what is loading, then the page's outline. */
export function PageLoading({ label }: { label: string }) {
  return (
    <div className="flex flex-col gap-6" aria-busy="true">
      <Loading label={label} />
      <Skeleton className="h-10 w-2/3 max-w-md" />
      <div className="grid gap-4 lg:grid-cols-2">
        <Skeleton className="h-40" />
        <Skeleton className="h-40" />
      </div>
      <Skeleton className="h-24" />
    </div>
  );
}

/** A list on its way: a few rows the height of real ones. */
export function ListLoading({ label, rows = 3 }: { label: string; rows?: number }) {
  return (
    <div className="flex flex-col gap-3" aria-busy="true">
      <Loading label={label} />
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-12" />
      ))}
    </div>
  );
}
