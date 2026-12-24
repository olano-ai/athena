"use client";

import { Plus, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { UrlInput } from "@/components/url-input";

/** ADR-0072: the platforms a link can be on; a new one is a new entry here, never a new form. */
export const PLATFORMS = [
  ["website", "Website"],
  ["instagram", "Instagram"],
  ["facebook", "Facebook"],
  ["tiktok", "TikTok"],
  ["linkedin", "LinkedIn"],
  ["xiaohongshu", "Xiaohongshu"],
  ["youtube", "YouTube"],
  ["x", "X"],
  ["shop", "Shop"],
  ["other", "Other"],
] as const;
export type Platform = (typeof PLATFORMS)[number][0];
export type Link = {
  platform: Platform;
  url: string;
  label: string;
  note: string;
};

const HOSTS: [string, Platform][] = [
  ["instagram.com", "instagram"],
  ["facebook.com", "facebook"],
  ["fb.com", "facebook"],
  ["tiktok.com", "tiktok"],
  ["linkedin.com", "linkedin"],
  ["xiaohongshu.com", "xiaohongshu"],
  ["xhslink.com", "xiaohongshu"],
  ["youtube.com", "youtube"],
  ["youtu.be", "youtube"],
  ["x.com", "x"],
  ["twitter.com", "x"],
  ["shopee.sg", "shop"],
  ["lazada.sg", "shop"],
];

/** The platform a pasted address belongs to (the server checks again when it saves). */
export function guessPlatform(url: string): Platform {
  let host = "";
  try {
    host = new URL(
      url.includes("://") ? url : `https://${url}`,
    ).hostname.toLowerCase();
  } catch {
    return "other";
  }
  const hit = HOSTS.find(([h]) => host === h || host.endsWith(`.${h}`));
  return hit ? hit[1] : host.includes(".") ? "website" : "other";
}

export const label = (p: string) => PLATFORMS.find(([k]) => k === p)?.[1] ?? p;

/** A list of links, each on any platform, with an optional note on what it is for. */
export function LinksEditor({
  id,
  links,
  onChange,
  max = 20,
  what = "link",
}: {
  id: string;
  links: Link[];
  onChange: (links: Link[]) => void;
  max?: number;
  what?: string;
}) {
  const set = (i: number, patch: Partial<Link>) =>
    onChange(links.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  return (
    <div className="flex flex-col gap-2">
      <ul className="flex flex-col gap-2" aria-label={`Links for ${what}`}>
        {links.map((l, i) => (
          <li
            key={i}
            className="grid gap-2 sm:grid-cols-[8.5rem_1fr_1fr_auto] sm:items-center"
          >
            <select
              aria-label={`${what} link ${i + 1} platform`}
              className="h-11 w-full min-w-0 rounded-control border border-line-strong bg-sunken px-2 text-base"
              value={l.platform}
              onChange={(e) => set(i, { platform: e.target.value as Platform })}
            >
              {PLATFORMS.map(([k, name]) => (
                <option key={k} value={k}>
                  {name}
                </option>
              ))}
            </select>
            <UrlInput
              kind={l.platform === "instagram" || l.platform === "facebook" || l.platform === "tiktok" ? l.platform : "web"}
              aria-label={`${what} link ${i + 1} address`}
              placeholder="Paste a link"
              value={l.url}
              onChange={(e) => {
                const url = e.target.value;
                set(i, {
                  url,
                  platform:
                    l.platform === "other" ||
                    l.platform === guessPlatform(l.url)
                      ? guessPlatform(url)
                      : l.platform,
                });
              }}
            />
            <Input
              aria-label={`${what} link ${i + 1} note`}
              placeholder="Note (optional)"
              value={l.note}
              onChange={(e) => set(i, { note: e.target.value })}
            />
            <Button
              variant="ghost"
              size="sm"
              aria-label={`Remove ${what} link ${i + 1}`}
              onClick={() => onChange(links.filter((_, j) => j !== i))}
            >
              <X aria-hidden className="size-4" />
            </Button>
          </li>
        ))}
      </ul>
      <div>
        <Button
          id={id}
          variant="ghost"
          size="sm"
          disabled={links.length >= max}
          onClick={() =>
            onChange([
              ...links,
              { platform: "other", url: "", label: "", note: "" },
            ])
          }
        >
          <Plus aria-hidden className="size-4" />
          Add a link
        </Button>
      </div>
    </div>
  );
}
