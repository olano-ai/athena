"use client";

import { type FileInfo, type PostSet, useApprovePosts, useFiles, usePostSet } from "@athena/api-client";
import { ArrowLeft, Check, CircleAlert, Download, GalleryHorizontal, Info, LoaderCircle, X } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { AppShell } from "@/components/app-shell";
import { useAssistantPage } from "@/components/assistant";
import { EditWithAI } from "@/components/edit-with-ai";
import { OutOfDateBadge } from "@/components/out-of-date";
import { FAILED, FailedFrame } from "@/components/failed-frame";
import { BatchOptions } from "@/components/batch-options";
import { ReelMaker } from "@/components/reel-maker";
import { VideoMaker } from "@/components/video-maker";
import { PageLoading } from "@/components/loading";
import { pictureSteps, RunSteps } from "@/components/run-steps";
import { ResultBox } from "@/components/result-box";
import { SectionTitle } from "@/components/section-title";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

type Item = PostSet["items"][number];

const STATE_LABEL: Record<string, string> = {
  created: "Queued",
  waiting: "Waiting for frame 1",
  compiling: "Preparing",
  preparing: "Cropping and laying out",
  generating: "Generating the picture",
  qa: "Checking",
  fixing: "Adjusting for another try",
  ready: "Ready",
  needs_attention: "Needs attention",
  blocked: "Blocked",
  cancelled: "Cancelled",
};
const CHECK_LABEL: Record<string, string> = {
  technical: "Photo quality",
  palette: "Palette",
  composition: "Room for the text",
  contrast: "Text contrast",
  text_fits: "Text fits",
  logo: "Logo",
  vision_rubric: "Visual review",
  claims: "Claims",
};

const SET_CHECK: Record<string, string> = { all_frames: "All frames", continuity: "Frames belong together", copy_flow: "Copy across frames" };

function ItemCard({ item, photos = [], clientId }: { item: Item; photos?: FileInfo[]; clientId?: string }) {
  const working = !["ready", "needs_attention", "blocked", "cancelled"].includes(item.state);
  return (
    <Card className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="display text-lg text-accent">{item.frame_index || item.frame_role ? `Frame ${item.frame_index + 1}` : item.ratio}</h2>
        <span className={`flex items-center gap-1 text-sm ${item.state === "ready" ? "text-ok" : working ? "text-muted" : "text-warn"}`}>
          {working ? <LoaderCircle aria-hidden className="size-4 animate-spin" /> : null}
          {STATE_LABEL[item.state] ?? item.state}
        </span>
      </div>
      {item.url ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={item.url} alt={`The ${item.ratio} post`} className="w-full rounded-control border border-line" />
      ) : FAILED.has(item.state) ? (
        <FailedFrame itemId={item.id} clientId={clientId} canRetry onPlan={item.funding_source === "person_higgsfield"} agencyUsd={item.regenerate_usd ?? null} />
      ) : (
        <div className="grid aspect-square place-items-center rounded-control bg-sunken text-sm text-muted">{working ? "Working…" : "No image"}</div>
      )}
      {item.steps?.length && working ? (
        <RunSteps defs={pictureSteps(item.steps)} steps={item.steps} compact label={`How the ${item.ratio} picture is being made`} />
      ) : null}
      {item.ai_persona ? (
        <p className="w-fit rounded-full bg-warn/15 px-2 py-0.5 text-xs font-semibold text-warn">AI persona: shows a synthetic person, so it cannot carry a customer&apos;s testimonial</p>
      ) : null}
      {item.preset_label ? <p className="text-xs text-muted">Made with the Higgsfield template “{item.preset_label}”</p> : null}
      {item.funding_source === "person_higgsfield" ? <p className="text-xs text-muted">Paid with your own Higgsfield plan (credits, not US dollars)</p> : null}
      {item.error ? <ResultBox ok={false} title="It stopped" note={item.error} /> : null}
      {item.steps?.length && !working ? (
        <details className="rounded-control border border-line p-2 text-sm">
          <summary className="cursor-pointer text-muted">How it was made</summary>
          <div className="mt-2">
            <RunSteps defs={pictureSteps(item.steps)} steps={item.steps} failed={FAILED.has(item.state)} label={`How the ${item.ratio} picture was made`} />
          </div>
        </details>
      ) : null}
      <OutOfDateBadge reasons={item.out_of_date} />
      {item.url && item.state === "ready" ? <VideoMaker itemId={item.id} clips={item.videos ?? []} /> : null}
      {item.url && item.state === "ready" ? <BatchOptions itemId={item.id} batches={item.batches ?? []} /> : null}
      {item.generation ? (
        <details className="rounded-control border border-line p-2 text-sm">
          <summary className="cursor-pointer text-muted">
            Generated{item.generation.model ? ` with ${item.generation.model}` : ""} ({item.generation.quality}) · US${item.generation.cost_usd.toFixed(3)}
            {item.generation.attempt ? ` · try ${item.generation.attempt + 1}` : ""}
          </summary>
          <div className="mt-2 flex flex-col gap-2">
            {item.generation.fix_notes?.length ? (
              <ul className="list-disc pl-4 text-muted" aria-label="What changed between tries">
                {(item.generation.fix_notes ?? []).map((n, i) => (
                  <li key={i}>{n}</li>
                ))}
              </ul>
            ) : null}
            {item.generation.skipped?.length ? <p className="text-muted">Passed over: {(item.generation.skipped ?? []).join("; ")}</p> : null}
            {item.generation.prompt ? (
              <p className="whitespace-pre-wrap font-mono text-xs text-muted">{item.generation.prompt}</p>
            ) : (
              <p className="text-xs text-muted">Models and prompts are in the Advanced view (Settings).</p>
            )}
          </div>
        </details>
      ) : null}
      {item.qa ? (
        <ul className="flex flex-col gap-1 text-sm" aria-label={`Checks for ${item.ratio}`}>
          {item.qa.checks.map((c) => (
            <li key={c.name} className="flex items-start gap-2">
              {c.advisory ? (
                <Info aria-hidden className="mt-0.5 size-4 shrink-0 text-info" />
              ) : c.passed ? (
                <Check aria-hidden className="mt-0.5 size-4 shrink-0 text-ok" />
              ) : (
                <X aria-hidden className="mt-0.5 size-4 shrink-0 text-bad" />
              )}
              <span>
                <span className="font-medium">{CHECK_LABEL[c.name] ?? c.name}</span>
                <span className="sr-only">{c.advisory ? " (advice)" : c.passed ? " (passed)" : " (failed)"}</span>: <span className="text-muted">{c.detail}</span>
              </span>
            </li>
          ))}
        </ul>
      ) : null}
      {item.qa?.defects?.length ? (
        <ul className="flex flex-col gap-1 text-sm" aria-label={`Worth a look for ${item.ratio}`}>
          {item.qa.defects.map((d, i) => (
            <li key={i} className={d.severity === "minor" ? "text-muted" : "text-warn"}>
              {d.severity === "minor" ? "Worth a look" : "Problem"}: {d.code.replace(/_/g, " ")} · {d.evidence}
            </li>
          ))}
        </ul>
      ) : null}
      {item.url && (item.state === "ready" || item.state === "needs_attention") ? (
        <EditWithAI itemId={item.id} photos={photos} version={item.version ?? 1} canRestore={Boolean(item.previous_id)} regenerateUsd={item.can_regenerate ? (item.regenerate_usd ?? null) : null} currentUrl={item.url ?? null} previousUrl={item.previous_url ?? null} change={item.change ?? null} />
      ) : null}
      {item.url && item.state === "ready" ? (
        <Button asChild variant="secondary" size="sm" className="w-fit">
          <a href={item.url} download={`post-${item.ratio.replace(":", "x")}.png`}>
            <Download aria-hidden /> Download
          </a>
        </Button>
      ) : null}
    </Card>
  );
}

function PostView() {
  const id = useSearchParams().get("id");
  const q = usePostSet(id);
  useAssistantPage({ clientId: q.data?.client_id ?? null });
  const approve = useApprovePosts(id ?? "");
  const files = useFiles(q.data?.client_id ?? null);
  const photos = (files.data ?? []).filter((f) => f.kind === "image" && f.purpose === "media");
  if (!id) return <ResultBox ok={false} title="Could not do that" note="No post was chosen." />;
  if (q.isError) return <ResultBox ok={false} title="Could not do that" note={q.error.message} />;
  if (!q.data) return <PageLoading label="Opening the posts" />;
  const p = q.data;
  const ready = p.items.filter((i) => i.state === "ready").length;
  const attention = p.items.filter((i) => i.state === "needs_attention" || i.state === "blocked").length;
  return (
    <>
      <Link href={`/clients/view/?id=${p.client_id}`} className="flex w-fit items-center gap-1 text-sm text-muted hover:text-fg">
        <ArrowLeft aria-hidden className="size-4" /> Client
      </Link>
      <div className="flex flex-col gap-1">
        <h1 className="display text-3xl sm:text-4xl">{p.headline}</h1>
        <p className="text-sm text-muted">
          {p.state === "producing" ? "Making the posts…" : p.state === "review" ? "Ready for the team's review" : p.state === "approved" ? "Approved by the team" : p.state}
          {" · "}
          {ready} ready{attention ? `, ${attention} need attention` : ""}
          {p.source === "generate" ? ` · generated (${p.purpose}) · US$${p.cost_usd.toFixed(2)} so far` : " · from the client's photo"}
        </p>
        {p.idea ? <p className="text-sm text-muted">Idea: {p.idea}</p> : null}
      </div>
      {attention ? (
        <ResultBox ok={null} title="Needs attention" note={p.source === "generate" ? "A picture did not pass its checks after two more tries. Read why below, then change the idea, the template or the text and make it again." : "A post did not pass its checks. Read why below, then make it again with a larger photo, shorter text or another template."} />
      ) : null}
      {p.format === "carousel" ? (
        <div className="flex flex-col gap-6" aria-live="polite">
          {(p.sets ?? []).map((s) => (
            <section key={s.ratio} className="flex flex-col gap-3" aria-label={`Carousel, ${s.ratio}`}>
              <SectionTitle icon={GalleryHorizontal}>{`Carousel, ${s.ratio}`}</SectionTitle>
              {/* relative: keeps the hidden screen-reader words inside the strip, or they widen the page on a phone */}
              <ol className="relative flex snap-x snap-mandatory gap-4 overflow-x-auto pb-2" aria-label={`Frames, ${s.ratio}`}>
                {s.item_ids.map((id) => {
                  const item = p.items.find((i) => i.id === id);
                  return item ? (
                    <li key={id} className="w-[min(320px,85vw)] shrink-0 snap-start">
                      <ItemCard item={item} photos={photos} clientId={q.data?.client_id} />
                    </li>
                  ) : null;
                })}
              </ol>
              {s.continuity?.length ? (
                <ul className="flex flex-col gap-1 text-sm" aria-label={`Set checks for ${s.ratio}`}>
                  {s.continuity.map((c) => (
                    <li key={c.name} className="flex items-start gap-2">
                      {c.passed ? <Check aria-hidden className="mt-0.5 size-4 shrink-0 text-ok" /> : <Info aria-hidden className="mt-0.5 size-4 shrink-0 text-warn" />}
                      <span>
                        <span className="font-medium">{SET_CHECK[c.name] ?? c.name}</span>: <span className="text-muted">{c.detail}</span>
                      </span>
                    </li>
                  ))}
                </ul>
              ) : null}
            </section>
          ))}
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3" aria-live="polite">
          {p.items.map((item) => (
            <ItemCard key={item.id} item={item} photos={photos} clientId={q.data?.client_id} />
          ))}
        </div>
      )}
      <ReelMaker scope={{ post: p.id }} items={p.items} reels={p.reels ?? []} />
      {p.state === "review" ? (
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="primary" size="lg" onClick={() => approve.mutate()} disabled={approve.isPending || ready === 0}>
            Approve for the client
          </Button>
          <span className="flex items-center gap-1 text-sm text-muted">
            <CircleAlert aria-hidden className="size-4" /> The team&apos;s review. Sending to the client arrives with client links.
          </span>
        </div>
      ) : null}
      {approve.error ? <ResultBox ok={false} title="Could not do that" note={approve.error.message} /> : null}
    </>
  );
}

export default function PostPage() {
  return (
    <AppShell>
      {() => (
        <Suspense fallback={<PageLoading label="Opening the posts" />}>
          <PostView />
        </Suspense>
      )}
    </AppShell>
  );
}
