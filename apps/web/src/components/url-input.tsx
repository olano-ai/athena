"use client";

import { Check, Copy, ExternalLink } from "lucide-react";
import { type InputHTMLAttributes, useId, useState } from "react";

import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

type Kind = "instagram" | "facebook" | "tiktok" | "web";

/** The address to open for what was typed: full links as they are, "bakery.sg" with https, "@handle" on its network. */
export function toHref(value: string, kind: Kind = "web"): string | null {
  const v = value.trim();
  if (!v || /\s/.test(v)) return null;
  if (/^https?:\/\//i.test(v)) return v;
  if (v.startsWith("@")) {
    const handle = v.slice(1);
    if (!handle) return null;
    if (kind === "instagram") return `https://www.instagram.com/${handle}/`;
    if (kind === "facebook") return `https://www.facebook.com/${handle}`;
    if (kind === "tiktok") return `https://www.tiktok.com/@${handle}`;
    return null;
  }
  return /^[\w-]+(\.[\w-]+)+(\/.*)?$/.test(v) ? `https://${v}` : null;
}

/** Copy the link, or open it in a new tab: next to every link field in the app. */
export function UrlActions({ value, kind = "web", describedBy }: { value: string; kind?: Kind; describedBy?: string }) {
  const [copied, setCopied] = useState(false);
  const href = toHref(value, kind);
  if (!value.trim()) return null;
  const button = "inline-flex size-9 shrink-0 items-center justify-center rounded-full text-muted hover:bg-raised hover:text-fg [&_svg]:size-4";
  return (
    <span className="flex shrink-0 items-center">
      <button
        type="button"
        className={button}
        aria-label={copied ? "Link copied" : "Copy link"}
        aria-describedby={describedBy}
        title={copied ? "Copied" : "Copy the link"}
        onClick={() => {
          void navigator.clipboard?.writeText(href ?? value.trim()).then(() => {
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          });
        }}
      >
        {copied ? <Check aria-hidden className="text-ok" /> : <Copy aria-hidden />}
      </button>
      {href ? (
        <a className={button} href={href} target="_blank" rel="noopener noreferrer" aria-label="Open link in a new tab" aria-describedby={describedBy} title="Open in a new tab">
          <ExternalLink aria-hidden />
        </a>
      ) : null}
    </span>
  );
}

/** A text field for a link, with Copy and Open in a new tab beside it. */
export function UrlInput({ kind = "web", className, ...props }: InputHTMLAttributes<HTMLInputElement> & { kind?: Kind }) {
  const auto = useId();
  const id = props.id ?? auto;
  const value = typeof props.value === "string" ? props.value : "";
  return (
    <span className="flex min-w-0 items-center gap-1">
      <Input inputMode="url" className={cn("min-w-0 flex-1", className)} {...props} id={id} />
      <UrlActions value={value} kind={kind} describedBy={id} />
    </span>
  );
}
