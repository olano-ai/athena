"use client";

import { type RunStep, useBrandLibrary, useCampaign, usePostSet } from "@athena/api-client";
import { ArrowUpRight, Check, CircleDashed, Hand, LoaderCircle, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { PlanStepsCompact } from "@/app/campaigns/view/progress";
import { ErrorHelp } from "@/components/error-help";

/** One step of a run as people see it: its name, and what it does while it works. */
export type StepDef = { step: string; title: string; doing: string };

/** The brand library build (ADR-0030), in order. The last stop is the person's review. */
export const BRAND_BUILD: StepDef[] = [
  { step: "ingest.crawl", title: "Read the website", doing: "Reading the client's website: the home page, products and about pages." },
  { step: "brand.measure", title: "Measure the brand", doing: "Measuring colours, fonts and logos from the pages and any brand files." },
  { step: "social.analyse", title: "Read social pages", doing: "Reading the client's Instagram and Facebook, if they are on the client page." },
  { step: "brand.interpret", title: "Write the library", doing: "Writing the brand kit, company profile and products from what was measured." },
];
/** One picture's steps (ADR-0067): laid out from the client's photo, or generated, then checked. */
export function pictureSteps(steps: RunStep[]): StepDef[] {
  const has = new Set(steps.map((s) => s.step));
  const out: StepDef[] = [{ step: "spec.compile", title: "Plan the picture", doing: "Writing what the picture should show, from the post's idea and the brand." }];
  if (has.has("media.prepare") || !has.has("image.generate")) out.push({ step: "media.prepare", title: "Lay out the photo", doing: "Cropping the client's photo and placing the text and logo." });
  if (has.has("image.generate")) out.push({ step: "image.generate", title: "Generate the picture", doing: "The image model is making the picture." });
  out.push({ step: "qa.check", title: "Check it", doing: "Checking quality, the brand's colours, the text and anything off." });
  if (has.has("fix.patch")) out.push({ step: "fix.patch", title: "Adjust and try again", doing: "Adjusting what the check found, for another try." });
  if (has.has("image.derive")) out.push({ step: "image.derive", title: "Other sizes", doing: "Making the other sizes from the finished picture." });
  return out;
}

const BUILD_WORKING = new Set(["created", "crawling", "measuring", "analysing_social", "interpreting"]);

type Status = "done" | "active" | "failed" | "upcoming" | "you";
const ICON: Record<Status, { Icon: typeof Check; cls: string; label: string }> = {
  done: { Icon: Check, cls: "bg-ok/15 text-ok", label: "Done" },
  active: { Icon: LoaderCircle, cls: "bg-accent-soft text-accent", label: "Working on it now" },
  failed: { Icon: X, cls: "bg-bad/15 text-bad", label: "Stopped here" },
  upcoming: { Icon: CircleDashed, cls: "bg-raised text-faint", label: "Still to come" },
  you: { Icon: Hand, cls: "bg-accent text-black", label: "Waiting for you" },
};

const usd = (n: number) => `US$${n.toFixed(n < 0.1 ? 3 : 2)}`;

function duration(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  return `${m} min ${s % 60} s`;
}

/** The time now, ticking every second while `on`. */
function useNow(on: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!on) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [on]);
  return now;
}

function statusOf(view: RunStep | undefined, runFailed: boolean): Status {
  if (!view) return "upcoming";
  if (view.status === "succeeded") return "done";
  if (view.status === "failed" || (runFailed && view.status !== "succeeded")) return "failed";
  if (view.status === "running" || view.status === "queued") return "active";
  return "upcoming";
}

/**
 * A run's steps with what each is doing or did, how long it took and what it cost (ADR-0067: show
 * what is running). `you` adds a last stop for a person. Compact is for cards (the assistant).
 */
export function RunSteps({
  defs,
  steps,
  failed = false,
  you,
  compact = false,
  label = "Steps",
}: {
  defs: StepDef[];
  steps: RunStep[];
  failed?: boolean;
  you?: { title: string; doing: string; active: boolean; done?: boolean };
  compact?: boolean;
  label?: string;
}) {
  const running = steps.some((s) => s.status === "running");
  const now = useNow(running);
  const byStep = new Map(steps.map((s) => [s.step, s]));
  const rows = defs.map((d) => ({ d, view: byStep.get(d.step), status: statusOf(byStep.get(d.step), failed) }));
  return (
    <ol className={`flex flex-col ${compact ? "gap-1.5" : "gap-3"}`} aria-label={label}>
      {rows.map(({ d, view, status }) => {
        const { Icon, cls, label: said } = ICON[status];
        const took = view?.started_at ? (view.finished_at ? Date.parse(view.finished_at) : now) - Date.parse(view.started_at) : null;
        const note = view?.note || (status === "active" ? d.doing : "");
        return (
          <li key={d.step} className="flex items-start gap-2.5">
            <span aria-hidden className={`grid shrink-0 place-items-center rounded-full ${compact ? "size-5" : "size-7"} ${cls}`}>
              <Icon className={`${compact ? "size-3" : "size-3.5"} ${status === "active" ? "animate-spin motion-reduce:animate-none" : ""}`} />
            </span>
            <span className="flex min-w-0 flex-1 flex-col">
              <span className={`flex flex-wrap items-baseline gap-x-2 ${compact ? "text-[12.5px]" : "text-sm"}`}>
                <span className={status === "upcoming" ? "text-muted" : status === "failed" ? "font-semibold text-bad" : "font-semibold text-fg"}>
                  {d.title}
                  <span className="sr-only">: {said}</span>
                </span>
                {took !== null ? <span className="text-xs text-muted">{duration(took)}</span> : null}
                {!compact && view?.cost_usd ? <span className="text-xs text-muted">{usd(view.cost_usd)}</span> : null}
              </span>
              {note ? <span className={`text-muted ${compact ? "line-clamp-1 text-[11.5px]" : "text-xs"}`}>{note}</span> : null}
              {!compact && view?.items?.length ? (
                <span className="mt-1 flex flex-wrap gap-1">
                  {view.items.map((it) => (
                    <span key={it} className="max-w-full truncate rounded-full bg-raised px-2 py-0.5 text-[11px] text-fg">
                      {it}
                    </span>
                  ))}
                </span>
              ) : null}
            </span>
          </li>
        );
      })}
      {you ? (
        <li className="flex items-start gap-2.5">
          <span aria-hidden className={`grid shrink-0 place-items-center rounded-full ${compact ? "size-5" : "size-7"} ${ICON[you.done ? "done" : you.active ? "you" : "upcoming"].cls}`}>
            {(() => {
              const { Icon } = ICON[you.done ? "done" : you.active ? "you" : "upcoming"];
              return <Icon className={compact ? "size-3" : "size-3.5"} />;
            })()}
          </span>
          <span className="flex min-w-0 flex-col">
            <span className={`${compact ? "text-[12.5px]" : "text-sm"} ${you.active || you.done ? "font-semibold text-fg" : "text-muted"}`}>
              {you.title}
              <span className="sr-only">: {ICON[you.done ? "done" : you.active ? "you" : "upcoming"].label}</span>
            </span>
            {you.active ? <span className={`text-accent ${compact ? "text-[11.5px]" : "text-xs"}`}>{you.doing}</span> : null}
          </span>
        </li>
      ) : null}
    </ol>
  );
}

/** Where a client's brand library build is, as steps; with a link to the library when shown in a card. */
export function BrandBuildProgress({ clientId, compact = false }: { clientId: string; compact?: boolean }) {
  const lib = useBrandLibrary(clientId);
  const v = lib.data;
  const build = v?.build;
  if (!build) return compact && lib.isLoading ? <span className="text-muted">Loading the build…</span> : null;
  const working = BUILD_WORKING.has(build.state);
  const head = working
    ? "Building the brand library…"
    : build.state === "failed"
      ? "The build stopped"
      : build.state === "awaiting_review"
        ? "Built: ready for you to check"
        : build.state === "confirmed"
          ? "Built and confirmed"
          : "Brand library";
  const steps = (
    <RunSteps
      defs={BRAND_BUILD}
      steps={build.steps ?? []}
      failed={build.state === "failed"}
      compact={compact}
      label="Brand library build"
      you={{ title: "You check and confirm", doing: "Check the brand kit and profile, change what is wrong, then confirm.", active: build.state === "awaiting_review", done: build.state === "confirmed" }}
    />
  );
  if (!compact) return steps;
  return (
    <div className="flex w-full flex-col gap-2 rounded-xl border border-line bg-surface p-2.5" role="status" aria-live="polite">
      <div className="flex items-center gap-2">
        {working ? <LoaderCircle aria-hidden className="size-3.5 animate-spin text-accent" /> : null}
        <span className={`flex-1 text-[12.5px] font-semibold ${build.state === "failed" ? "text-bad" : "text-fg"}`}>{head}</span>
        {build.cost_usd ? <span className="text-[11px] text-muted">{usd(build.cost_usd)}</span> : null}
      </div>
      {steps}
      {build.state === "failed" && build.error ? <ErrorHelp title="The run stopped" message={build.error} /> : null}
      <Link href={`/clients/brand/?id=${clientId}`} className="flex w-fit items-center gap-0.5 text-[12.5px] font-medium text-accent underline underline-offset-2">
        {build.state === "awaiting_review" ? "Check the brand library" : "Open the brand library"} <ArrowUpRight aria-hidden className="size-3.5" />
      </Link>
    </div>
  );
}

/** Where a campaign plan is, step by step, in a card (the assistant), with a link to the campaign. */
const PICTURE_SETTLED = new Set(["ready", "needs_attention", "blocked", "cancelled"]);

/** A post set started from the assistant (ADR-0067): how many pictures are ready, and the steps of
 * the one being made now, live, with a link to the post. */
export function PostRunCard({ postId }: { postId: string }) {
  const q = usePostSet(postId);
  const v = q.data;
  if (!v) return q.isLoading ? <span className="text-muted">Loading the post…</span> : null;
  const items = v.items ?? [];
  const ready = items.filter((i) => i.state === "ready").length;
  const stopped = items.filter((i) => i.state === "needs_attention" || i.state === "blocked").length;
  const now = items.find((i) => !PICTURE_SETTLED.has(i.state));
  return (
    <div className="flex w-full flex-col gap-2 rounded-xl border border-line bg-surface p-2.5" role="status" aria-live="polite">
      <span className="text-[12.5px] font-semibold text-fg">
        {ready} of {items.length} picture{items.length === 1 ? "" : "s"} ready{stopped ? `, ${stopped} need attention` : ""}
      </span>
      {now?.steps?.length ? <RunSteps defs={pictureSteps(now.steps)} steps={now.steps} compact label={`How the ${now.ratio} picture is being made`} /> : null}
      <Link href={`/posts/view/?id=${postId}`} className="flex w-fit items-center gap-0.5 text-[12.5px] font-medium text-accent underline underline-offset-2">
        Open the post <ArrowUpRight aria-hidden className="size-3.5" />
      </Link>
    </div>
  );
}

export function CampaignRunCard({ campaignId }: { campaignId: string }) {
  const q = useCampaign(campaignId);
  const c = q.data;
  if (!c) return q.isLoading ? <span className="text-muted">Loading the plan…</span> : null;
  return (
    <div className="flex w-full flex-col gap-2 rounded-xl border border-line bg-surface p-2.5" role="status" aria-live="polite">
      <PlanStepsCompact c={c} />
      <Link href={`/campaigns/view/?id=${campaignId}`} className="flex w-fit items-center gap-0.5 text-[12.5px] font-medium text-accent underline underline-offset-2">
        Open the campaign <ArrowUpRight aria-hidden className="size-3.5" />
      </Link>
    </div>
  );
}
