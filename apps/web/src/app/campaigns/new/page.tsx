"use client";

import { type FileInfo, useCampaignFromBrief, useClient, useClients, useDeleteFile, useFiles, useTidyText, useUploadFile } from "@athena/api-client";
import { ArrowLeft, FileText, Images, Mail, Paperclip, Sparkles, Trash2, Upload } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useRef, useState } from "react";

import { AiProgress } from "@/components/ai-progress";
import { AppShell, ClientInitial } from "@/components/app-shell";
import { AREA, FIELD, MediaUpload, PastedTextBox, Section } from "@/components/brief-parts";
import { PageLoading } from "@/components/loading";
import { ResultBox } from "@/components/result-box";
import { SelectionBar } from "@/components/selection-bar";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/** A small delete button on one file, asking once before it deletes. */
function DeleteOne({ name, onDelete }: { name: string; onDelete: () => Promise<void> }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  return asking ? (
    <span className="absolute right-1 top-1 z-10 flex gap-1 rounded-control bg-surface p-1 shadow">
      <Button
        type="button"
        size="sm"
        variant="primary"
        disabled={busy}
        aria-label={`Yes, delete ${name}`}
        onClick={async () => {
          setBusy(true);
          try {
            await onDelete();
          } finally {
            setBusy(false);
            setAsking(false);
          }
        }}
      >
        {busy ? "…" : "Delete"}
      </Button>
      <Button type="button" size="sm" variant="ghost" onClick={() => setAsking(false)}>
        Keep
      </Button>
    </span>
  ) : (
    <Button type="button" size="sm" variant="secondary" className="absolute right-1 top-1 z-10 size-8 p-0" aria-label={`Delete ${name}`} onClick={() => setAsking(true)}>
      <Trash2 aria-hidden className="size-3.5" />
    </Button>
  );
}

function FileTick({ f, checked, onChange }: { f: FileInfo; checked: boolean; onChange: () => void }) {
  const Icon = f.kind === "email" ? Mail : FileText;
  return (
    <label className={`flex cursor-pointer items-start gap-2 rounded-control border p-3 text-sm ${checked ? "border-accent-line bg-accent-soft" : "border-line"}`}>
      <input type="checkbox" className="mt-1 accent-[var(--athena-accent)]" checked={checked} onChange={onChange} />
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-muted" />
      <span className="min-w-0">
        <span className="block break-words font-medium text-fg">{f.filename}</span>
        <span className="text-muted">{f.refs.length ? f.refs.join(", ") : "No text found in this file"}</span>
      </span>
    </label>
  );
}

/** "New campaign" from the sidebar: first, which client is it for? */
function ChooseClient() {
  const clients = useClients();
  return (
    <>
      <div className="flex flex-col gap-2">
        <h1 className="display text-4xl sm:text-5xl">New campaign</h1>
        <p className="text-muted">Which client is it for?</p>
      </div>
      {clients.data && clients.data.length === 0 ? (
        <ResultBox info="No clients yet" note="Add the client first: its website and brand files make its brand library." />
      ) : null}
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {(clients.data ?? []).map((c) => (
          <li key={c.id}>
            <Link
              href={`/campaigns/new/?client=${c.id}`}
              className="flex items-center gap-3 rounded-card border border-line bg-surface p-4 transition-colors hover:border-accent-line"
            >
              <ClientInitial name={c.name} size="md" />
              <span className="min-w-0">
                <b className="block truncate font-semibold">{c.name}</b>
                <span className="text-sm text-muted">{c.website_url ? new URL(c.website_url).hostname : "No website yet"}</span>
              </span>
            </Link>
          </li>
        ))}
        <li>
          <Link href="/clients/" className="flex h-full items-center gap-3 rounded-card border border-dashed border-line-strong p-4 text-muted hover:border-accent-line hover:text-fg">
            + Add a client
          </Link>
        </li>
      </ul>
    </>
  );
}

function NewCampaign() {
  const clientId = useSearchParams().get("client");
  const router = useRouter();
  const client = useClient(clientId);
  const files = useFiles(clientId);
  const upload = useUploadFile(clientId ?? "");
  const read = useCampaignFromBrief(clientId ?? "");
  const tidy = useTidyText(clientId ?? "");
  const del = useDeleteFile(clientId ?? "");
  const input = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const [tidied, setTidied] = useState<string[] | null>(null);
  const [name, setName] = useState("");
  const [chosen, setChosen] = useState<string[]>([]);
  const [assets, setAssets] = useState<string[]>([]);
  const [pasting, setPasting] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  if (!clientId) return <ChooseClient />;
  if (client.isError) return <ResultBox ok={false} title="Could not do that" note={client.error.message} />;
  const all = files.data ?? [];
  const docs = all.filter((f) => f.kind !== "image" && f.kind !== "video" && (f.purpose === "brief" || f.purpose === "feedback"));
  const media = all.filter((f) => (f.kind === "image" || f.kind === "video") && f.rights_attested);
  const toggle = (list: string[], set: (v: string[]) => void, id: string) => set(list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  // Delete the client's files one by one; whatever was deleted leaves the selection.
  const deleteFiles = async (ids: string[]) => {
    for (const id of ids) {
      await del.mutateAsync(id);
      setChosen((c) => c.filter((x) => x !== id));
      setAssets((a) => a.filter((x) => x !== id));
    }
  };

  return (
    <>
      <Link href={`/clients/view/?id=${clientId}`} className="flex w-fit items-center gap-1 text-sm text-muted hover:text-fg">
        <ArrowLeft aria-hidden className="size-4" /> {client.data?.name ?? "Client"}
      </Link>
      <div className="flex flex-col gap-2">
        <h1 className="display text-4xl sm:text-5xl">New campaign from a brief</h1>
        <p className="max-w-3xl text-muted">
          Give Athena everything the client sent: the message, any files, and the photos to use. It reads them into a brief, quotes where each detail came from, and
          lists what is missing as questions. You check everything before it is used.
        </p>
      </div>
      <form
        className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]"
        onSubmit={(e) => {
          e.preventDefault();
          read.mutate(
            { text, file_ids: chosen, asset_ids: assets, name: name.trim() || null },
            { onSuccess: (c) => router.push(`/campaigns/view/?id=${c.id}`) },
          );
        }}
      >
        <div className="flex flex-col gap-4">
          <Section icon={Mail} title="The brief" description="Paste the client's email, message or your notes from the call.">
            <textarea
              id="b-text"
              aria-label="The brief"
              rows={10}
              className={AREA}
              placeholder="Paste here. Email threads are fine: Tidy with AI removes signatures and quoted replies."
              value={text}
              onChange={(e) => {
                setText(e.target.value);
                setTidied(null);
              }}
            />
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="ai"
                size="sm"
                disabled={!text.trim() || tidy.isPending}
                onClick={() => tidy.mutate(text, { onSuccess: (r) => (setText(r.text), setTidied(r.removed ?? [])) })}
              >
                <Sparkles aria-hidden /> {tidy.isPending ? "Tidying…" : "Tidy with AI"}
              </Button>
              <AiProgress action={tidy} what="Tidying the text" />
              {tidied ? (
                <span className="text-sm text-info">Tidied{tidied.length ? `: removed ${tidied.join(", ")}` : ""}. Check it before reading.</span>
              ) : null}
            </div>
            {tidy.error ? <ResultBox ok={false} title="Could not tidy" note={tidy.error.message} /> : null}
          </Section>

          <Section
            icon={Paperclip}

            title="Attachments"
            description="PDF, PowerPoint, Word, emails (.eml), text files, or more pasted text."
            action={
              <Button type="button" variant="ghost" size="sm" onClick={() => setPasting(!pasting)} aria-expanded={pasting}>
                {pasting ? "Close" : "Add pasted text"}
              </Button>
            }
          >
            {pasting ? <PastedTextBox clientId={clientId} onSaved={(f) => (setChosen((c) => [...c, f.id]), setPasting(false))} /> : null}
            <SelectionBar
              what="attachments"
              ids={docs.map((f) => f.id)}
              selected={chosen}
              onSelect={(ids) => setChosen((c) => [...c.filter((x) => !docs.some((d) => d.id === x)), ...ids])}
              onDelete={deleteFiles}
              deleteNote="They are removed from this client's files for good."
            />
            {docs.length ? (
              <div className="grid gap-2 sm:grid-cols-2">
                {docs.map((f) => (
                  <div key={f.id} className="relative">
                    <FileTick f={f} checked={chosen.includes(f.id)} onChange={() => toggle(chosen, setChosen, f.id)} />
                    <DeleteOne name={f.filename} onDelete={() => deleteFiles([f.id])} />
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-sm text-muted">No brief files yet for this client.</p>
            )}
            <div>
              <Button type="button" variant="secondary" size="sm" onClick={() => input.current?.click()} disabled={upload.isPending}>
                <Upload aria-hidden /> {upload.isPending ? "Uploading…" : "Upload files"}
              </Button>
              <input
                ref={input}
                type="file"
                multiple
                className="sr-only"
                aria-label="Upload brief files"
                accept=".pdf,.pptx,.docx,.eml,.txt,.md,.csv"
                onChange={(e) => {
                  setUploadError(null);
                  Array.from(e.target.files ?? []).forEach((file) =>
                    upload.mutate(
                      { file, purpose: "brief" },
                      { onSuccess: (f) => setChosen((c) => [...c, f.id]), onError: (err) => setUploadError(`${file.name}: ${err.message}`) },
                    ),
                  );
                  e.target.value = "";
                }}
              />
            </div>
            {uploadError ? <ResultBox ok={false} title="Could not upload" note={uploadError} /> : null}
          </Section>
        </div>

        <div className="flex flex-col gap-4 lg:sticky lg:top-4">
          <Section icon={Images} title="Photos and videos" description="The products to promote, or references for the look. Used to make the posts.">
            <SelectionBar
              what="photos and videos"
              ids={media.map((f) => f.id)}
              selected={assets}
              onSelect={(ids) => setAssets((a) => [...a.filter((x) => !media.some((m) => m.id === x)), ...ids])}
              onDelete={deleteFiles}
              deleteNote="They are removed from this client's files and media library for good."
            />
            {media.length ? (
              <ul className="grid grid-cols-3 gap-2" aria-label="Photos and videos for this campaign">
                {media.map((f) => {
                  const on = assets.includes(f.id);
                  return (
                    <li key={f.id} className="relative">
                      <DeleteOne name={f.filename} onDelete={() => deleteFiles([f.id])} />
                      <label className={`flex cursor-pointer flex-col gap-1 rounded-control border p-1 ${on ? "border-accent-line bg-accent-soft" : "border-line"}`}>
                        {f.thumb_url ? (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img src={f.thumb_url} alt="" className="aspect-square w-full rounded-control bg-sunken object-cover" />
                        ) : (
                          <span className="grid aspect-square w-full place-items-center rounded-control bg-sunken text-xs text-muted">{f.kind}</span>
                        )}
                        <span className="flex items-center gap-1 text-xs">
                          <input type="checkbox" className="accent-[var(--athena-accent)]" checked={on} onChange={() => toggle(assets, setAssets, f.id)} />
                          <span className="truncate">{f.filename}</span>
                        </span>
                      </label>
                    </li>
                  );
                })}
              </ul>
            ) : null}
            <MediaUpload clientId={clientId} onAdded={(f) => setAssets((a) => [...a, f.id])} />
          </Section>

          <Section icon={FileText} title="Name and read">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="b-name">Campaign name (optional)</Label>
              <Input id="b-name" className={FIELD} value={name} onChange={(e) => setName(e.target.value)} placeholder="Taken from the brief if empty" />
            </div>
            <Button type="submit" variant="ai" size="lg" disabled={read.isPending || (!text.trim() && chosen.length === 0)}>
              <Sparkles aria-hidden /> {read.isPending ? "Processing the brief…" : "Process the brief with AI"}
            </Button>
            <AiProgress action={read} what="Processing the brief with AI" />
            {read.isPending ? (
              <span role="status" className="text-sm text-muted">
                This usually takes 10 to 40 seconds.
              </span>
            ) : (
              <span className="text-sm text-muted">
                {chosen.length} attachment{chosen.length === 1 ? "" : "s"} and {assets.length} photo{assets.length === 1 ? "" : "s"} or video{assets.length === 1 ? "" : "s"} chosen.
              </span>
            )}
            {read.error ? <ResultBox ok={false} title="Could not read the brief" note={read.error.message} /> : null}
          </Section>
        </div>
      </form>
    </>
  );
}

export default function NewCampaignPage() {
  return (
    <AppShell>
      {() => (
        <Suspense fallback={<PageLoading label="Getting the brief form ready" />}>
          <NewCampaign />
        </Suspense>
      )}
    </AppShell>
  );
}
