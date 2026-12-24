"use client";

import { CircleAlert, CircleCheck, CircleX, Info } from "lucide-react";

import { FixSteps } from "@/components/error-help";

/** The outcome of a check, impossible to miss: green connected, red not connected, amber unknown.
 * `info` is for plain notes that are neither a success nor a problem. */
export function ResultBox({
  ok,
  note,
  id,
  info,
  title: heading,
}: {
  ok?: boolean | null;
  note: string;
  id?: string;
  info?: string;
  /** Replaces the connection wording ("Connected", "Not connected") outside provider checks. */
  title?: string;
}) {
  const [Icon, title, tone] = info
    ? [Info, info, "border-info/40 bg-info/10 text-info"]
    : ok === true
      ? [CircleCheck, "Connected", "border-ok/40 bg-ok/10 text-ok"]
      : ok === false
        ? [CircleX, "Not connected", "border-bad/40 bg-bad/10 text-bad"]
        : [CircleAlert, "Not checked", "border-warn/40 bg-warn/10 text-warn"];
  return (
    <div id={id} role="status" className={`flex flex-col gap-2 rounded-control border px-3 py-2 ${tone}`}>
      <div className="flex items-start gap-3">
        <Icon aria-hidden className="mt-0.5 size-5 shrink-0" />
        <p className="text-sm">
          <span className="font-semibold">{heading ?? title}.</span> <span className="text-fg">{note}</span>
        </p>
      </div>
      {/* ADR-0070: a problem always says how to fix it, with Ask Athena. */}
      {ok === false && !info ? (
        <div className="pl-8">
          <FixSteps message={note} where={heading ?? title} />
        </div>
      ) : null}
    </div>
  );
}
