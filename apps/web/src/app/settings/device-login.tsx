"use client";

import type { DeviceLogin } from "@athena/api-client";
import { Check, Copy, ExternalLink, LoaderCircle } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";

const LIFETIME_S = 15 * 60;

async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false; // clipboard blocked: the code stays selectable on screen
  }
}

function useCountdown(seconds: number) {
  const [left, setLeft] = useState(seconds);
  useEffect(() => {
    const started = Date.now();
    const id = window.setInterval(
      () => setLeft(Math.max(0, seconds - Math.floor((Date.now() - started) / 1000))),
      1000,
    );
    return () => window.clearInterval(id);
  }, [seconds]);
  return `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
}

/** The ChatGPT device-code step: one click copies the code and opens OpenAI's page. */
export function DeviceLoginPanel({ login, onCancel }: { login: DeviceLogin; onCancel: () => void }) {
  const [copied, setCopied] = useState(false);
  const remaining = useCountdown(LIFETIME_S);

  const copy = async () => {
    const ok = await copyText(login.user_code);
    setCopied(ok);
    if (ok) window.setTimeout(() => setCopied(false), 2500);
  };

  const copyAndOpen = async () => {
    // Open first, in the same click, so the browser does not block the new tab.
    window.open(login.verification_url, "_blank", "noopener,noreferrer");
    await copy();
  };

  return (
    <div className="flex flex-col gap-5 rounded-card border border-accent-line bg-accent-soft p-5">
      <ol className="flex flex-col gap-5">
        <li className="flex flex-col gap-3">
          <p className="text-sm">
            <span className="mr-2 inline-flex size-6 items-center justify-center rounded-full bg-accent text-xs font-bold text-black">
              1
            </span>
            Your code
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <output
              aria-label="Sign-in code"
              className="rounded-control border border-line-strong bg-sunken px-4 py-2 font-mono text-3xl tracking-[0.25em] text-fg select-all"
            >
              {login.user_code}
            </output>
            <Button onClick={copy} aria-live="polite">
              {copied ? <Check aria-hidden className="text-ok" /> : <Copy aria-hidden />}
              {copied ? "Copied" : "Copy code"}
            </Button>
          </div>
        </li>
        <li className="flex flex-col gap-3">
          <p className="text-sm">
            <span className="mr-2 inline-flex size-6 items-center justify-center rounded-full bg-accent text-xs font-bold text-black">
              2
            </span>
            Paste it on OpenAI&apos;s page, signed in with the ChatGPT account whose plan Athena should use
          </p>
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" size="lg" onClick={copyAndOpen}>
              Copy code &amp; open ChatGPT <ExternalLink aria-hidden />
            </Button>
          </div>
        </li>
      </ol>
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
        <p className="text-sm text-muted" role="status">
          <LoaderCircle aria-hidden className="mr-2 inline size-4 animate-spin align-[-3px] text-accent" />
          Waiting for you to approve it in ChatGPT · code expires in <span className="font-mono text-fg">{remaining}</span>
        </p>
        <Button size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </div>
  );
}
