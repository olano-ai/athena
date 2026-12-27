"use client";

import { type FileInfo, useClient, useCreatePosts, useFiles, useGenerationInfo, useLayouts, useMyFunding, usePresetsInfo } from "@athena/api-client";
import { ArrowLeft, Camera, GalleryHorizontal, ImageIcon, LayoutTemplate, Plus, Ratio as RatioIcon, Sparkles, Trash2, Type } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { PageLoading } from "@/components/loading";
import { ResultBox } from "@/components/result-box";
import { SectionTitle } from "@/components/section-title";
import { Button, wrapOnPhone } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

type Ratio = "1:1" | "4:5" | "9:16" | "16:9";
type Source = "photo" | "generate";
type Purpose = "draft" | "final";
type Role = "cover" | "hook" | "body" | "proof" | "offer" | "cta";
type Text = { headline: string; subline: string; cta: string; badge: string };
type Frame = { source: Source; fileId: string | null; idea: string; productIds: string[]; role: Role; text: Text };

const RATIOS: { value: Ratio; label: string; hint: string }[] = [
  { value: "4:5", label: "Feed, portrait", hint: "4:5, Instagram and Facebook feed" },
  { value: "1:1", label: "Feed, square", hint: "1:1" },
  { value: "9:16", label: "Story or reel cover", hint: "9:16, text kept clear of the app's controls" },
  { value: "16:9", label: "Landscape", hint: "16:9, Facebook link and YouTube" },
];
const CAROUSEL_RATIOS: Ratio[] = ["4:5", "1:1"];
const ROLES: { value: Role; label: string }[] = [
  { value: "cover", label: "Cover" },
  { value: "hook", label: "Hook" },
  { value: "body", label: "Detail" },
  { value: "proof", label: "Proof" },
  { value: "offer", label: "Offer" },
  { value: "cta", label: "Call to action" },
];
const EMPTY_TEXT: Text = { headline: "", subline: "", cta: "", badge: "" };
const usd = (n: number | null | undefined) => (n == null ? "—" : `US$${n.toFixed(2)}`);
const newFrame = (role: Role, fileId: string | null = null): Frame => ({ source: fileId ? "photo" : "generate", fileId, idea: "", productIds: [], role, text: { ...EMPTY_TEXT } });

function PhotoPicker({ photos, chosen, onPick, label }: { photos: FileInfo[]; chosen: string[]; onPick: (id: string) => void; label: string }) {
  if (!photos.length) return <p className="text-sm text-muted">No photos in the media library yet. Add them on the client page, under Files, as “Photos and videos”.</p>;
  return (
    <ul className="grid grid-cols-3 gap-2 sm:grid-cols-4" aria-label={label}>
      {photos.map((f) => {
        const on = chosen.includes(f.id);
        return (
          <li key={f.id}>
            <button
              type="button"
              aria-pressed={on}
              aria-label={f.filename}
              onClick={() => onPick(f.id)}
              className={`block w-full overflow-hidden rounded-control border-2 ${on ? "border-accent" : "border-line"} focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent`}
            >
              {f.thumb_url ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={f.thumb_url} alt="" className="aspect-square w-full bg-sunken object-cover" />
              ) : (
                <span className="grid aspect-square place-items-center bg-sunken text-xs text-muted">{f.filename}</span>
              )}
            </button>
          </li>
        );
      })}
    </ul>
  );
}

function Choice<T extends string>({ name, value, options, onChange }: { name: string; value: T; options: { v: T; label: string; hint: string; Icon?: typeof Camera }[]; onChange: (v: T) => void }) {
  return (
    <div className="grid grid-cols-2 gap-2">
      {options.map(({ v, label, hint, Icon }) => (
        <label key={v} className={`flex cursor-pointer items-start gap-2 rounded-control border p-3 text-sm ${value === v ? "border-accent-line bg-accent-soft" : "border-line"}`}>
          <input type="radio" name={name} className="mt-1 accent-[var(--athena-accent)]" checked={value === v} onChange={() => onChange(v)} />
          <span>
            <span className="flex items-center gap-1 font-medium text-fg">
              {Icon ? <Icon aria-hidden className="size-4" /> : null} {label}
            </span>
            <span className="text-muted">{hint}</span>
          </span>
        </label>
      ))}
    </div>
  );
}

function TextFields({ id, text, onChange, compact = false }: { id: string; text: Text; onChange: (t: Text) => void; compact?: boolean }) {
  const field = (k: keyof Text, label: string, max: number, hint?: string) => (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={`${id}-${k}`}>{label}</Label>
      <Input id={`${id}-${k}`} maxLength={max} value={text[k]} onChange={(e) => onChange({ ...text, [k]: e.target.value })} required={k === "headline"} />
      <span className="text-xs text-muted">
        {hint ? `${hint} · ` : ""}
        {text[k].length}/{max}
      </span>
    </div>
  );
  return (
    <div className="flex flex-col gap-4">
      {field("headline", "Headline", 90, "short is better")}
      {field("subline", "Supporting line (optional)", 160)}
      <div className="grid gap-4 sm:grid-cols-2">
        {field("cta", "Button (optional)", 30, compact ? "best on the last frame" : "e.g. Order now")}
        {field("badge", "Badge (optional)", 24, "e.g. $58 or New")}
      </div>
    </div>
  );
}

function PictureFields({ id, frame, photos, styles = [], onChange, priceHint }: { id: string; frame: Frame; photos: FileInfo[]; styles?: FileInfo[]; onChange: (f: Frame) => void; priceHint: string }) {
  const photo = photos.find((f) => f.id === frame.fileId);
  return (
    <div className="flex flex-col gap-3">
      <Choice
        name={`${id}-source`}
        value={frame.source}
        onChange={(source) => onChange({ ...frame, source })}
        options={[
          { v: "photo", label: "Client's photo", hint: "No generation cost", Icon: Camera },
          { v: "generate", label: "Generate an image", hint: priceHint, Icon: Sparkles },
        ]}
      />
      {frame.source === "photo" ? (
        photo?.thumb_url ? (
          <div className="flex flex-col gap-2">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={photo.thumb_url} alt={photo.filename} className="max-h-72 w-full rounded-control object-cover" />
            <div className="flex items-center justify-between gap-2 text-sm text-muted">
              <span className="truncate">{photo.filename}</span>
              <Button type="button" variant="ghost" size="sm" onClick={() => onChange({ ...frame, fileId: null })}>
                Change
              </Button>
            </div>
          </div>
        ) : (
          <PhotoPicker photos={photos} chosen={frame.fileId ? [frame.fileId] : []} onPick={(fileId) => onChange({ ...frame, fileId })} label="Choose a photo" />
        )
      ) : (
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-idea`}>What should the image show?</Label>
            <textarea
              id={`${id}-idea`}
              required
              minLength={10}
              maxLength={600}
              rows={3}
              value={frame.idea}
              onChange={(e) => onChange({ ...frame, idea: e.target.value })}
              placeholder="e.g. Our pistachio Cromboloni on a marble counter in the Tiong Bahru shop, morning light, a hand reaching for one"
              className="w-full rounded-control border border-accent-line bg-sunken px-3 py-2 text-sm text-fg placeholder:text-faint"
            />
            <span className="text-xs text-muted">Athena writes the art direction from this, the brand library and the template, then generates. No text or logos are drawn: they are placed afterwards.</span>
          </div>
          {photos.length ? (
            <div className="flex flex-col gap-1.5">
              <span className="font-medium">Product photos to keep true</span>
              <span className="text-xs text-muted">Optional, up to 3. The image keeps the product as it is in these.</span>
              <PhotoPicker
                photos={photos}
                chosen={frame.productIds}
                onPick={(pid) =>
                  onChange({ ...frame, productIds: frame.productIds.includes(pid) ? frame.productIds.filter((x) => x !== pid) : frame.productIds.length < 3 ? [...frame.productIds, pid] : frame.productIds })
                }
                label="Product reference photos"
              />
            </div>
          ) : null}
          {styles.length ? (
            <div className="flex flex-col gap-1.5">
              <span className="font-medium">Look like (style references)</span>
              <span className="text-xs text-muted">Optional. Competitor pictures you kept as references: the image takes their look and composition, not their brand, logo or text. Up to 3 references in all.</span>
              <PhotoPicker
                photos={styles}
                chosen={frame.productIds}
                onPick={(pid) =>
                  onChange({ ...frame, productIds: frame.productIds.includes(pid) ? frame.productIds.filter((x) => x !== pid) : frame.productIds.length < 3 ? [...frame.productIds, pid] : frame.productIds })
                }
                label="Style references"
              />
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}

function NewPost() {
  const params = useSearchParams();
  const clientId = params.get("client");
  const fileParam = params.get("file");
  const router = useRouter();
  const client = useClient(clientId);
  const files = useFiles(clientId);
  const layouts = useLayouts(clientId);
  const generation = useGenerationInfo();
  const create = useCreatePosts(clientId ?? "");
  const [format, setFormat] = useState<"single" | "carousel">("single");
  const [single, setSingle] = useState<Frame>(newFrame("cover", fileParam));
  const [frames, setFrames] = useState<Frame[]>([newFrame("cover", fileParam), newFrame("body"), newFrame("cta")]);
  const [family, setFamily] = useState<string | null>(null);
  const [ratios, setRatios] = useState<Ratio[]>(["4:5", "9:16"]);
  const [purpose, setPurpose] = useState<Purpose>("final");
  const [funding, setFunding] = useState<"agency" | "person_higgsfield">("agency");
  const [confirmPlan, setConfirmPlan] = useState(false);
  const [presetId, setPresetId] = useState("");
  const myFunding = useMyFunding();
  const presets = usePresetsInfo();
  const plan = myFunding.data?.options.find((o) => o.source === "person_higgsfield");
  const templates = presets.data?.available ? (presets.data.presets ?? []) : [];
  const template = templates.find((t) => t.id === presetId);
  const photos = (files.data ?? []).filter((f) => f.kind === "image" && f.purpose === "media");
  // ADR-0060: competitor pictures kept as style references (never offered as the client's photos).
  const styles = (files.data ?? []).filter((f) => f.kind === "image" && (f.tags ?? []).includes("competitor reference"));
  const chosen = family ?? layouts.data?.[0]?.name ?? null;
  const gen = generation.data;
  const perImage = purpose === "draft" ? gen?.draft_usd : gen?.final_usd;
  const canGenerate = Boolean(gen?.available && perImage != null);
  const carousel = format === "carousel";
  const active = carousel ? frames : [single];
  const usedRatios = carousel ? ratios.filter((r) => CAROUSEL_RATIOS.includes(r)) : ratios;
  const generated = active.filter((f) => f.source === "generate").length;

  if (!clientId) return <ResultBox ok={false} title="Could not do that" note="Open a client first." />;
  const toggle = (r: Ratio) => setRatios(ratios.includes(r) ? ratios.filter((x) => x !== r) : [...ratios, r]);
  const frameReady = (f: Frame) => f.text.headline.trim() && (f.source === "photo" ? Boolean(f.fileId) : f.idea.trim().length >= 10 && canGenerate);
  const ready = usedRatios.length > 0 && chosen && active.every(frameReady) && (funding !== "person_higgsfield" || confirmPlan);
  const count = usedRatios.length;
  const estimate = perImage != null ? perImage * count * generated : 0;
  const priceHint = gen?.available ? `From ${usd(gen.draft_usd)} a picture` : "Needs an image model";
  const textOf = (t: Text) => ({ headline: t.headline.trim(), subline: t.subline.trim() || null, cta: t.cta.trim() || null, badge: t.badge.trim() || null });
  const frameIn = (f: Frame) => ({
    source: f.source,
    file_id: f.source === "photo" ? f.fileId : null,
    idea: f.source === "generate" ? f.idea.trim() : "",
    product_file_ids: f.source === "generate" ? f.productIds : [],
    role: f.role,
    text: textOf(f.text),
  });

  return (
    <>
      <Link href={`/clients/view/?id=${clientId}`} className="flex w-fit items-center gap-1 text-sm text-muted hover:text-fg">
        <ArrowLeft aria-hidden className="size-4" /> {client.data?.name ?? "Client"}
      </Link>
      <h1 className="display text-4xl sm:text-5xl">Make a post</h1>
      <p className="max-w-2xl text-muted">
        From the client&apos;s own photo when there is one, or from an idea when there is not. Athena places the text and logo with a template in the brand&apos;s colours
        and fonts, and checks the result.
      </p>
      <form
        className="flex flex-col gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!chosen || !ready) return;
          const first = active[0];
          if (!first) return;
          create.mutate(
            {
              source: first.source,
              file_id: first.source === "photo" ? first.fileId : null,
              ratios: usedRatios,
              language: "en",
              family: chosen,
              text: textOf(first.text),
              idea: first.source === "generate" ? first.idea.trim() : "",
              purpose,
              product_file_ids: first.source === "generate" ? first.productIds : [],
              funding_source: funding,
              confirm_plan_spend: funding === "person_higgsfield" && confirmPlan,
              preset_id: template && funding === "agency" ? template.id : null,
              preset_use: template && funding === "agency" ? (template.uses[0] ?? "") : "",
              frames: carousel ? frames.map(frameIn) : [],
            },
            { onSuccess: (p) => router.push(`/posts/view/?id=${p.id}`) },
          );
        }}
      >
        <Card className="flex flex-col gap-3">
          <SectionTitle icon={GalleryHorizontal}>Format</SectionTitle>
          <Choice
            name="format"
            value={format}
            onChange={setFormat}
            options={[
              { v: "single", label: "Single post", hint: "One picture in each format" },
              { v: "carousel", label: "Carousel", hint: "2 to 10 frames that swipe, square or portrait" },
            ]}
          />
        </Card>
        {generated > 0 ? (
          <Card className="flex flex-col gap-3">
            <SectionTitle icon={ImageIcon}>Who pays for the generated pictures</SectionTitle>
            <fieldset className="flex flex-col gap-2">
              <legend className="sr-only">Account that pays</legend>
              <label className="flex items-start gap-2 text-sm">
                <input type="radio" name="funding" className="mt-1 accent-[var(--athena-accent)]" checked={funding === "agency"} onChange={() => setFunding("agency")} />
                <span>
                  <span className="font-medium">The agency&apos;s account</span>
                  <span className="block text-muted">US dollars, within the client&apos;s and campaign&apos;s budgets.</span>
                </span>
              </label>
              <label className={`flex items-start gap-2 text-sm ${plan?.available ? "" : "opacity-60"}`}>
                <input type="radio" name="funding" className="mt-1 accent-[var(--athena-accent)]" disabled={!plan?.available} checked={funding === "person_higgsfield"} onChange={() => setFunding("person_higgsfield")} />
                <span>
                  <span className="font-medium">My Higgsfield plan</span>
                  <span className="block text-muted">{plan?.note ?? "Checking your Higgsfield account…"}</span>
                </span>
              </label>
            </fieldset>
            {funding === "person_higgsfield" ? (
              <label className="flex items-start gap-2 text-sm">
                <input type="checkbox" className="mt-1 accent-[var(--athena-accent)]" checked={confirmPlan} onChange={(e) => setConfirmPlan(e.target.checked)} />
                <span>These pictures spend my own Higgsfield credits ({generated * count} picture{generated * count === 1 ? "" : "s"}, plus any retries). If my plan fails, Athena stops and asks; it never switches to the agency&apos;s account by itself.</span>
              </label>
            ) : null}
            {templates.length && funding === "agency" && !carousel ? (
              <div className="flex flex-col gap-1">
                <Label htmlFor="preset">Higgsfield template (optional)</Label>
                <select id="preset" value={presetId} onChange={(e) => setPresetId(e.target.value)} className="rounded-control border border-accent-line bg-sunken px-2 py-1.5 text-sm text-fg">
                  <option value="">No template: Athena plans the picture</option>
                  {templates.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.label}
                      {t.ai_persona ? " (AI persona)" : ""}
                    </option>
                  ))}
                </select>
                {template?.ai_persona ? <span className="text-xs text-warn">Shows a synthetic person. It is labelled “AI persona” and cannot carry a customer&apos;s testimonial.</span> : null}
              </div>
            ) : null}
          </Card>
        ) : null}
        {carousel ? (
          <ol className="flex flex-col gap-4" aria-label="Frames">
            {frames.map((f, i) => (
              <li key={i}>
                <Card className="flex flex-col gap-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <SectionTitle icon={ImageIcon} as="h3" size="sm">{`Frame ${i + 1}`}</SectionTitle>
                    <div className="flex items-center gap-2">
                      <Label htmlFor={`f${i}-role`} className="sr-only">
                        Role of frame {i + 1}
                      </Label>
                      <select
                        id={`f${i}-role`}
                        value={f.role}
                        onChange={(e) => setFrames(frames.map((x, j) => (j === i ? { ...x, role: e.target.value as Role } : x)))}
                        className="rounded-control border border-accent-line bg-sunken px-2 py-1.5 text-sm text-fg"
                      >
                        {ROLES.map((r) => (
                          <option key={r.value} value={r.value}>
                            {r.label}
                          </option>
                        ))}
                      </select>
                      <Button type="button" variant="ghost" size="sm" aria-label={`Remove frame ${i + 1}`} disabled={frames.length <= 2} onClick={() => setFrames(frames.filter((_, j) => j !== i))}>
                        <Trash2 aria-hidden />
                      </Button>
                    </div>
                  </div>
                  <div className="grid gap-4 lg:grid-cols-2">
                    <PictureFields id={`f${i}`} frame={f} photos={photos} styles={styles} priceHint={priceHint} onChange={(nf) => setFrames(frames.map((x, j) => (j === i ? nf : x)))} />
                    <TextFields id={`f${i}`} text={f.text} compact onChange={(t) => setFrames(frames.map((x, j) => (j === i ? { ...x, text: t } : x)))} />
                  </div>
                  {i > 0 && f.source === "generate" ? <p className="text-xs text-muted">Generated after frame 1, using its picture so the set looks like one piece.</p> : null}
                </Card>
              </li>
            ))}
            <li>
              <Button type="button" variant="secondary" disabled={frames.length >= 10} onClick={() => setFrames([...frames, newFrame("body")])}>
                <Plus aria-hidden /> Add a frame
              </Button>
            </li>
          </ol>
        ) : (
          <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)]">
            <Card className="flex flex-col gap-3">
              <SectionTitle icon={ImageIcon}>Picture</SectionTitle>
              <PictureFields id="single" frame={single} photos={photos} styles={styles} priceHint={priceHint} onChange={setSingle} />
            </Card>
            <Card className="flex flex-col gap-4">
              <SectionTitle icon={Type}>Text</SectionTitle>
              <TextFields id="t" text={single.text} onChange={(t) => setSingle({ ...single, text: t })} />
            </Card>
          </div>
        )}
        <div className="grid gap-4 lg:grid-cols-2">
          <Card className="flex flex-col gap-3">
            <SectionTitle icon={LayoutTemplate}>Template</SectionTitle>
            <fieldset className="grid gap-2 sm:grid-cols-2">
              <legend className="sr-only">Template</legend>
              {(layouts.data ?? []).map((l) => (
                <label key={l.name} className={`flex cursor-pointer items-start gap-2 rounded-control border p-3 text-sm ${chosen === l.name ? "border-accent-line bg-accent-soft" : "border-line"}`}>
                  <input type="radio" name="family" className="mt-1 accent-[var(--athena-accent)]" checked={chosen === l.name} onChange={() => setFamily(l.name)} />
                  <span>
                    <span className="block font-medium text-fg">{l.label}</span>
                    <span className="text-muted">{l.description}</span>
                  </span>
                </label>
              ))}
            </fieldset>
          </Card>
          <Card className="flex flex-col gap-3">
            <SectionTitle icon={RatioIcon}>Formats</SectionTitle>
            <fieldset className="flex flex-col gap-2">
              <legend className="sr-only">Formats</legend>
              {RATIOS.map((r) => {
                const off = carousel && !CAROUSEL_RATIOS.includes(r.value);
                return (
                  <label key={r.value} className={`flex items-start gap-2 text-sm ${off ? "opacity-50" : ""}`}>
                    <input type="checkbox" className="mt-1 accent-[var(--athena-accent)]" disabled={off} checked={!off && ratios.includes(r.value)} onChange={() => toggle(r.value)} />
                    <span>
                      <span className="font-medium">{r.label}</span> <span className="text-muted">{off ? "not for carousels" : r.hint}</span>
                    </span>
                  </label>
                );
              })}
            </fieldset>
            {generated ? (
              <fieldset className="flex flex-col gap-2">
                <legend className="mb-1 font-medium">Quality of generated pictures</legend>
                <Choice
                  name="purpose"
                  value={purpose}
                  onChange={setPurpose}
                  options={[
                    { v: "draft", label: "Draft", hint: `to judge the idea · ${usd(gen?.draft_usd)}` },
                    { v: "final", label: "Final", hint: `ready to post · ${usd(gen?.final_usd)}` },
                  ]}
                />
              </fieldset>
            ) : null}
            {generated && gen && !gen.available ? <ResultBox ok={null} title="Generation is not set up" note={gen.note} /> : null}
          </Card>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" variant="ai" size="lg" className={wrapOnPhone} disabled={create.isPending || !ready}>
            <Sparkles aria-hidden />
            {create.isPending ? "Starting…" : carousel ? `Make the carousel (${frames.length} frames × ${count})` : `Make ${count} post${count === 1 ? "" : "s"}`}
          </Button>
          <span className="text-sm text-muted">
            {!generated
              ? "No generation cost."
              : canGenerate
                ? `About ${usd(estimate)} on the agency's account, plus a few cents for art direction and checks. A retry may add a picture.`
                : "Generation is not available."}
          </span>
        </div>
        {create.error ? <ResultBox ok={false} title="Could not do that" note={create.error.message} /> : null}
      </form>
    </>
  );
}

export default function NewPostPage() {
  return (
    <AppShell>
      {() => (
        <Suspense fallback={<PageLoading label="Getting the post form ready" />}>
          <NewPost />
        </Suspense>
      )}
    </AppShell>
  );
}
