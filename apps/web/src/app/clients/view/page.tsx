"use client";

import {
  type Client,
  type FileInfo,
  type FilePurpose,
  useApi,
  useBrandLibrary,
  useCampaigns,
  useDeletedCampaigns,
  useRestoreCampaign,
  useClient,
  useDeleteFile,
  useFiles,
  useUpdateClient,
  useUpdateFile,
  usePeople,
  usePosts,
  useUploadFile,
} from "@athena/api-client";
import { ArrowLeft, BookMarked, ChevronRight, ExternalLink, FileText, Film, FolderOpen, Image as ImageIcon, Images, Info, LayoutGrid, Mail, Megaphone, Presentation, Trash2, Upload } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { type ChangeEvent, Suspense, useRef, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { useAssistantPage } from "@/components/assistant";
import { AutoMode } from "@/components/auto-mode";
import { LayoutKitCard } from "@/components/layout-kit";
import { type Link as SourceLinkRow, LinksEditor } from "@/components/links-editor";
import { MetaConnectionCard } from "@/components/meta-connection";
import { CompetitorsCard } from "@/components/competitors";
import { OutOfDate } from "@/components/out-of-date";
import { PhotoImport } from "@/components/photo-import";
import { ListLoading, PageLoading } from "@/components/loading";
import { ResultBox } from "@/components/result-box";
import { BrandBuildProgress } from "@/components/run-steps";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { UrlInput } from "@/components/url-input";
import { Label } from "@/components/ui/label";
import { SectionTitle } from "@/components/section-title";

const PURPOSES: { value: FilePurpose; label: string; hint: string }[] = [
  { value: "brief", label: "A client brief", hint: "PDF, PowerPoint, Word, an email or text" },
  { value: "feedback", label: "Client feedback", hint: "An email or a marked-up PDF or PowerPoint" },
  { value: "brand", label: "Brand material", hint: "Brand guidelines, logos, menus, price lists" },
  { value: "media", label: "Photos and videos", hint: "For the media library; confirm the client owns them" },
];

const OUTCOMES = [
  { value: "include", label: "Include it (goodwill)" },
  { value: "billable", label: "Note it as billable" },
  { value: "admin", label: "Ask an admin" },
  { value: "decline", label: "Decline and reply" },
] as const;

const KIND_ICON = { pdf: FileText, pptx: Presentation, docx: FileText, email: Mail, text: FileText, image: ImageIcon, video: Film };

function size(n: number) {
  return n > 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
}

const LANGUAGES = [
  { value: "zh", label: "Chinese" },
  { value: "ms", label: "Malay" },
  { value: "ta", label: "Tamil" },
] as const;

/** ADR-0042: tick the staff who hold one review stage for this client. */
function HolderPicker({ legend, chosen, onChange }: { legend: string; chosen: string[]; onChange: (ids: string[]) => void }) {
  const people = usePeople();
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="text-sm">{legend}</legend>
      {people.isPending ? <p className="text-sm text-muted">Loading the team…</p> : null}
      {people.error ? <p className="text-sm text-muted">Could not load the team: {people.error.message}</p> : null}
      <div className="flex flex-wrap gap-x-4 gap-y-2">
        {(people.data ?? []).map((p) => (
          <label key={p.id} className="flex min-h-11 items-center gap-2 text-sm">
            <input
              type="checkbox"
              className="accent-[var(--athena-accent)]"
              checked={chosen.includes(p.id)}
              onChange={(e) => onChange(e.target.checked ? [...chosen, p.id] : chosen.filter((x) => x !== p.id))}
            />
            {p.display_name}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function Profile({ c }: { c: Client }) {
  const update = useUpdateClient(c.id);
  const [f, setF] = useState({
    name: c.name,
    website_url: c.website_url ?? "",
    instagram: c.instagram ?? "",
    facebook: c.facebook ?? "",
    notes: c.notes ?? "",
    round_allowance: c.round_allowance,
    round_outcome: c.round_outcome,
    client_review: c.client_review ?? "gate_2",
    languages: c.languages ?? [],
    links: (c.links ?? []).map((l) => ({ platform: l.platform ?? "other", url: l.url, label: l.label ?? "", note: l.note ?? "" })) as SourceLinkRow[],
    stage_assignees: { internal: c.stage_assignees?.internal ?? [], client: c.stage_assignees?.client ?? [] },
  });
  const [saved, setSaved] = useState(false);
  const field = (k: "name" | "website_url" | "instagram" | "facebook", label: string, id: string) => {
    const props = {
      id,
      value: f[k],
      onChange: (e: ChangeEvent<HTMLInputElement>) => {
        setSaved(false);
        setF({ ...f, [k]: e.target.value });
      },
    };
    return (
      <div className="flex flex-col gap-2">
        <Label htmlFor={id}>{label}</Label>
        {k === "name" ? <Input {...props} /> : <UrlInput {...props} aria-label={label} kind={k === "website_url" ? "web" : k} />}
      </div>
    );
  };
  return (
    <Card className="flex flex-col gap-4">
      <SectionTitle icon={Info}>Details</SectionTitle>
      <form
        className="grid gap-4 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          const url = f.website_url.trim();
          update.mutate(
            {
              name: f.name.trim(),
              website_url: url ? (/^https?:\/\//.test(url) ? url : `https://${url}`) : null,
              instagram: f.instagram.trim() || null,
              facebook: f.facebook.trim() || null,
              notes: f.notes.trim() || null,
              round_allowance: f.round_allowance,
              round_outcome: f.round_outcome,
              client_review: f.client_review,
              languages: f.languages,
              links: f.links.filter((l) => l.url.trim().length >= 3),
              stage_assignees: f.stage_assignees,
            },
            { onSuccess: () => setSaved(true) },
          );
        }}
      >
        {field("name", "Client name", "p-name")}
        {field("website_url", "Website", "p-web")}
        {field("instagram", "Instagram", "p-ig")}
        {field("facebook", "Facebook", "p-fb")}
        <div className="flex flex-col gap-2">
          <Label htmlFor="p-rounds">Revision rounds included per campaign</Label>
          <Input
            id="p-rounds"
            type="number"
            min={0}
            max={20}
            value={f.round_allowance}
            onChange={(e) => {
              setSaved(false);
              setF({ ...f, round_allowance: Number(e.target.value) });
            }}
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="p-outcome">Beyond that, by default</Label>
          <select
            id="p-outcome"
            className="h-11 rounded-control border border-line-strong bg-sunken px-3 text-base text-fg"
            value={f.round_outcome}
            onChange={(e) => {
              setSaved(false);
              setF({ ...f, round_outcome: e.target.value as Client["round_outcome"] });
            }}
          >
            {OUTCOMES.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-2 sm:col-span-2">
          <Label htmlFor="p-review">What the client reviews</Label>
          <select
            id="p-review"
            className="h-11 w-full min-w-0 max-w-full rounded-control border border-line-strong bg-sunken px-3 text-base text-fg"
            value={f.client_review}
            onChange={(e) => {
              setSaved(false);
              setF({ ...f, client_review: e.target.value as NonNullable<Client["client_review"]> });
            }}
          >
            <option value="gate_2">Finished posts (Gate 2)</option>
            <option value="gate_1_and_2">Plan and finished posts</option>
            <option value="none">Nothing, the team approves</option>
          </select>
        </div>
        <fieldset className="flex flex-col gap-3 sm:col-span-2" aria-describedby="p-holders-note">
          <legend className="text-sm font-medium">Who holds the review</legend>
          <p id="p-holders-note" className="text-xs text-muted">
            They see &ldquo;Waiting for&rdquo; their name on the campaign and in the queue, and the reminders go to them and the admins. Nobody ticked means anyone at the agency.
          </p>
          <HolderPicker
            legend="The team's check"
            chosen={f.stage_assignees.internal}
            onChange={(internal) => {
              setSaved(false);
              setF({ ...f, stage_assignees: { ...f.stage_assignees, internal } });
            }}
          />
          {f.client_review !== "none" ? (
            <HolderPicker
              legend="Chasing the client's review"
              chosen={f.stage_assignees.client}
              onChange={(client) => {
                setSaved(false);
                setF({ ...f, stage_assignees: { ...f.stage_assignees, client } });
              }}
            />
          ) : null}
        </fieldset>
        <fieldset className="flex flex-col gap-2 sm:col-span-2">
          <legend className="text-sm font-medium">Also posts in (besides English)</legend>
          <div className="flex flex-wrap gap-4">
            {LANGUAGES.map((l) => (
              <label key={l.value} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="accent-[var(--athena-accent)]"
                  checked={f.languages.includes(l.value)}
                  onChange={(e) => {
                    setSaved(false);
                    setF({ ...f, languages: e.target.checked ? [...f.languages, l.value] : f.languages.filter((x) => x !== l.value) });
                  }}
                />
                {l.label}
              </label>
            ))}
          </div>
          <p className="text-xs text-muted">Campaigns offer to adapt every post into these, as well as any language the brief asks for.</p>
        </fieldset>
        <fieldset className="flex flex-col gap-2 sm:col-span-2">
          <legend className="text-sm font-medium">Other links</legend>
          <p className="text-xs text-muted">TikTok, Xiaohongshu, LinkedIn, YouTube, a shop or a second website: anything that helps understand the client.</p>
          <LinksEditor
            id="p-add-link"
            what="the client"
            links={f.links}
            onChange={(links) => {
              setSaved(false);
              setF({ ...f, links });
            }}
          />
        </fieldset>
        <div className="flex flex-col gap-2 sm:col-span-2">
          <Label htmlFor="p-notes">Notes</Label>
          <textarea
            id="p-notes"
            rows={3}
            className="rounded-control border border-line-strong bg-sunken px-3 py-2 text-base text-fg"
            value={f.notes}
            onChange={(e) => {
              setSaved(false);
              setF({ ...f, notes: e.target.value });
            }}
          />
        </div>
        <div className="flex flex-wrap items-center gap-3 sm:col-span-2">
          <Button type="submit" variant="primary" disabled={update.isPending}>
            {update.isPending ? "Saving…" : "Save details"}
          </Button>
          {saved ? <span className="text-sm text-ok">Saved.</span> : null}
        </div>
        {update.error ? (
          <div className="sm:col-span-2">
            <ResultBox ok={false} title="Could not do that" note={update.error.message} />
          </div>
        ) : null}
      </form>
    </Card>
  );
}

function FileRow({ f, clientId }: { f: FileInfo; clientId: string }) {
  const api = useApi();
  const del = useDeleteFile(clientId);
  const [open, setOpen] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const Icon = KIND_ICON[f.kind];
  return (
    <li className="flex flex-col gap-2 border-t border-line py-3 first:border-t-0 first:pt-0">
      <div className="flex flex-wrap items-start gap-3">
        <Icon aria-hidden className="mt-0.5 size-5 shrink-0 text-muted" />
        <div className="min-w-0 flex-1 basis-48">
          <p className="break-words font-medium text-fg">{f.filename}</p>
          <p className="text-sm text-muted">
            {PURPOSES.find((p) => p.value === f.purpose)?.label} · {size(f.size)}
            {f.refs.length ? ` · ${f.refs.length} part${f.refs.length === 1 ? "" : "s"} read` : ""} · {f.uploaded_by}
          </p>
        </div>
        <div className="ml-auto flex shrink-0 flex-wrap justify-end gap-1">
          {f.preview ? (
            <Button size="sm" variant="ghost" onClick={() => setOpen(!open)} aria-expanded={open}>
              {open ? "Hide text" : "Text"}
            </Button>
          ) : null}
          <Button
            size="sm"
            variant="ghost"
            aria-label={`Open ${f.filename}`}
            onClick={async () => {
              // Open the tab while the click still counts as the user's, then point it at the signed link.
              const tab = window.open("", "_blank");
              if (tab) tab.opener = null;
              const url = await api.fileUrl(f.id);
              if (tab) tab.location.href = url;
              else window.location.href = url;
            }}
          >
            <ExternalLink aria-hidden />
          </Button>
          <Button size="sm" variant="ghost" aria-label={`Delete ${f.filename}`} onClick={() => setConfirm(true)} disabled={confirm}>
            <Trash2 aria-hidden />
          </Button>
        </div>
      </div>
      {confirm ? (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span>Delete {f.filename}? It is removed from Athena.</span>
          <Button size="sm" variant="secondary" onClick={() => del.mutate(f.id)} disabled={del.isPending}>
            Yes, delete it
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setConfirm(false)}>
            Keep it
          </Button>
        </div>
      ) : null}
      {open ? (
        <div className="rounded-control border border-line bg-sunken p-3 text-sm">
          <p className="mb-1 text-muted">Read from: {f.refs.join(", ")}</p>
          <p className="whitespace-pre-wrap text-fg">{f.preview}…</p>
        </div>
      ) : null}
    </li>
  );
}

function Files({ clientId }: { clientId: string }) {
  const files = useFiles(clientId);
  const upload = useUploadFile(clientId);
  const input = useRef<HTMLInputElement>(null);
  const [purpose, setPurpose] = useState<FilePurpose>("brief");
  const [rights, setRights] = useState(false);
  const [people, setPeople] = useState(false);
  const [consent, setConsent] = useState(false);
  const [drag, setDrag] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const media = purpose === "media";

  const send = (list: FileList | null) => {
    if (!list) return;
    setDone(null);
    Array.from(list).forEach((file) =>
      upload.mutate(
        { file, purpose, rightsAttested: media ? rights : false, showsPeople: media ? people : null, peopleConsent: media && people && consent },
        { onSuccess: (r) => setDone(r.refs.length ? `Added ${r.filename}: read ${r.refs.join(", ")}.` : `Added ${r.filename}.`) },
      ),
    );
  };

  return (
    <Card className="flex flex-col gap-4">
      <SectionTitle icon={FolderOpen}>Files</SectionTitle>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-sm text-muted">What are you adding?</legend>
        <div className="grid gap-2 sm:grid-cols-2">
          {PURPOSES.map((p) => (
            <label
              key={p.value}
              className={`flex cursor-pointer items-start gap-2 rounded-control border p-3 text-sm ${purpose === p.value ? "border-accent-line bg-accent-soft" : "border-line"}`}
            >
              <input
                type="radio"
                name="purpose"
                className="mt-1 accent-[var(--athena-accent)]"
                checked={purpose === p.value}
                onChange={() => setPurpose(p.value)}
              />
              <span>
                <span className="block font-medium text-fg">{p.label}</span>
                <span className="text-muted">{p.hint}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      {media ? (
        <div className="flex flex-col gap-2 text-sm">
          <label className="flex items-start gap-2">
            <input type="checkbox" className="mt-1 accent-[var(--athena-accent)]" checked={rights} onChange={(e) => setRights(e.target.checked)} />
            The client owns these photos or videos, or has a licence to use them in its marketing.
          </label>
          <label className="flex items-start gap-2">
            <input type="checkbox" className="mt-1 accent-[var(--athena-accent)]" checked={people} onChange={(e) => setPeople(e.target.checked)} />
            Some show people who can be recognised.
          </label>
          {people ? (
            <label className="ml-6 flex items-start gap-2">
              <input type="checkbox" className="mt-1 accent-[var(--athena-accent)]" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
              The people shown agreed to AI-edited or animated versions. Without this, these photos are only cropped and laid out.
            </label>
          ) : null}
        </div>
      ) : null}
      <div
        className={`flex flex-col items-center gap-3 rounded-card border-2 border-dashed p-6 text-center ${drag ? "border-accent bg-accent-soft" : "border-line-strong"}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          if (!media || rights) send(e.dataTransfer.files);
        }}
      >
        <Upload aria-hidden className="size-6 text-muted" />
        <p className="text-sm text-muted">Drop files here, or</p>
        <Button type="button" onClick={() => input.current?.click()} disabled={upload.isPending || (media && !rights)}>
          {upload.isPending ? "Uploading…" : "Choose files"}
        </Button>
        <input
          ref={input}
          type="file"
          multiple
          className="sr-only"
          aria-label="Choose files to upload"
          accept=".pdf,.pptx,.docx,.eml,.txt,image/*,video/*"
          onChange={(e) => {
            send(e.target.files);
            e.target.value = "";
          }}
        />
        {media && !rights ? <p className="text-sm text-warn">Confirm the client owns them first.</p> : null}
      </div>
      {done ? <ResultBox ok={true} title="Done" note={done} /> : null}
      {upload.error ? <ResultBox ok={false} title="Could not do that" note={upload.error.message} /> : null}
      {files.data && files.data.length ? (
        <ul className="flex flex-col">
          {files.data.map((f) => (
            <FileRow key={f.id} f={f} clientId={clientId} />
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted">No files yet.</p>
      )}
    </Card>
  );
}

function BrandSummary({ clientId }: { clientId: string }) {
  const lib = useBrandLibrary(clientId);
  const v = lib.data;
  const state = v?.build?.state;
  const status = v?.confirmed
    ? `Version ${v.version}, confirmed by ${v.confirmed_by}`
    : state === "awaiting_review"
      ? "Ready for you to check"
      : state === "failed"
        ? "The last build stopped"
        : state
          ? "Building…"
          : "Not built yet";
  return (
    <Card className="flex flex-wrap items-center gap-4">
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <SectionTitle icon={BookMarked}>Brand library</SectionTitle>
        <p className={`text-sm ${state === "awaiting_review" || state === "failed" ? "text-warn" : "text-muted"}`}>{status}</p>
        {state && !v?.confirmed && state !== "awaiting_review" ? (
          <div className="mt-2">
            <BrandBuildProgress clientId={clientId} />
          </div>
        ) : null}
        {v?.confirmed ? (
          <ul className="mt-1 flex gap-1.5" aria-label="Brand colours">
            {v.confirmed.brand_kit.colours.slice(0, 6).map((c) => (
              <li key={c.hex} className="size-5 rounded-full border border-line" style={{ background: c.hex }} title={`${c.role} ${c.hex}`}>
                <span className="sr-only">{`${c.role} ${c.hex}`}</span>
              </li>
            ))}
          </ul>
        ) : null}
      </div>
      <Button asChild variant={v?.confirmed ? "secondary" : "primary"}>
        <Link href={`/clients/brand/?id=${clientId}`}>{v?.confirmed ? "Open" : state === "awaiting_review" ? "Check it" : "Build it"}</Link>
      </Button>
    </Card>
  );
}

function MediaTile({ f, clientId }: { f: FileInfo; clientId: string }) {
  const update = useUpdateFile(clientId);
  const [tags, setTags] = useState((f.tags ?? []).join(", "));
  const [offering, setOffering] = useState(f.offering ?? "");
  const [agreed, setAgreed] = useState(f.people_consent ?? false);
  const save = (body: { tags?: string[]; offering?: string | null; people_consent?: boolean }) => update.mutate({ id: f.id, body });
  return (
    <li className="flex flex-col gap-2 rounded-control border border-line p-2">
      {f.thumb_url ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={f.thumb_url} alt={f.filename} className="aspect-square w-full rounded-control bg-sunken object-cover" />
      ) : (
        <div className="grid aspect-square w-full place-items-center rounded-control bg-sunken text-sm text-muted">
          {f.kind === "video" ? <Film aria-hidden className="size-6" /> : null}
          <span className="sr-only">{f.filename}</span>
        </div>
      )}
      <p className="truncate text-xs text-muted" title={f.filename}>
        {f.filename}
        {f.shows_people ? " · shows people" : ""}
      </p>
      {f.shows_people ? (
        <label className="flex items-start gap-2 text-xs">
          <input
            type="checkbox"
            className="mt-0.5 accent-[var(--athena-accent)]"
            checked={agreed}
            onChange={(e) => {
              setAgreed(e.target.checked);
              save({ people_consent: e.target.checked });
            }}
          />
          The people shown agreed to AI edits and video
        </label>
      ) : null}
      <Input
        aria-label={`Tags for ${f.filename}`}
        placeholder="Tags, e.g. shopfront, hamper"
        className="h-9 text-sm"
        value={tags}
        onChange={(e) => setTags(e.target.value)}
        onBlur={() => save({ tags: tags.split(",").map((s) => s.trim()).filter(Boolean) })}
      />
      <Input
        aria-label={`Product or service in ${f.filename}`}
        placeholder="Product or service shown"
        className="h-9 text-sm"
        list={`offerings-${clientId}`}
        value={offering}
        onChange={(e) => setOffering(e.target.value)}
        onBlur={() => save({ offering: offering.trim() || null })}
      />
      {update.isSuccess ? <span className="text-xs text-ok">Saved</span> : null}
      {f.kind === "image" ? (
        <Button asChild variant="secondary" size="sm">
          <Link href={`/posts/new/?client=${clientId}&file=${f.id}`}>Make a post</Link>
        </Button>
      ) : null}
    </li>
  );
}

function Posts({ clientId }: { clientId: string }) {
  const posts = usePosts(clientId);
  if (!posts.data?.length) return null;
  return (
    <Card className="flex flex-col gap-4">
      <SectionTitle icon={LayoutGrid}>Posts</SectionTitle>
      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
        {posts.data.map((p) => {
          const cover = p.items.find((i) => i.url);
          return (
            <li key={p.id}>
              <Link href={`/posts/view/?id=${p.id}`} className="flex flex-col gap-1.5 rounded-control border border-line p-2 hover:border-accent-line">
                {cover?.url ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={cover.url} alt="" className="aspect-square w-full rounded-control object-cover" />
                ) : (
                  <div className="aspect-square w-full rounded-control bg-sunken" />
                )}
                <span className="truncate text-sm font-medium">{p.headline}</span>
                <span className="text-xs text-muted">
                  {p.items.length} format{p.items.length === 1 ? "" : "s"} · {p.state === "approved" ? "approved" : p.state === "review" ? "to review" : "in progress"}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

function MediaLibrary({ clientId }: { clientId: string }) {
  const files = useFiles(clientId);
  const lib = useBrandLibrary(clientId);
  const media = (files.data ?? []).filter((f) => f.purpose === "media");
  const offerings = (lib.data?.confirmed ?? lib.data?.draft)?.offerings.map((o) => o.name) ?? [];
  return (
    <Card className="flex flex-col gap-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex flex-col gap-1">
          <SectionTitle icon={Images}>Media library</SectionTitle>
          <p className="text-sm text-muted">
            The client&apos;s own photos and videos. Athena proposes them before generating anything (tag them so it can find them).
          </p>
        </div>
        <Button asChild variant="secondary">
          <Link href={`/posts/new/?client=${clientId}`}>Make a post{media.length ? "" : " from an idea"}</Link>
        </Button>
      </div>
      <PhotoImport clientId={clientId} />
      <datalist id={`offerings-${clientId}`}>
        {offerings.map((o) => (
          <option key={o} value={o} />
        ))}
      </datalist>
      {media.length ? (
        <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {media.map((f) => (
            <MediaTile key={f.id} f={f} clientId={clientId} />
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted">No photos yet. Find them on the client&apos;s website and social accounts above, or add them in Files below, as “Photos and videos”.</p>
      )}
    </Card>
  );
}

function Campaigns({ clientId }: { clientId: string }) {
  const campaigns = useCampaigns(clientId);
  return (
    <Card className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <SectionTitle icon={Megaphone}>Campaigns</SectionTitle>
        <Button asChild variant="primary">
          <Link href={`/campaigns/new/?client=${clientId}`}>New campaign from a brief</Link>
        </Button>
      </div>
      {!campaigns.data && !campaigns.isError ? (
        <ListLoading label="Loading this client's campaigns" />
      ) : campaigns.data && campaigns.data.length ? (
        <ul className="flex flex-col">
          {campaigns.data.map((c) => (
            <li key={c.id} className="border-t border-line first:border-t-0">
              <Link href={`/campaigns/view/?id=${c.id}`} className="flex items-center gap-3 py-3 hover:text-accent">
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{c.name}</span>
                  <span className={`text-sm ${c.status === "briefed" ? "text-muted" : "text-warn"}`}>
                    {c.status === "briefed" ? "Brief confirmed" : "Brief to check"}
                  </span>
                </span>
                <ChevronRight aria-hidden className="size-5 text-muted" />
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted">No campaigns yet. Start one from the client&apos;s brief: paste it or upload the PDF, PowerPoint, Word or email.</p>
      )}
      <DeletedCampaigns clientId={clientId} />
    </Card>
  );
}

function DeletedCampaigns({ clientId }: { clientId: string }) {
  const [open, setOpen] = useState(false);
  const deleted = useDeletedCampaigns(clientId, open);
  const restore = useRestoreCampaign();
  return (
    <div className="border-t border-line pt-3">
      <Button variant="ghost" size="sm" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? "Hide deleted campaigns" : "Deleted campaigns"}
      </Button>
      {open ? (
        deleted.data?.length ? (
          <ul className="mt-2 flex flex-col">
            {deleted.data.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center gap-3 border-t border-line py-2 first:border-t-0">
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-muted line-through">{c.name}</span>
                  <span className="text-xs text-muted">deleted by {c.deleted_by}</span>
                </span>
                <Button size="sm" variant="secondary" disabled={restore.isPending} onClick={() => restore.mutate(c.id)}>
                  Restore
                </Button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-2 text-sm text-muted">{deleted.isLoading ? "Looking for deleted campaigns…" : "No deleted campaigns."}</p>
        )
      ) : null}
    </div>
  );
}

function ClientView() {
  const id = useSearchParams().get("id");
  useAssistantPage({ clientId: id });
  const client = useClient(id);
  if (!id) return <ResultBox ok={false} title="Could not do that" note="No client was chosen." />;
  if (client.isError) return <ResultBox ok={false} title="Could not do that" note={client.error.message} />;
  if (!client.data) return <PageLoading label="Opening the client" />;
  const c = client.data;
  return (
    <>
      <Link href="/clients/" className="flex w-fit items-center gap-1 text-sm text-muted hover:text-fg">
        <ArrowLeft aria-hidden className="size-4" /> All clients
      </Link>
      <h1 className="display text-4xl sm:text-5xl">{c.name}</h1>
      <BrandSummary clientId={c.id} />
      <OutOfDate clientId={c.id} />
      <Campaigns clientId={c.id} />
      <MediaLibrary clientId={c.id} />
      <Posts clientId={c.id} />
      <LayoutKitCard clientId={c.id} />
      <MetaConnectionCard clientId={c.id} />
      <CompetitorsCard clientId={c.id} />
      <AutoMode c={c} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Profile key={c.id} c={c} />
        <Files clientId={c.id} />
      </div>
    </>
  );
}

export default function ClientPage() {
  return (
    <AppShell>
      {() => (
        <Suspense fallback={<PageLoading label="Opening the client" />}>
          <ClientView />
        </Suspense>
      )}
    </AppShell>
  );
}
