"use client";

import { CircleX, Sparkles, Wrench } from "lucide-react";
import Link from "next/link";

import { useAssistant } from "@/components/assistant";
import { Button } from "@/components/ui/button";
import { askAbout, fixFor } from "@/lib/fixes";

/** ADR-0070: how to fix an error, a button to the place that fixes it, and Ask Athena. */
export function FixSteps({ message, where }: { message: string; where?: string }) {
  const { page, ask, available } = useAssistant();
  const fix = fixFor(message, { clientId: page.clientId, campaignId: page.campaignId });
  return (
    <div className="flex flex-col gap-2 text-sm text-fg">
      <p className="flex items-center gap-1.5 font-semibold">
        <Wrench aria-hidden className="size-3.5" /> How to fix it
      </p>
      <ol className="ml-5 list-decimal space-y-0.5">
        {fix.steps.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ol>
      <div className="flex flex-wrap gap-1.5">
        {fix.action ? (
          <Button asChild size="sm" variant="secondary">
            <Link href={fix.action.href}>{fix.action.label}</Link>
          </Button>
        ) : null}
        {available ? (
          <Button size="sm" variant="ghost" onClick={() => ask(askAbout(message, where))}>
            <Sparkles aria-hidden className="size-3.5" /> Ask Athena
          </Button>
        ) : null}
      </div>
    </div>
  );
}

/** An error with its fix: use this wherever an error message reaches staff. */
export function ErrorHelp({ message, title = "Something went wrong", where, tone = "bad" }: { message: string; title?: string; where?: string; tone?: "bad" | "warn" }) {
  const box = tone === "warn" ? "border-warn/40 bg-warn/10 text-warn" : "border-bad/40 bg-bad/10 text-bad";
  return (
    <div role="alert" className={`flex flex-col gap-2 rounded-control border px-3 py-2 ${box}`}>
      <p className="flex items-start gap-2 text-sm">
        <CircleX aria-hidden className="mt-0.5 size-4 shrink-0" />
        <span>
          <span className="font-semibold">{title}.</span> <span className="text-fg">{message}</span>
        </span>
      </p>
      <FixSteps message={message} where={where} />
    </div>
  );
}
