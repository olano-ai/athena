"use client";

import { type FileInfo, useAddPastedText, useCampaignAssets, useFiles, useTidyText, useUploadFile } from "@athena/api-client";
import { Check, ClipboardPaste, Film, ImagePlus, Sparkles, Trash2, Upload, X } from "lucide-react";
import { type ReactNode, useRef, useState } from "react";

import { AiProgress } from "@/components/ai-progress";
import { ResultBox } from "@/components/result-box";
import { SelectionBar } from "@/components/selection-bar";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/** Text fields in brief screens: the accent border marks where to type (best seen on dark). */
export const FIELD = "border-accent-line bg-sunken focus-visible:border-accent";
export const AREA = `w-full rounded-control border ${FIELD} px-3 py-2 text-base leading-relaxed text-fg placeholder:text-faint`;

/** A section of a brief screen: an accent icon tile, an accent title, a plain description. */
export function Section({
  icon: Icon,
  title,
  description,
  action,
  children,
  id,
}: {
  id?: string;
  icon: React.ComponentType<{ className?: string; "aria-hidden"?: boolean }>;
  title: string;
  description?: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section id={id} className="flex scroll-mt-4 flex-col gap-5 rounded-card border border-line bg-surface p-5 sm:p-6">
      <header className="flex flex-wrap items-start gap-3 border-b border-line pb-4">
        <span className="grid size-10 shrink-0 place-items-center rounded-control bg-accent-soft text-accent">
          <Icon aria-hidden className="size-5" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="display text-xl leading-tight text-accent sm:text-2xl">{title}</h2>
          {description ? <p className="mt-1 text-sm text-muted">{description}</p> : null}
        </div>
        {action}
      </header>
      {children}
    </section>
  );
}

/** A labelled field: label in white, help text in grey, the input below. */
export function Field({ id, label, help, children }: { id: string; label: string; help?: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-semibold text-fg">
        {label}
      </label>
      {help ? <p className="-mt-1 text-xs text-muted">{help}</p> : null}
      {children}
    </div>
  );
}

export function Pill({ tone, children }: { tone: "open" | "suggested" | "answered" | "neutral"; children: ReactNode }) {
  const cls = {
    open: "bg-warn/10 text-warn border-warn/30",
    suggested: "bg-info/10 text-info border-info/30",
    answered: "bg-ok/10 text-ok border-ok/30",
    neutral: "bg-raised text-muted border-line",
  }[tone];
  return <span className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium ${cls}`}>{children}</span>;
}

/** A suggestion from AI, shown in sky blue, with where it came from and a way to take it. */
export function SuggestionNote({ text, basis, source, onUse, onDismiss }: { text?: string; basis: string; source?: string; onUse?: () => void; onDismiss?: () => void }) {
  const from = basis === "brand_library" ? "from the brand library" : basis === "brief" ? "from the brief" : "a suggestion";
  return (
    <div className="flex flex-wrap items-start gap-2 rounded-control border border-info/30 bg-info/10 px-3 py-2 text-sm">
      <Sparkles aria-hidden className="mt-0.5 size-4 shrink-0 text-info" />
      <span className="min-w-0 flex-1">
        <span className="font-medium text-info">AI, {from}</span>
        {source ? <span className="text-muted"> · {source}</span> : null}
        {text ? <span className="block text-fg">{text}</span> : null}
      </span>
      {onUse ? (
        <Button type="button" size="sm" variant="secondary" onClick={onUse}>
          <Check aria-hidden /> Use
        </Button>
      ) : null}
      {onDismiss ? (
        <Button type="button" size="sm" variant="ghost" aria-label="Dismiss the suggestion" onClick={onDismiss}>
          <X aria-hidden />
        </Button>
      ) : null}
    </div>
  );
}

function Thumb({ f }: { f: FileInfo }) {
  return f.thumb_url ? (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={f.thumb_url} alt={f.filename} className="aspect-square w-full rounded-control bg-sunken object-cover" />
  ) : (
    <div className="grid aspect-square w-full place-items-center rounded-control bg-sunken text-muted">
      {f.kind === "video" ? <Film aria-hidden className="size-6" /> : <ImagePlus aria-hidden className="size-6" />}
      <span className="sr-only">{f.filename}</span>
    </div>
  );
}

/** Upload photos and videos (any image or video type), with the rights confirmation. */
export function MediaUpload({ clientId, onAdded, label = "Upload photos or videos" }: { clientId: string; onAdded: (f: FileInfo) => void; label?: string }) {
  const upload = useUploadFile(clientId);
  const input = useRef<HTMLInputElement>(null);
  const [rights, setRights] = useState(false);
  const [busy, setBusy] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  return (
    <div className="flex flex-col gap-2">
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1 accent-[var(--athena-accent)]" checked={rights} onChange={(e) => setRights(e.target.checked)} />
        The client owns these photos or videos, or has a licence to use them.
      </label>
      <div>
        <Button type="button" variant="secondary" size="sm" disabled={!rights} onClick={() => input.current?.click()}>
          <Upload aria-hidden /> {label}
        </Button>
      </div>
      <input
        ref={input}
        type="file"
        multiple
        className="sr-only"
        aria-label={label}
        accept="image/*,video/*"
        onChange={(e) => {
          setError(null);
          Array.from(e.target.files ?? []).forEach((file) => {
            setBusy((b) => [...b, file.name]);
            upload.mutate(
              { file, purpose: "media", rightsAttested: true },
              {
                onSuccess: (f) => onAdded(f),
                onError: (err) => setError(`${file.name}: ${err.message}`),
                onSettled: () => setBusy((b) => b.filter((n) => n !== file.name)),
              },
            );
          });
          e.target.value = "";
        }}
      />
      {busy.length ? (
        <p role="status" className="text-sm text-muted">
          Uploading {busy.join(", ")}…
        </p>
      ) : null}
      {error ? <ResultBox ok={false} title="Could not upload" note={error} /> : null}
    </div>
  );
}

/** Photos and videos attached to a campaign: from the media library or uploaded here. */
export function CampaignAssetsPanel({ campaignId, clientId, assets }: { campaignId: string; clientId: string; assets: { file: FileInfo; role: string }[] }) {
  const { add, remove } = useCampaignAssets(campaignId);
  const files = useFiles(clientId);
  const [picking, setPicking] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const attached = new Set(assets.map((a) => a.file.id));
  const library = (files.data ?? []).filter((f) => (f.kind === "image" || f.kind === "video") && f.rights_attested && !attached.has(f.id));
  return (
    <div className="flex flex-col gap-3">
      <SelectionBar
        what="campaign photos and videos"
        verb="Remove"
        ids={assets.map((a) => a.file.id)}
        selected={picked}
        onSelect={setPicked}
        onDelete={async (ids) => {
          for (const id of ids) await remove.mutateAsync(id);
          setPicked((p) => p.filter((x) => !ids.includes(x)));
        }}
        deleteNote="They come off this campaign; the files stay in the client's media library."
      />
      {assets.length ? (
        <ul className="grid grid-cols-3 gap-2" aria-label="Campaign photos and videos">
          {assets.map((a) => (
            <li key={a.file.id} className="relative">
              <label className="absolute left-1 top-1 z-10 grid size-8 place-items-center rounded-control bg-surface/90">
                <input
                  type="checkbox"
                  className="accent-[var(--athena-accent)]"
                  aria-label={`Select ${a.file.filename}`}
                  checked={picked.includes(a.file.id)}
                  onChange={(e) => setPicked(e.target.checked ? [...picked, a.file.id] : picked.filter((x) => x !== a.file.id))}
                />
              </label>
              <Thumb f={a.file} />
              <Button
                type="button"
                size="sm"
                variant="secondary"
                className="absolute right-1 top-1 size-7 p-0"
                aria-label={`Remove ${a.file.filename} from the campaign`}
                onClick={() => remove.mutate(a.file.id)}
              >
                <Trash2 aria-hidden className="size-3.5" />
              </Button>
              <p className="mt-1 truncate text-xs text-muted" title={a.file.filename}>
                {a.role === "product" ? "Product" : a.role === "reference" ? "Reference" : "Other"} · {a.file.filename}
              </p>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted">No photos or videos yet. Add the products to promote, or references for the look.</p>
      )}
      <MediaUpload clientId={clientId} onAdded={(f) => add.mutate({ file_ids: [f.id], role: "product" })} />
      {library.length ? (
        <div className="flex flex-col gap-2">
          <Button type="button" variant="ghost" size="sm" className="w-fit" aria-expanded={picking} onClick={() => setPicking(!picking)}>
            <ImagePlus aria-hidden /> {picking ? "Hide the media library" : `Pick from the media library (${library.length})`}
          </Button>
          {picking ? (
            <ul className="grid grid-cols-3 gap-2">
              {library.map((f) => (
                <li key={f.id}>
                  <button
                    type="button"
                    className="w-full rounded-control text-left outline-offset-2 hover:opacity-90"
                    onClick={() => add.mutate({ file_ids: [f.id], role: "product" })}
                    aria-label={`Add ${f.filename} to the campaign`}
                  >
                    <Thumb f={f} />
                    <span className="mt-1 block truncate text-xs text-muted">{f.filename}</span>
                  </button>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
      {add.error ?? remove.error ? <ResultBox ok={false} title="Could not do that" note={(add.error ?? remove.error)!.message} /> : null}
    </div>
  );
}

/** Raw text from anywhere (an email thread, a chat), tidied with AI if wanted, saved as an attachment. */
export function PastedTextBox({ clientId, onSaved }: { clientId: string; onSaved: (f: FileInfo) => void }) {
  const tidy = useTidyText(clientId);
  const save = useAddPastedText(clientId);
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [removed, setRemoved] = useState<string[] | null>(null);
  return (
    <div className="flex flex-col gap-3 rounded-control border border-line bg-sunken p-3">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="paste-title">Name</Label>
        <Input id="paste-title" className={FIELD} placeholder="e.g. Email thread with Mei Ling" value={title} onChange={(e) => setTitle(e.target.value)} />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="paste-text">Pasted text</Label>
        <textarea
          id="paste-text"
          rows={6}
          className={AREA}
          placeholder="Paste an email thread, a chat or your notes"
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            setRemoved(null);
          }}
        />
      </div>
      {removed ? (
        <p className="text-sm text-info">
          <Sparkles aria-hidden className="mr-1 inline size-4" />
          Tidied by AI{removed.length ? `: removed ${removed.join(", ")}` : ""}. Check it, then add it.
        </p>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="ai"
          size="sm"
          disabled={!text.trim() || tidy.isPending}
          onClick={() =>
            tidy.mutate(text, {
              onSuccess: (r) => {
                setText(r.text);
                if (!title.trim()) setTitle(r.title);
                setRemoved(r.removed ?? []);
              },
            })
          }
        >
          <Sparkles aria-hidden /> {tidy.isPending ? "Tidying…" : "Tidy with AI"}
        </Button>
        <AiProgress action={tidy} what="Tidying the text" />
        <Button
          type="button"
          variant="primary"
          size="sm"
          disabled={!text.trim() || save.isPending}
          onClick={() =>
            save.mutate(
              { title: title.trim() || "Pasted text", text, purpose: "brief" },
              {
                onSuccess: (f) => {
                  onSaved(f);
                  setTitle("");
                  setText("");
                  setRemoved(null);
                },
              },
            )
          }
        >
          <ClipboardPaste aria-hidden /> {save.isPending ? "Adding…" : "Add as an attachment"}
        </Button>
      </div>
      {tidy.error ?? save.error ? <ResultBox ok={false} title="Could not do that" note={(tidy.error ?? save.error)!.message} /> : null}
    </div>
  );
}
