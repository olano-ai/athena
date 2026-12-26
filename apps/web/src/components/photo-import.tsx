"use client";

import { type PhotoImportOut, type PhotoSuggestion, usePhotoImport } from "@athena/api-client";
import { ImageDown } from "lucide-react";
import { useState } from "react";

import { ListLoading } from "@/components/loading";
import { ResultBox } from "@/components/result-box";
import { Button, wrapOnPhone } from "@/components/ui/button";

const SOURCES: { key: PhotoSuggestion["source"]; label: string }[] = [
  { key: "instagram", label: "Instagram" },
  { key: "facebook", label: "Facebook" },
  { key: "website", label: "Website" },
];
const MAX_PICK = 40; // the API takes at most 40 photos per import

function summary(out: PhotoImportOut): string {
  const already = out.results.filter((r) => r.status === "already").length;
  const skipped = out.results.filter((r) => r.status === "skipped");
  const parts = [`${out.imported} imported`];
  if (already) parts.push(`${already} already in the library`);
  if (skipped.length) parts.push(`${skipped.length} skipped: ${[...new Set(skipped.map((r) => r.reason))].join(" ")}`);
  return parts.join(", ") + ".";
}

/** ADR-0069: photos Athena has seen on the client's website and connected accounts; staff pick and confirm rights. */
export function PhotoImport({ clientId }: { clientId: string }) {
  const [open, setOpen] = useState(false);
  const { suggestions, importPhotos } = usePhotoImport(clientId, open);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [rights, setRights] = useState(false);
  const [people, setPeople] = useState<"" | "yes" | "no">("");

  if (!open) {
    return (
      <div>
        <Button variant="secondary" size="sm" className={wrapOnPhone} onClick={() => setOpen(true)}>
          <ImageDown aria-hidden className="size-4" /> Find photos from the website and social accounts
        </Button>
      </div>
    );
  }

  const all = suggestions.data ?? [];
  const toggle = (url: string) =>
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(url)) next.delete(url);
      else if (next.size < MAX_PICK) next.add(url);
      return next;
    });
  const pickGroup = (items: PhotoSuggestion[], on: boolean) =>
    setPicked((prev) => {
      const next = new Set(prev);
      for (const s of items) {
        if (on && next.size >= MAX_PICK) break;
        if (on) next.add(s.url);
        else next.delete(s.url);
      }
      return next;
    });

  return (
    <section aria-label="Find photos" className="flex flex-col gap-4 rounded-control border border-line p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="text-sm text-muted">
          Photos Athena saw on the client&apos;s website and its connected Instagram and Facebook. Tick the ones to keep; only those are downloaded.
        </p>
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
          Close
        </Button>
      </div>
      {!suggestions.data && !suggestions.isError ? (
        <ListLoading label="Looking for the client's photos" />
      ) : suggestions.isError ? (
        <ResultBox ok={false} title="Could not list photos" note={suggestions.error.message} />
      ) : all.length === 0 ? (
        <ResultBox
          info="Nothing to suggest yet"
          note="Website photos appear once the brand library is built. Instagram and Facebook photos appear once the client's Page is connected under Publishing and the brand library is refreshed."
        />
      ) : (
        SOURCES.map(({ key, label }) => {
          const items = all.filter((s) => s.source === key);
          if (!items.length) return null;
          const fresh = items.filter((s) => !s.imported);
          const allOn = fresh.length > 0 && fresh.every((s) => picked.has(s.url));
          return (
            <div key={key} className="flex flex-col gap-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold">
                  {label} <span className="font-normal text-muted">({items.length})</span>
                </h3>
                {fresh.length ? (
                  <Button size="sm" variant="ghost" onClick={() => pickGroup(fresh, !allOn)}>
                    {allOn ? "Clear" : "Select all"}
                  </Button>
                ) : null}
              </div>
              <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
                {items.map((s) => {
                  const on = picked.has(s.url);
                  return (
                    <li key={s.url}>
                      <label
                        className={`flex cursor-pointer flex-col gap-1 rounded-control border p-1 text-xs ${on ? "border-accent" : "border-line"} ${s.imported ? "cursor-default opacity-60" : ""}`}
                      >
                        <span className="relative block aspect-square overflow-hidden rounded-control bg-sunken">
                          {/* eslint-disable-next-line @next/next/no-img-element -- a remote preview in a static export */}
                          <img src={s.url} alt={s.caption || `${label} photo`} loading="lazy" referrerPolicy="no-referrer" className="size-full object-cover" />
                          <input
                            type="checkbox"
                            className="absolute left-1 top-1 size-5"
                            checked={on}
                            disabled={s.imported}
                            onChange={() => toggle(s.url)}
                            aria-label={`Import ${s.caption || "this photo"}`}
                          />
                        </span>
                        <span className="line-clamp-2 text-muted">{s.imported ? "In the library" : s.caption || " "}</span>
                      </label>
                    </li>
                  );
                })}
              </ul>
            </div>
          );
        })
      )}
      {all.length ? (
        <div className="flex flex-col gap-3 border-t border-line pt-3">
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-0.5 size-4" checked={rights} onChange={(e) => setRights(e.target.checked)} />
            <span>The client owns or licensed the selected photos, and they may be used in its posts.</span>
          </label>
          <fieldset className="flex flex-wrap items-center gap-3 text-sm">
            <legend className="sr-only">Do the photos show people?</legend>
            <span className="text-muted">Show people?</span>
            {(
              [
                ["", "Not sure"],
                ["no", "No"],
                ["yes", "Yes"],
              ] as const
            ).map(([v, l]) => (
              <label key={v || "unsure"} className="flex items-center gap-1">
                <input type="radio" name={`people-${clientId}`} checked={people === v} onChange={() => setPeople(v)} />
                {l}
              </label>
            ))}
          </fieldset>
          <div className="flex flex-wrap items-center gap-3">
            <Button
              variant="primary"
              disabled={!picked.size || !rights || importPhotos.isPending}
              onClick={() =>
                importPhotos.mutate(
                  { urls: [...picked], rights_attested: true, shows_people: people === "" ? null : people === "yes" },
                  { onSuccess: () => setPicked(new Set()) },
                )
              }
            >
              {importPhotos.isPending ? `Importing ${picked.size}…` : picked.size ? `Import ${picked.size} photo${picked.size === 1 ? "" : "s"}` : "Import photos"}
            </Button>
            <span className="text-xs text-muted">
              {picked.size >= MAX_PICK ? `At most ${MAX_PICK} at a time.` : "No paid calls: the photos are downloaded and checked."}
            </span>
          </div>
        </div>
      ) : null}
      {importPhotos.data ? <ResultBox info="Photo import" note={summary(importPhotos.data)} /> : null}
      {importPhotos.error ? <ResultBox ok={false} title="Not imported" note={importPhotos.error.message} /> : null}
    </section>
  );
}
