"use client";

import { type Client, useClients, useCreateClient } from "@athena/api-client";
import { ChevronRight, Globe, Plus, UserPlus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { AppShell } from "@/components/app-shell";
import { ResultBox } from "@/components/result-box";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { UrlInput } from "@/components/url-input";
import { Label } from "@/components/ui/label";
import { SectionTitle } from "@/components/section-title";

function host(url: string | null | undefined) {
  if (!url) return null;
  try {
    return new URL(url).host.replace(/^www\./, "");
  } catch {
    return url;
  }
}

function AddClient({ onDone }: { onDone: () => void }) {
  const create = useCreateClient();
  const [f, setF] = useState({ name: "", website_url: "", instagram: "", facebook: "" });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });
  const website = f.website_url.trim();
  const fixedUrl = website && !/^https?:\/\//.test(website) ? `https://${website}` : website;
  return (
    <Card className="flex flex-col gap-4">
      <SectionTitle icon={UserPlus}>Add a client</SectionTitle>
      <form
        className="grid gap-4 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate(
            {
              name: f.name.trim(),
              website_url: fixedUrl || null,
              instagram: f.instagram.trim() || null,
              facebook: f.facebook.trim() || null,
              round_allowance: 2,
              round_outcome: "billable",
              client_review: "gate_2",
              auto_gate1: false,
              auto_gate1_hours: 24,
              auto_gate2: false,
              auto_regenerate: false,
            },
            { onSuccess: onDone },
          );
        }}
      >
        <div className="flex flex-col gap-2">
          <Label htmlFor="c-name">Client name</Label>
          <Input id="c-name" required value={f.name} onChange={set("name")} placeholder="Kampong Crumb" />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="c-web">Website</Label>
          <UrlInput id="c-web" value={f.website_url} onChange={set("website_url")} placeholder="kampongcrumb.sg" aria-label="Website" />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="c-ig">Instagram</Label>
          <UrlInput id="c-ig" kind="instagram" value={f.instagram} onChange={set("instagram")} placeholder="@kampongcrumb" aria-label="Instagram" />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="c-fb">Facebook</Label>
          <UrlInput id="c-fb" kind="facebook" value={f.facebook} onChange={set("facebook")} placeholder="facebook.com/kampongcrumb" aria-label="Facebook" />
        </div>
        <p className="text-sm text-muted sm:col-span-2">
          Next, Athena builds the client&apos;s brand library from the website, the social pages and any files you add.
        </p>
        <div className="flex flex-wrap gap-2 sm:col-span-2">
          <Button type="submit" variant="primary" disabled={!f.name.trim() || create.isPending}>
            {create.isPending ? "Adding…" : "Add client"}
          </Button>
          <Button type="button" variant="ghost" onClick={onDone}>
            Cancel
          </Button>
        </div>
        {create.error ? (
          <div className="sm:col-span-2">
            <ResultBox ok={false} title="Could not do that" note={create.error.message} />
          </div>
        ) : null}
      </form>
    </Card>
  );
}

function ClientCard({ c }: { c: Client }) {
  return (
    <Link href={`/clients/view/?id=${c.id}`} className="group block">
      <Card className="flex h-full items-center gap-4 transition-colors group-hover:border-accent-line">
        <span aria-hidden className="display grid size-12 shrink-0 place-items-center rounded-control bg-raised text-xl text-accent">
          {c.name.slice(0, 1)}
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium text-fg">{c.name}</p>
          <p className="flex items-center gap-1 truncate text-sm text-muted">
            {c.website_url ? (
              <>
                <Globe aria-hidden className="size-3.5" /> {host(c.website_url)}
              </>
            ) : (
              "No website yet"
            )}
            {c.instagram ? ` · ${c.instagram}` : ""}
          </p>
          <p className="text-sm text-muted">
            {c.files} file{c.files === 1 ? "" : "s"} · {c.round_allowance} revision rounds included
          </p>
        </div>
        <ChevronRight aria-hidden className="size-5 text-muted" />
      </Card>
    </Link>
  );
}

export default function ClientsPage() {
  const clients = useClients();
  const [adding, setAdding] = useState(false);
  return (
    <AppShell>
      {() => (
        <>
          <div className="flex flex-wrap items-end justify-between gap-3">
            <h1 className="display text-4xl sm:text-5xl">Clients</h1>
            {!adding ? (
              <Button variant="primary" onClick={() => setAdding(true)}>
                <Plus aria-hidden /> Add client
              </Button>
            ) : null}
          </div>
          {adding ? <AddClient onDone={() => setAdding(false)} /> : null}
          {clients.isError ? <ResultBox ok={false} title="Could not do that" note={clients.error.message} /> : null}
          {clients.data && clients.data.length === 0 && !adding ? (
            <Card>
              <p>No clients yet. Add the first one to start its brand library.</p>
            </Card>
          ) : null}
          <div className="grid gap-4 md:grid-cols-2">
            {clients.data?.map((c) => (
              <ClientCard key={c.id} c={c} />
            ))}
          </div>
        </>
      )}
    </AppShell>
  );
}
