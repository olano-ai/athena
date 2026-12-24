"use client";

import {
  type BrandLibraryView,
  type Library,
  useBrandLibrary,
  useBuildBrandLibrary,
  useConfirmBrandLibrary,
} from "@athena/api-client";
import { ArrowLeft, AtSign, BookMarked, Building2, Check, Copy, GitCompare, MessageCircleQuestion, Palette, Plus, ShoppingBag, TriangleAlert, X, Sparkles } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { useAssistantPage } from "@/components/assistant";
import { PageLoading } from "@/components/loading";
import { ResultBox } from "@/components/result-box";
import { BrandBuildProgress } from "@/components/run-steps";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { SectionTitle } from "@/components/section-title";
import { ErrorHelp } from "@/components/error-help";

type Kit = Library["brand_kit"];
type Colour = Kit["colours"][number];
type Font = Kit["fonts"][number];
type Offering = Library["offerings"][number];

const COLOUR_ROLES: Colour["role"][] = ["primary", "secondary", "accent", "neutral", "background", "text"];
const FONT_ROLES: Font["role"][] = ["heading", "body", "accent"];
const area = "rounded-control border border-line-strong bg-sunken px-3 py-2 text-base text-fg";

function Lines({ id, label, value, onChange }: { id: string; label: string; value: string[]; onChange: (v: string[]) => void }) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <textarea
        id={id}
        rows={Math.max(2, value.length + 1)}
        className={area}
        value={value.join("\n")}
        onChange={(e) => onChange(e.target.value.split("\n"))}
        placeholder="One per line"
      />
    </div>
  );
}

function DiffRow({ children, done, onApply }: { children: React.ReactNode; done: boolean; onApply: () => void }) {
  return (
    <li className="flex flex-wrap items-center gap-2 border-t border-line py-2 text-sm first:border-t-0">
      <span className="flex min-w-0 flex-1 items-center gap-2">{children}</span>
      {done ? (
        <span className="flex items-center gap-1 text-ok">
          <Check aria-hidden className="size-4" /> Taken
        </span>
      ) : (
        <Button type="button" variant="ghost" size="sm" onClick={onApply}>
          Use this
        </Button>
      )}
    </li>
  );
}

const clean = (xs: string[]) => xs.map((x) => x.trim()).filter(Boolean);

function LibraryForm({ v, start, onDone }: { v: BrandLibraryView; start: Library; onDone: () => void }) {
  const confirm = useConfirmBrandLibrary(v.client_id);
  const [lib, setLib] = useState<Library>(start);
  const [copied, setCopied] = useState(false);
  const kit = lib.brand_kit;
  const setKit = (patch: Partial<Kit>) => setLib({ ...lib, brand_kit: { ...kit, ...patch } });
  const company = lib.company;
  const setCompany = (patch: Partial<Library["company"]>) => setLib({ ...lib, company: { ...company, ...patch } });
  const cands = v.candidates;
  const unusedColours = (cands?.colours ?? []).filter((c) => !kit.colours.some((k) => k.hex === c.hex));
  const unusedFonts = (cands?.fonts ?? []).filter((c) => !kit.fonts.some((k) => k.family === c.family));
  const questions = company.questions ?? [];
  const logoSrc = kit.logo?.blob_sha256 && v.logo_url ? v.logo_url : kit.logo?.source_url;

  const diff = v.diff;
  const draft = v.draft;
  const [applied, setApplied] = useState<Set<string>>(new Set());
  const apply = (key: string, next: Library) => {
    setLib(next);
    setApplied(new Set(applied).add(key));
  };

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        const out: Library = {
          ...lib,
          brand_kit: { ...kit, dos: clean(kit.dos ?? []), donts: clean(kit.donts ?? []), tone_descriptors: clean(kit.tone_descriptors ?? []) },
        };
        confirm.mutate(out, { onSuccess: onDone });
      }}
    >
      {diff && draft ? (
        <Card className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <SectionTitle icon={GitCompare}>What changed on the website</SectionTitle>
            <Button type="button" variant="secondary" size="sm" onClick={() => apply("all", draft)}>
              Use all the new values
            </Button>
          </div>
          <p className="text-sm text-muted">The form below still shows the confirmed library. Take the changes you agree with.</p>
          <ul className="flex flex-col">
            {diff.colours?.map((c) => {
              const key = `colour-${c.hex}`;
              const next = (): Library => {
                const others = lib.brand_kit.colours.filter((x) => x.hex !== c.hex);
                const colours = c.change === "removed" ? others : [...others, { hex: c.hex, role: c.role!, origin: "measured" as const }];
                return { ...lib, brand_kit: { ...lib.brand_kit, colours } };
              };
              return (
                <DiffRow key={key} done={applied.has(key) || applied.has("all")} onApply={() => apply(key, next())}>
                  <span aria-hidden className="size-4 rounded-full border border-line" style={{ background: c.hex }} />
                  {c.change === "added" ? `New colour ${c.hex} (${c.role})` : c.change === "removed" ? `${c.hex} no longer used` : `${c.hex}: ${c.before} → ${c.role}`}
                </DiffRow>
              );
            })}
            {diff.fonts?.map((f) => {
              const key = `font-${f.family}`;
              const next = (): Library => {
                const others = lib.brand_kit.fonts.filter((x) => x.family !== f.family);
                const found = draft.brand_kit.fonts.find((x) => x.family === f.family);
                const fonts = f.change === "removed" || !found ? others : [...others, found];
                return { ...lib, brand_kit: { ...lib.brand_kit, fonts } };
              };
              return (
                <DiffRow key={key} done={applied.has(key) || applied.has("all")} onApply={() => apply(key, next())}>
                  {f.change === "added" ? `New font ${f.family} (${f.role})` : f.change === "removed" ? `${f.family} no longer used` : `${f.family}: ${f.before} → ${f.role}`}
                </DiffRow>
              );
            })}
            {diff.logo_changed ? (
              <DiffRow
                done={applied.has("logo") || applied.has("all")}
                onApply={() => apply("logo", { ...lib, brand_kit: { ...lib.brand_kit, logo: draft.brand_kit.logo, logo_missing: draft.brand_kit.logo_missing } })}
              >
                <span className="break-all">New logo: {diff.logo_after}</span>
              </DiffRow>
            ) : null}
            {diff.offerings?.map((o) => {
              const key = `offering-${o.name}`;
              const next = (): Library => {
                const others = lib.offerings.filter((x) => x.name.toLowerCase() !== o.name.toLowerCase());
                const found = draft.offerings.find((x) => x.name.toLowerCase() === o.name.toLowerCase());
                return { ...lib, offerings: o.change === "removed" || !found ? others : [...others, found] };
              };
              return (
                <DiffRow key={key} done={applied.has(key) || applied.has("all")} onApply={() => apply(key, next())}>
                  {o.change === "added" ? `New: ${o.name}${o.price ? `, ${o.price}` : ""}` : o.change === "removed" ? `${o.name} is no longer on the site` : `${o.name}: ${o.before ?? "no price"} → ${o.price ?? "no price"}`}
                </DiffRow>
              );
            })}
            {diff.description_changed ? (
              <DiffRow
                done={applied.has("description") || applied.has("all")}
                onApply={() => apply("description", { ...lib, company: { ...lib.company, description: draft.company.description } })}
              >
                The company description reads differently
              </DiffRow>
            ) : null}
          </ul>
        </Card>
      ) : null}

      <Card className="flex flex-col gap-5">
        <SectionTitle icon={Palette}>Brand kit</SectionTitle>
        <fieldset className="flex flex-col gap-3">
          <legend className="mb-1 font-medium">Colours</legend>
          <ul className="grid gap-2 sm:grid-cols-2">
            {kit.colours.map((c, i) => (
              <li key={c.hex} className="flex items-center gap-3 rounded-control border border-line p-2">
                <span aria-hidden className="size-10 shrink-0 rounded-control border border-line" style={{ background: c.hex }} />
                <span className="w-20 font-mono text-sm">{c.hex}</span>
                <select
                  aria-label={`Role of ${c.hex}`}
                  className={`${area} h-9 min-w-0 flex-1 py-0`}
                  value={c.role}
                  onChange={(e) =>
                    setKit({ colours: kit.colours.map((x, j) => (j === i ? { ...x, role: e.target.value as Colour["role"], origin: "user_edited" } : x)) })
                  }
                >
                  {COLOUR_ROLES.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
                <Button type="button" variant="ghost" size="sm" aria-label={`Remove ${c.hex}`} onClick={() => setKit({ colours: kit.colours.filter((_, j) => j !== i) })}>
                  <X aria-hidden />
                </Button>
              </li>
            ))}
          </ul>
          {unusedColours.length ? (
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="text-muted">Also measured:</span>
              {unusedColours.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  className="flex items-center gap-1.5 rounded-full border border-line px-2 py-1 hover:border-accent-line"
                  onClick={() => setKit({ colours: [...kit.colours, { hex: c.hex, role: "neutral", origin: "user_edited" }] })}
                  title={c.evidence.join("; ")}
                >
                  <span aria-hidden className="size-4 rounded-full border border-line" style={{ background: c.hex }} />
                  <span className="sr-only">Add</span> {c.hex}
                </button>
              ))}
            </div>
          ) : null}
        </fieldset>

        <fieldset className="flex flex-col gap-3">
          <legend className="mb-1 font-medium">Fonts</legend>
          {kit.fonts.map((f, i) => (
            <div key={`${f.family}-${i}`} className="flex items-center gap-2">
              <span className="min-w-0 flex-1 truncate">
                {f.family}
                {f.google_font ? <span className="text-sm text-muted"> · Google Fonts</span> : null}
              </span>
              <select
                aria-label={`Role of ${f.family}`}
                className={`${area} h-9 py-0`}
                value={f.role}
                onChange={(e) => setKit({ fonts: kit.fonts.map((x, j) => (j === i ? { ...x, role: e.target.value as Font["role"], origin: "user_edited" } : x)) })}
              >
                {FONT_ROLES.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
              <Button type="button" variant="ghost" size="sm" aria-label={`Remove ${f.family}`} onClick={() => setKit({ fonts: kit.fonts.filter((_, j) => j !== i) })}>
                <X aria-hidden />
              </Button>
            </div>
          ))}
          {unusedFonts.length ? (
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="text-muted">Also measured:</span>
              {unusedFonts.map((c) => (
                <Button
                  key={c.id}
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setKit({ fonts: [...kit.fonts, { family: c.family, role: "body", google_font: c.google_font, origin: "user_edited" }] })}
                >
                  <Plus aria-hidden /> {c.family}
                </Button>
              ))}
            </div>
          ) : null}
        </fieldset>

        <fieldset className="flex flex-col gap-3">
          <legend className="mb-1 font-medium">Logo</legend>
          {logoSrc ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={logoSrc} alt={`${company.name} logo`} className="max-h-20 w-fit max-w-full rounded-control border border-line bg-white p-2" />
          ) : (
            <p className="flex items-center gap-1 text-sm text-warn">
              <TriangleAlert aria-hidden className="size-4" /> No logo found. Upload one as brand material on the client page; Athena never draws a logo.
            </p>
          )}
          {(cands?.logos.length ?? 0) > 1 ? (
            <div className="flex flex-col gap-1 text-sm">
              {cands!.logos.map((l) => (
                <label key={l.id} className="flex items-center gap-2">
                  <input
                    type="radio"
                    name="logo"
                    className="accent-[var(--athena-accent)]"
                    checked={kit.logo?.source_url === l.url}
                    onChange={() => setKit({ logo: { source_url: l.url, blob_sha256: null, mime: null, origin: "user_edited" }, logo_missing: false })}
                  />
                  <span className="break-all">{l.evidence[0]}: {l.url}</span>
                </label>
              ))}
            </div>
          ) : null}
        </fieldset>

        <div className="flex flex-col gap-1.5">
          <Label htmlFor="tone">Tone of voice</Label>
          <Input id="tone" value={(kit.tone_descriptors ?? []).join(", ")} onChange={(e) => setKit({ tone_descriptors: e.target.value.split(",").map((s) => s.trimStart()) })} />
          {kit.tone_low_confidence ? <p className="text-xs text-warn">The site has little copy, so the tone is a guess: check it with the client.</p> : null}
          {(kit.tone_examples ?? []).length ? (
            <ul className="flex flex-col gap-1 text-sm text-muted">
              {(kit.tone_examples ?? []).map((ex, i) => (
                <li key={i}>“{ex.quote}”</li>
              ))}
            </ul>
          ) : null}
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="visual">Visual style</Label>
          <textarea id="visual" rows={3} className={area} value={kit.visual_style ?? ""} onChange={(e) => setKit({ visual_style: e.target.value })} />
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Lines id="dos" label="Do" value={kit.dos ?? []} onChange={(dos) => setKit({ dos })} />
          <Lines id="donts" label="Don't" value={kit.donts ?? []} onChange={(donts) => setKit({ donts })} />
        </div>
      </Card>

      <Card className="flex flex-col gap-4">
        <SectionTitle icon={Building2}>Company profile</SectionTitle>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="cname">Name</Label>
          <Input id="cname" value={company.name} onChange={(e) => setCompany({ name: e.target.value })} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="cdesc">Description</Label>
          <textarea id="cdesc" rows={3} className={area} value={company.description} onChange={(e) => setCompany({ description: e.target.value })} />
        </div>
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 font-medium">What makes them different</legend>
          {(company.usps ?? []).map((u, i) => (
            <div key={i} className="flex flex-col gap-1">
              <div className="flex gap-2">
                <Input
                  aria-label={`Difference ${i + 1}`}
                  value={u.text}
                  onChange={(e) => setCompany({ usps: (company.usps ?? []).map((x, j) => (j === i ? { ...x, text: e.target.value, verified: true } : x)) })}
                />
                <Button type="button" variant="ghost" size="sm" aria-label={`Remove difference ${i + 1}`} onClick={() => setCompany({ usps: (company.usps ?? []).filter((_, j) => j !== i) })}>
                  <X aria-hidden />
                </Button>
              </div>
              {!u.verified ? (
                <p className="flex items-center gap-1 text-xs text-warn">
                  <TriangleAlert aria-hidden className="size-3.5" /> Not found on the website: keep it only if the client confirms it. Unconfirmed claims are never used in ads.
                </p>
              ) : null}
            </div>
          ))}
        </fieldset>
        {(company.facts ?? []).length ? (
          <ul className="flex flex-col text-sm">
            {(company.facts ?? []).map((f, i) => (
              <li key={i} className="grid gap-1 border-t border-line py-2 first:border-t-0 sm:grid-cols-[10rem_minmax(0,1fr)]">
                <span className="text-muted">{f.label}</span>
                <span className="break-words">
                  {f.value} {!f.verified ? <span className="text-warn">(not found on the site)</span> : null}
                </span>
              </li>
            ))}
          </ul>
        ) : null}
        {(company.audiences ?? []).length ? (
          <p className="text-sm">
            <span className="text-muted">Audiences: </span>
            {(company.audiences ?? []).map((a) => a.name).join(", ")}
          </p>
        ) : null}
      </Card>

      <Card className="flex flex-col gap-4">
        <SectionTitle icon={ShoppingBag}>Products and services</SectionTitle>
        {lib.offerings.length ? (
          <ul className="grid gap-3 sm:grid-cols-2">
            {lib.offerings.map((o: Offering, i) => (
              <li key={i} className="flex flex-col gap-2 rounded-control border border-line p-3">
                <div className="flex items-start gap-2">
                  <Input
                    aria-label={`Name of offering ${i + 1}`}
                    value={o.name}
                    onChange={(e) => setLib({ ...lib, offerings: lib.offerings.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)) })}
                  />
                  <Button type="button" variant="ghost" size="sm" aria-label={`Remove ${o.name}`} onClick={() => setLib({ ...lib, offerings: lib.offerings.filter((_, j) => j !== i) })}>
                    <X aria-hidden />
                  </Button>
                </div>
                <p className="text-sm text-muted">
                  {o.kind === "product" ? "Product" : "Service"}
                  {o.price ? ` · ${o.price}` : ""}
                </p>
                <p className="text-sm">{o.description}</p>
                {!o.verified ? <p className="text-xs text-warn">Not found on the website: check it with the client.</p> : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted">None found on the website. Add them later, or ask the client for a product list.</p>
        )}
      </Card>

      {questions.length ? (
        <Card className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <SectionTitle icon={MessageCircleQuestion}>Questions for the client</SectionTitle>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(questions.map((q, i) => `${i + 1}. ${q}`).join("\n"));
                  setCopied(true);
                } catch {
                  setCopied(false);
                }
              }}
            >
              {copied ? <Check aria-hidden /> : <Copy aria-hidden />} {copied ? "Copied" : "Copy for an email"}
            </Button>
          </div>
          <ol className="list-decimal pl-5 text-sm">
            {questions.map((q, i) => (
              <li key={i}>{q}</li>
            ))}
          </ol>
        </Card>
      ) : null}

      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="primary" size="lg" disabled={confirm.isPending}>
          {confirm.isPending ? "Saving…" : v.confirmed ? "Save as a new version" : "Confirm the brand library"}
        </Button>
        {v.confirmed && !v.draft ? (
          <Button type="button" variant="ghost" onClick={onDone}>
            Cancel
          </Button>
        ) : null}
      </div>
      {confirm.error ? <ResultBox ok={false} title="Could not do that" note={confirm.error.message} /> : null}
    </form>
  );
}

function Social({ v }: { v: BrandLibraryView }) {
  const profiles = v.social ?? [];
  if (!profiles.length) return null;
  const n = (x: number | null | undefined) => (x == null ? "not shown" : x.toLocaleString("en-SG"));
  return (
    <Card className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <SectionTitle icon={AtSign}>Social</SectionTitle>
        <p className="text-sm text-muted">What the client&apos;s public profiles show to visitors. Read without logging in; private or walled pages are reported, not guessed.</p>
      </div>
      {profiles.map((s) => (
        <div key={s.platform} className="flex flex-col gap-3 rounded-control border border-line p-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <p className="font-semibold">
              {s.platform === "instagram" ? "Instagram" : s.platform === "facebook" ? "Facebook" : s.platform} {s.handle}
              {s.display_name ? <span className="text-muted"> · {s.display_name}</span> : null}
            </p>
            <a href={s.url} target="_blank" rel="noreferrer" className="text-sm text-accent underline-offset-4 hover:underline">
              Open the profile
            </a>
          </div>
          {!s.read_ok ? (
            <ErrorHelp tone="warn" title="Not read" message={s.note} where={`${s.platform} ${s.handle} on the brand library`} />
          ) : (
            <>
              <dl className="grid grid-cols-3 gap-3 text-sm">
                <div>
                  <dt className="text-muted">Followers</dt>
                  <dd className="display text-2xl">{n(s.followers)}</dd>
                </div>
                <div>
                  <dt className="text-muted">Following</dt>
                  <dd className="display text-2xl">{n(s.following)}</dd>
                </div>
                <div>
                  <dt className="text-muted">Posts</dt>
                  <dd className="display text-2xl">{n(s.post_count)}</dd>
                </div>
              </dl>
              {s.bio ? <p className="text-sm text-muted">“{s.bio}”</p> : null}
              {s.insights ? (
                <dl className="grid gap-3 text-sm sm:grid-cols-2">
                  {(
                    [
                      ["Themes", (s.insights.themes ?? []).join(", ")],
                      ["Visual style", s.insights.visual_style],
                      ["Tone", s.insights.tone],
                      ["Posting rhythm", s.insights.posting_rhythm],
                      ["Audience", s.insights.audience_signals],
                      ["Engagement", s.insights.engagement_notes],
                    ] as [string, string | undefined][]
                  )
                    .filter(([, v]) => v)
                    .map(([k, v]) => (
                      <div key={k}>
                        <dt className="font-semibold text-accent">{k}</dt>
                        <dd className="text-fg">{v}</dd>
                      </div>
                    ))}
                  {(s.insights.what_works ?? []).length ? (
                    <div className="sm:col-span-2">
                      <dt className="font-semibold text-accent">Worth building on</dt>
                      <dd>
                        <ul className="list-disc pl-5">
                          {(s.insights.what_works ?? []).map((w, i) => (
                            <li key={i}>{w}</li>
                          ))}
                        </ul>
                      </dd>
                    </div>
                  ) : null}
                </dl>
              ) : (
                <p className="text-sm text-muted">{s.note}</p>
              )}
              {s.recent_posts?.length ? (
                <details className="text-sm">
                  <summary className="cursor-pointer text-muted">{s.recent_posts.length} recent posts read</summary>
                  <ul className="mt-2 flex flex-col gap-1 text-muted">
                    {s.recent_posts.map((p, i) => (
                      <li key={i}>
                        {p.url ? (
                          <a href={p.url} target="_blank" rel="noreferrer" className="text-fg underline-offset-4 hover:underline">
                            {p.caption || "(no caption)"}
                          </a>
                        ) : (
                          p.caption
                        )}
                        {p.likes != null ? ` · ${p.likes} likes` : ""}
                      </li>
                    ))}
                  </ul>
                </details>
              ) : null}
            </>
          )}
        </div>
      ))}
    </Card>
  );
}

function Confirmed({ v, onEdit }: { v: BrandLibraryView; onEdit: () => void }) {
  const lib = v.confirmed!;
  const kit = lib.brand_kit;
  const logoSrc = kit.logo?.blob_sha256 && v.logo_url ? v.logo_url : kit.logo?.source_url;
  return (
    <Card className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <SectionTitle icon={BookMarked}>Brand library, version {v.version}</SectionTitle>
        <Button variant="secondary" size="sm" onClick={onEdit}>
          Edit
        </Button>
      </div>
      <div className="flex flex-wrap items-center gap-4">
        {logoSrc ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={logoSrc} alt={`${lib.company.name} logo`} className="max-h-16 w-fit max-w-full rounded-control border border-line bg-white p-2" />
        ) : null}
        <ul className="flex flex-wrap gap-2" aria-label="Brand colours">
          {kit.colours.map((c) => (
            <li key={c.hex} className="flex items-center gap-1.5 text-sm">
              <span aria-hidden className="size-6 rounded-full border border-line" style={{ background: c.hex }} />
              {c.role} {c.hex}
            </li>
          ))}
        </ul>
      </div>
      <p className="text-sm">
        <span className="text-muted">Fonts: </span>
        {kit.fonts.map((f) => `${f.family} (${f.role})`).join(", ") || "none"}
        <span className="text-muted"> · Tone: </span>
        {(kit.tone_descriptors ?? []).join(", ") || "not set"}
      </p>
      <p>{lib.company.description}</p>
      <p className="text-sm text-muted">
        {lib.offerings.length} product{lib.offerings.length === 1 ? "" : "s"} and services · confirmed by {v.confirmed_by}
      </p>
    </Card>
  );
}

function BrandView() {
  const id = useSearchParams().get("id");
  useAssistantPage({ clientId: id });
  const q = useBrandLibrary(id);
  const build = useBuildBrandLibrary(id ?? "");
  const [editing, setEditing] = useState(false);
  if (!id) return <ResultBox ok={false} title="Could not do that" note="No client was chosen." />;
  if (q.isError) return <ResultBox ok={false} title="Could not do that" note={q.error.message} />;
  if (!q.data) return <PageLoading label="Opening the brand library" />;
  const v = q.data;
  const state = v.build?.state;
  const busy = state === "created" || state === "crawling" || state === "measuring" || state === "analysing_social" || state === "interpreting";
  const buildButton = (label: string) => (
    <Button variant="ai" onClick={() => build.mutate()} disabled={build.isPending || busy || !v.website_url}>
      <Sparkles aria-hidden /> {label}
    </Button>
  );

  return (
    <>
      <Link href={`/clients/view/?id=${id}`} className="flex w-fit items-center gap-1 text-sm text-muted hover:text-fg">
        <ArrowLeft aria-hidden className="size-4" /> Client
      </Link>
      <h1 className="display text-4xl sm:text-5xl">Brand library</h1>
      {!v.website_url ? <ResultBox ok={null} title="Website needed" note="Add the client's website on the client page, then build the library." /> : null}

      {!v.build && !v.confirmed ? (
        <Card className="flex flex-col gap-3">
          <p>
            Athena reads {v.website_url ?? "the website"}, measures its colours, fonts and logo, and drafts the brand kit, company profile and products for you to check.
            Brand files uploaded on the client page (guidelines, logo) are used too.
          </p>
          <p className="text-sm text-muted">It takes a minute or two and usually costs under $0.20.</p>
          <div>{buildButton("Build the brand library")}</div>
        </Card>
      ) : null}

      {busy ? (
        <Card className="flex flex-col gap-3" aria-live="polite">
          <p className="font-medium">Building the brand library…</p>
          <p className="text-sm text-muted">It takes a minute or two. You can leave this page; each step shows here as it finishes.</p>
          <BrandBuildProgress clientId={id} />
        </Card>
      ) : null}

      {state === "failed" ? (
        <div className="flex flex-col gap-3">
          <ResultBox ok={false} title="The build stopped" note={v.build?.error ?? "Something went wrong."} />
          <Card>
            <BrandBuildProgress clientId={id} />
          </Card>
          <div>{buildButton("Try again")}</div>
        </div>
      ) : null}
      {build.error ? <ResultBox ok={false} title="Could not do that" note={build.error.message} /> : null}

      {v.relaid_out ? (
        <ResultBox
          info="Updated for free"
          note={`${v.relaid_out} picture${v.relaid_out === 1 ? " was" : "s were"} re-laid out with the new logo, fonts or colours. Anything that needs generating again is listed on the client page.`}
        />
      ) : null}

      {v.build && (v.draft || state === "awaiting_review") ? (
        <ResultBox
          info="Read from the website"
          note={`${v.build.pages?.length ?? 0} page${v.build.pages?.length === 1 ? "" : "s"} read${v.build.crawler === "basic" ? " without Firecrawl (colours from the CSS)" : " with Firecrawl"}, $${v.build.cost_usd.toFixed(2)}. Check everything, change what is wrong, then confirm.`}
        />
      ) : null}

      {v.draft ? (
        <>
          <LibraryForm key={`draft-${v.build?.run_id}`} v={v} start={v.confirmed && v.diff ? v.confirmed : v.draft} onDone={() => setEditing(false)} />
          <Social v={v} />
        </>
      ) : v.confirmed && editing ? (
        <LibraryForm key={`edit-${v.version}`} v={v} start={v.confirmed} onDone={() => setEditing(false)} />
      ) : v.confirmed ? (
        <>
          <Confirmed v={v} onEdit={() => setEditing(true)} />
          <Social v={v} />
          <div>{buildButton("Refresh from the website")}</div>
        </>
      ) : null}
    </>
  );
}

export default function BrandPage() {
  return (
    <AppShell>
      {() => (
        <Suspense fallback={<PageLoading label="Opening the brand library" />}>
          <BrandView />
        </Suspense>
      )}
    </AppShell>
  );
}
