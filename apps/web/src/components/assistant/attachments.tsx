"use client";

import type { AssistantAttachment } from "@athena/api-client";
import { File as FileIcon, FileText, LoaderCircle, Music, TriangleAlert, Video, X } from "lucide-react";

export function size(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function FileChip({ a }: { a: AssistantAttachment }) {
  const Icon = a.kind === "document" ? FileText : a.kind === "audio" ? Music : a.kind === "video" ? Video : FileIcon;
  const body = (
    <>
      <Icon aria-hidden className="size-4 shrink-0 text-muted" />
      <span className="min-w-0 flex-1 truncate">{a.filename}</span>
      <span className="shrink-0 text-muted">{size(a.size)}</span>
    </>
  );
  const cls = "flex min-h-9 items-center gap-2 rounded-lg border border-line bg-sunken px-2.5 py-1.5 text-[12px] text-fg";
  return a.url ? (
    <a href={a.url} target="_blank" rel="noreferrer noopener" className={`${cls} hover:border-line-strong`} title={`Open ${a.filename}`}>
      {body}
    </a>
  ) : (
    <div className={cls}>{body}</div>
  );
}

/** A message's attachments: pictures, players for audio and video, and the rest as file links. */
export function AttachmentList({ items, align = "start" }: { items: AssistantAttachment[]; align?: "start" | "end" }) {
  if (!items.length) return null;
  const images = items.filter((a) => a.kind === "image" && a.url);
  const rest = items.filter((a) => !(a.kind === "image" && a.url));
  return (
    <div className={`flex w-full flex-col gap-1.5 ${align === "end" ? "items-end" : "items-start"}`}>
      {images.length ? (
        <div className={`grid gap-1.5 ${images.length > 1 ? "grid-cols-2" : "grid-cols-1"} w-full max-w-[280px]`}>
          {images.map((a) => (
            <a key={a.id} href={a.url!} target="_blank" rel="noreferrer noopener" className="block overflow-hidden rounded-xl border border-line">
              {/* A signed link from our own store: next/image's optimiser does not run in the static export. */}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={a.url!} alt={a.filename} className="h-full max-h-56 w-full object-cover" loading="lazy" />
            </a>
          ))}
        </div>
      ) : null}
      {rest.map((a) =>
        a.kind === "audio" && a.url ? (
          <figure key={a.id} className="flex w-full max-w-[300px] flex-col gap-1">
            <audio controls preload="metadata" src={a.url} className="w-full" aria-label={a.filename} />
            <figcaption className="truncate text-[11px] text-muted">{a.filename}</figcaption>
          </figure>
        ) : a.kind === "video" && a.url ? (
          <figure key={a.id} className="flex w-full max-w-[300px] flex-col gap-1">
            <video controls playsInline preload="metadata" src={a.url} className="max-h-60 w-full rounded-xl bg-black" aria-label={a.filename} />
            <figcaption className="truncate text-[11px] text-muted">{a.filename}</figcaption>
          </figure>
        ) : (
          <div key={a.id} className="w-full max-w-[300px]">
            <FileChip a={a} />
          </div>
        ),
      )}
    </div>
  );
}

export type Pending = {
  key: string;
  file: File;
  preview: string | null;
  status: "uploading" | "ready" | "error";
  attachment?: AssistantAttachment;
  error?: string;
};

/** A file waiting to be sent, in the composer. */
export function PendingChip({ p, onRemove }: { p: Pending; onRemove: () => void }) {
  return (
    <div className={`flex max-w-full items-center gap-2 rounded-lg border bg-sunken py-1 pl-1 pr-1.5 text-[12px] ${p.status === "error" ? "border-bad" : "border-line"}`}>
      {p.preview ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={p.preview} alt="" className="size-8 rounded object-cover" />
      ) : (
        <span className="grid size-8 place-items-center rounded bg-raised">
          <FileIcon aria-hidden className="size-4 text-muted" />
        </span>
      )}
      <span className="flex min-w-0 flex-col">
        <span className="max-w-[140px] truncate text-fg">{p.file.name}</span>
        <span className={p.status === "error" ? "text-bad" : "text-muted"}>
          {p.status === "uploading" ? (
            <span className="flex items-center gap-1">
              <LoaderCircle aria-hidden className="size-3 animate-spin" /> Uploading
            </span>
          ) : p.status === "error" ? (
            <span className="flex items-center gap-1">
              <TriangleAlert aria-hidden className="size-3" /> {p.error ?? "Failed"}
            </span>
          ) : (
            size(p.file.size)
          )}
        </span>
      </span>
      <button type="button" onClick={onRemove} aria-label={`Remove ${p.file.name}`} className="grid size-7 place-items-center rounded text-muted hover:bg-raised hover:text-fg">
        <X aria-hidden className="size-3.5" />
      </button>
    </div>
  );
}
