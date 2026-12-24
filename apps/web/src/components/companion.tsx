"use client";

import { useSuggestions } from "@athena/api-client";
import { Sparkles, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { useAssistant } from "@/components/assistant";
import { Button } from "@/components/ui/button";

/** True while the person is typing in a field, so the companion never pops up over a form. */
function useTyping(): boolean {
  const [typing, setTyping] = useState(false);
  useEffect(() => {
    const field = (e: Event) =>
      e.target instanceof HTMLElement &&
      ["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName);
    const on = (e: FocusEvent) => setTyping(field(e));
    const off = () => setTyping(false);
    document.addEventListener("focusin", on);
    document.addEventListener("focusout", off);
    return () => {
      document.removeEventListener("focusin", on);
      document.removeEventListener("focusout", off);
    };
  }, []);
  return typing;
}

/**
 * The companion (ADR-0073): the client's most useful next step, worked out by rule, in a small card
 * beside the page. "Yes, help me" hands it to the assistant; "Not now" hides it for a day; "Don't ask
 * again" turns that kind of step off for this person. One at a time, never over a field being typed in.
 */
export function Companion() {
  const { page, open, ask } = useAssistant();
  const clientId = page.clientId ?? null;
  const { list, dismiss } = useSuggestions(clientId);
  const [accepted, setAccepted] = useState<string[]>([]);
  const typing = useTyping();
  const top = (list.data ?? []).find((s) => !accepted.includes(s.key));
  if (!clientId || !top || open || typing) return null;
  const tone =
    top.kind === "stopped"
      ? "border-bad/50"
      : top.kind === "waiting"
        ? "border-accent-line"
        : "border-line";
  return (
    <aside
      aria-label="Assistant suggestion"
      className={`fixed bottom-4 right-4 z-30 flex w-[min(360px,calc(100%-2rem))] flex-col gap-2 rounded-card border bg-surface p-3 shadow-[0_12px_40px_rgba(0,0,0,0.45)] ${tone}`}
    >
      <div className="flex items-start gap-2">
        <Sparkles aria-hidden className="mt-0.5 size-4 shrink-0 text-accent" />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <b className="text-sm">{top.title}</b>
          {top.detail ? (
            <span className="text-xs text-muted">{top.detail}</span>
          ) : null}
          {top.href ? (
            <Link
              href={top.href}
              className="w-fit text-xs text-accent underline underline-offset-2"
            >
              Open it
            </Link>
          ) : null}
        </div>
        <Button
          variant="ghost"
          size="sm"
          aria-label="Not now"
          onClick={() => dismiss.mutate({ key: top.key, mode: "later" })}
        >
          <X aria-hidden className="size-4" />
        </Button>
      </div>
      <div className="flex flex-wrap gap-1.5">
        <Button
          variant="primary"
          size="sm"
          onClick={() => {
            setAccepted([...accepted, top.key]);
            ask(top.message);
          }}
        >
          Yes, help me
        </Button>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => dismiss.mutate({ key: top.key, mode: "later" })}
        >
          Not now
        </Button>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => dismiss.mutate({ key: top.key, mode: "never" })}
        >
          Don&apos;t ask again
        </Button>
      </div>
    </aside>
  );
}
