"use client";

import { type LayoutKitView, useLayoutKit } from "@athena/api-client";
import { LayoutTemplate } from "lucide-react";
import { useState } from "react";

import { ResultBox } from "@/components/result-box";
import { SectionTitle } from "@/components/section-title";
import { Button, wrapOnPhone } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

type Kit = LayoutKitView["kit"];
const FORMATS = [
  ["single_image", "Single posts"],
  ["carousel", "Carousels"],
  ["story_sequence", "Story sequences"],
] as const;

function Editor({ v, save }: { v: LayoutKitView; save: ReturnType<typeof useLayoutKit>["save"] }) {
  const [kit, setKit] = useState<Kit>(v.kit);
  // Previews are drawn by a browser on the server: only when asked, so opening a client stays quick.
  const [previews, setPreviews] = useState(false);
  const families = v.families ?? [];
  const excluded = new Set(kit.excluded ?? []);
  const used = families.filter((f) => !excluded.has(f.name));
  const toggle = (name: string) => {
    const next = new Set(excluded);
    if (next.has(name)) next.delete(name);
    else next.add(name);
    const defaults = Object.fromEntries(Object.entries(kit.defaults ?? {}).filter(([, f]) => !next.has(f)));
    setKit({ ...kit, excluded: [...next], defaults, signature: kit.signature && next.has(kit.signature) ? null : kit.signature });
  };
  return (
    <div className="flex flex-col gap-3">
      {!previews ? (
        <div>
          <Button size="sm" variant="ghost" className={wrapOnPhone} onClick={() => setPreviews(true)}>
            Show each template with this client&apos;s brand
          </Button>
        </div>
      ) : null}
      <ul className="grid gap-2 sm:grid-cols-2">
        {families.map((f) => (
          <li key={f.name} className="flex min-w-0 items-start gap-3 rounded-control border border-line p-2">
            {/* ADR-0040: the template with this client's colours, fonts and logo, rendered free, on request */}
            {previews ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={`/api/clients/${v.client_id}/layout-kit/preview/${f.name}?ratio=${f.ratios.includes("4:5") ? "4:5" : f.ratios[0]}`}
                alt={`${f.label} with this client's brand`}
                loading="lazy"
                className="aspect-[4/5] w-16 shrink-0 rounded-control bg-sunken object-cover motion-safe:animate-pulse [&[data-loaded]]:animate-none"
                onLoad={(e) => e.currentTarget.setAttribute("data-loaded", "")}
              />
            ) : null}
            <input
              id={`kit-${f.name}`}
              type="checkbox"
              className="mt-1 accent-[var(--athena-accent)]"
              checked={!excluded.has(f.name)}
              onChange={() => toggle(f.name)}
            />
            <label htmlFor={`kit-${f.name}`} className="flex min-w-0 flex-col">
              <span className="text-sm font-medium">{f.label}</span>
              <span className="text-xs text-muted">
                {f.ratios.join(", ")} · {f.used_this_month ? `${f.used_this_month} this month` : "not used this month"}
              </span>
            </label>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-4">
        {FORMATS.map(([fmt, label]) => (
          <label key={fmt} className="flex flex-col gap-1 text-sm">
            Default for {label.toLowerCase()}
            <select
              className="h-9 rounded-control border border-line bg-sunken px-2"
              value={kit.defaults?.[fmt] ?? ""}
              onChange={(e) => setKit({ ...kit, defaults: { ...kit.defaults, [fmt]: e.target.value } })}
            >
              <option value="">Athena chooses</option>
              {used.map((f) => (
                <option key={f.name} value={f.name}>
                  {f.label}
                </option>
              ))}
            </select>
          </label>
        ))}
        <label className="flex flex-col gap-1 text-sm">
          Signature template
          <select
            className="h-9 rounded-control border border-line bg-sunken px-2"
            value={kit.signature ?? ""}
            onChange={(e) => setKit({ ...kit, signature: e.target.value || null })}
          >
            <option value="">None</option>
            {used.map((f) => (
              <option key={f.name} value={f.name}>
                {f.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <DesignerCss v={v} kit={kit} setKit={setKit} />
      <p className="text-xs text-muted">
        No template is used on more than {Math.round((v.max_share ?? 0.4) * 100)}% of a network&apos;s posts in a month, except the signature. Posts already made keep their template.
      </p>
      <div>
        <Button
          variant="secondary"
          disabled={save.isPending || !used.length}
          onClick={() =>
            save.mutate({
              ...kit,
              defaults: Object.fromEntries(Object.entries(kit.defaults ?? {}).filter(([, f]) => Boolean(f))),
            })
          }
        >
          {save.isPending ? "Saving…" : "Save the kit"}
        </Button>
      </div>
    </div>
  );
}

/**
 * A designer adapts a template for this client with extra CSS (ADR-0040), checked on save: it may only
 * restyle (no imports or outside links). Preview renders it on a neutral plate with the client's brand.
 */
function DesignerCss({ v, kit, setKit }: { v: LayoutKitView; kit: Kit; setKit: (k: Kit) => void }) {
  const families = v.families ?? [];
  const [name, setName] = useState(families[0]?.name ?? "");
  const [shown, setShown] = useState<string | null>(null);
  const fam = families.find((f) => f.name === name);
  const css = kit.overrides?.[name] ?? "";
  const ratio = fam?.ratios.includes("4:5") ? "4:5" : (fam?.ratios[0] ?? "4:5");
  if (!fam) return null;
  return (
    <details className="rounded-control border border-line p-2">
      <summary className="cursor-pointer text-sm font-medium">
        Designer CSS{Object.keys(kit.overrides ?? {}).length ? ` (${Object.keys(kit.overrides ?? {}).length} adjusted)` : ""}
      </summary>
      <div className="mt-2 flex flex-col gap-2 text-sm">
        <label className="flex flex-col gap-1">
          Template
          <select className="h-9 rounded-control border border-line bg-sunken px-2" value={name} onChange={(e) => { setName(e.target.value); setShown(null); }}>
            {families.map((f) => (
              <option key={f.name} value={f.name}>
                {f.label}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          Extra CSS for {fam.label}
          <textarea
            rows={4}
            spellCheck={false}
            className="rounded-control border border-line-strong bg-sunken px-3 py-2 font-mono text-xs text-fg"
            placeholder="[data-slot=headline] { text-transform: uppercase; }"
            value={css}
            onChange={(e) => {
              const overrides = { ...(kit.overrides ?? {}) };
              if (e.target.value.trim()) overrides[name] = e.target.value;
              else delete overrides[name];
              setKit({ ...kit, overrides });
            }}
          />
        </label>
        <p className="text-xs text-muted">Applied after the template&apos;s own styles. Colour changes here are not contrast-checked; brand colours are safer.</p>
        <div>
          <Button size="sm" variant="ghost" onClick={() => setShown(css)}>
            Preview
          </Button>
        </div>
        {shown !== null ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={`/api/clients/${v.client_id}/layout-kit/preview/${name}?ratio=${ratio}&css=${encodeURIComponent(shown)}`}
            alt={`${fam.label} with this CSS`}
            className="w-40 rounded-control bg-sunken"
          />
        ) : null}
      </div>
    </details>
  );
}

/** The client's layout kit (ADR-0040): which templates its posts use, defaults and a signature. */
export function LayoutKitCard({ clientId }: { clientId: string }) {
  const { kit, save } = useLayoutKit(clientId);
  return (
    <Card className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <SectionTitle icon={LayoutTemplate}>Layout kit</SectionTitle>
        <p className="text-sm text-muted">The templates this client&apos;s posts may use. Athena plans only with these.</p>
      </div>
      {kit.data ? <Editor key={kit.data.version ?? 0} v={kit.data} save={save} /> : null}
      {save.isSuccess ? <ResultBox ok title="Saved" note={`Version ${save.data.version}. New plans use these templates.`} /> : null}
      {save.error ? <ResultBox ok={false} title="Could not do that" note={save.error.message} /> : null}
    </Card>
  );
}
