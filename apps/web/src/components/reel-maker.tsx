"use client";

import { type ReelInfo, type ReelScope, useMakeReel, useReelInfo, useReelPrice, useRetryShot, useShotAgainPrice } from "@athena/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { Check, Film, Info, Sparkles } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { ErrorHelp } from "@/components/error-help";
import { ResultBox } from "@/components/result-box";
import { RunSteps, type StepDef } from "@/components/run-steps";
import { Button, wrapOnPhone } from "@/components/ui/button";

/** A reel is cut from frames of one size and one language. */
const groupKey = (i: ReelFrame) => `${i.ratio}|${i.language || "en"}`;
const groupLabel = (key: string) => {
  const [ratio, lang] = key.split("|");
  return lang && lang !== "en" ? `${ratio} (${lang})` : ratio;
};

const CHECK: Record<string, string> = { reel_length: "Length", cut_jumps: "Cuts between shots" };

/** The reel's own steps (ADR-0067): each shot as its clip renders at Higgsfield, then the free join. */
function reelDefs(reel: ReelInfo): StepDef[] {
  return [
    ...reel.shots.map((s) => ({
      step: `shot.${s.index}`,
      title: `Shot ${s.index + 1}`,
      doing: `Higgsfield is making a ${s.duration}-second clip: “${s.motion}”. A few minutes; no need to wait here.`,
    })),
    { step: "reel.assemble", title: "Join the shots", doing: "Putting the shots together in order with the transition. This costs nothing." },
  ];
}

/**
 * One shot that stopped, made again on its own (ADR-0038): the price from Higgsfield comes first, the other
 * shots are kept, and the reel's steps above show the new clip as it is made.
 */
function ShotAgain({ scope, reelId, shot }: { scope: ReelScope; reelId: string; shot: ReelInfo["shots"][number] }) {
  const price = useShotAgainPrice(scope, reelId, shot.index, true);
  const again = useRetryShot(scope, reelId, shot.index);
  return (
    <div className="flex flex-col gap-2 rounded-control border border-warn/40 bg-warn/5 p-3" role="group" aria-label={`Shot ${shot.index + 1} stopped`}>
      <p className="text-sm">
        <span className="font-medium">Shot {shot.index + 1} stopped</span>
        {shot.error ? `: ${shot.error}` : "."} The other shots are kept, so only this one is made again.
      </p>
      <p className="text-xs text-muted" aria-live="polite">
        {price.data
          ? `Higgsfield's price for this shot: US$${price.data.usd.toFixed(2)} (${price.data.duration} seconds, ${price.data.label}), on the agency's account. Joining the reel is free.`
          : price.error
            ? `Higgsfield did not give a price: ${price.error.message}`
            : "Asking Higgsfield for the price…"}
      </p>
      <div>
        <Button size="sm" variant="ai" className={wrapOnPhone} disabled={again.isPending || !price.data} onClick={() => again.mutate()}>
          <Sparkles aria-hidden className="size-3.5" /> {again.isPending ? "Starting…" : `Try this shot again${price.data ? ` (US$${price.data.usd.toFixed(2)})` : ""}`}
        </Button>
      </div>
      {again.error ? <ErrorHelp title="Could not try this shot again" message={again.error.message} tone="warn" /> : null}
    </div>
  );
}

function ReelCard({ reel, frame, scope }: { reel: ReelInfo; frame: Map<string, number>; scope: ReelScope }) {
  const stopped = reel.state === "needs_attention";
  return (
    <div className="flex flex-col gap-2 rounded-control border border-line p-3">
      <h3 className="flex items-center gap-2 text-sm font-semibold">
        <Film aria-hidden className="size-4 text-accent" /> Reel of {reel.shots.length} shots ({reel.ratio}, {reel.transition === "fade" ? "cross-fade" : "cuts"}
        {reel.end_card ? ", ends on the last frame" : ""})
      </h3>
      {reel.url ? <video src={reel.url} controls playsInline className="max-h-[70vh] w-full rounded-control border border-line" aria-label="The finished reel, without sound" /> : null}
      <RunSteps defs={reelDefs(reel)} steps={reel.steps ?? []} failed={stopped} compact={reel.state === "ready"} label="How the reel is being made" />
      <p className="text-xs text-muted">
        {reel.shots.map((s) => `Shot ${s.index + 1} is frame ${(frame.get(s.source_item_id) ?? 0) + 1}`).join(" · ")}
        {reel.cost_usd ? ` · US$${reel.cost_usd.toFixed(2)} for the clips, joining was free` : ""}
      </p>
      {reel.checks?.length ? (
        <ul className="flex flex-col gap-1 text-sm" aria-label="Reel checks">
          {reel.checks.map((c) => (
            <li key={c.name} className="flex items-start gap-2">
              {c.passed ? <Check aria-hidden className="mt-0.5 size-4 shrink-0 text-ok" /> : <Info aria-hidden className="mt-0.5 size-4 shrink-0 text-warn" />}
              <span>
                <span className="font-medium">{CHECK[c.name] ?? c.name}</span>
                <span className="sr-only">{c.passed ? " (fine)" : " (advice)"}</span>: <span className="text-muted">{c.detail}</span>
              </span>
            </li>
          ))}
        </ul>
      ) : null}
      {reel.out_of_date?.length ? (
        <div className="flex flex-col gap-1 rounded-control border border-warn/40 bg-warn/5 p-3 text-sm" role="status" aria-label="Reel out of date">
          <p className="font-medium">Out of date: a frame changed after this reel was made</p>
          <ul className="list-disc pl-5 text-muted">
            {reel.out_of_date.map((why) => (
              <li key={why}>{why}</li>
            ))}
          </ul>
          <p className="text-xs text-muted">This reel is kept as it is. To use the new pictures, make a new reel from the finished frames; nothing is remade on its own.</p>
        </div>
      ) : null}
      {stopped && reel.error ? <ErrorHelp title="The reel stopped" message={reel.error} tone="warn" /> : null}
      {reel.shots
        .filter((s) => s.can_retry)
        .map((s) => (
          <ShotAgain key={s.clip_id} scope={scope} reelId={reel.id} shot={s} />
        ))}
    </div>
  );
}

/** A frame of a post or of a campaign concept, as the reel maker needs it. */
export type ReelFrame = { id: string; ratio: string; state: string; url?: string | null; frame_index: number; language?: string | null };

/**
 * Several frames of a post, or of a campaign concept after Gate 1, cut together as one silent reel
 * (ADR-0038). Each shot is a clip from a finished frame, priced by Higgsfield before anything is made
 * (ADR-0064); joining the shots is free. Nothing starts until a person presses the button. `suggested`
 * only highlights the action, with `suggestedWhy` (the planner's reason, ADR-0038) or the frame rule; it never starts anything.
 */
export function ReelMaker({ scope, items, reels, canMake = true, level = 2, suggested = false, suggestedWhy = "" }: { scope: ReelScope; items: ReelFrame[]; reels: ReelInfo[]; canMake?: boolean; level?: 2 | 3; suggested?: boolean; suggestedWhy?: string }) {
  const info = useReelInfo();
  const make = useMakeReel(scope);
  const qc = useQueryClient();
  const frame = useMemo(() => new Map(items.map((i) => [i.id, i.frame_index])), [items]);
  // Finished frames of one size and language: a reel is cut from these.
  const byRatio = useMemo(() => {
    const m = new Map<string, ReelFrame[]>();
    for (const i of items) if (i.state === "ready" && i.url) m.set(groupKey(i), [...(m.get(groupKey(i)) ?? []), i]);
    return [...m.entries()].filter(([, v]) => v.length >= 2);
  }, [items]);
  const [open, setOpen] = useState(false);
  const [ratio, setRatio] = useState<string | null>(null);
  const [motion, setMotion] = useState<Record<string, string>>({});
  const [fade, setFade] = useState(true);
  const [final, setFinal] = useState(false);
  const [endCard, setEndCard] = useState(false);
  const chosenRatio = ratio ?? byRatio[0]?.[0] ?? null;
  const frames = useMemo(() => (byRatio.find(([r]) => r === chosenRatio)?.[1] ?? []).slice().sort((a, b) => a.frame_index - b.frame_index), [byRatio, chosenRatio]);
  const shots = frames.map((f) => ({ item_id: f.id, motion: (motion[f.id] ?? "").trim() || "A slow push in", duration: 5 }));
  const body = { shots, purpose: final ? ("final" as const) : ("draft" as const), transition: fade ? ("fade" as const) : ("cut" as const), end_card: endCard };
  const price = useReelPrice(scope, body, open && Boolean(info.data?.available) && shots.length >= 2);
  const waiting = reels.some((r) => r.state === "waiting" || r.state === "assembling");
  useEffect(() => {
    if (!waiting) return;
    // ADR-0008: clips render at Higgsfield for minutes; Higgsfield tells us, and the page looks again.
    const t = setInterval(() => {
      void qc.invalidateQueries({ queryKey: ["post-set"] });
      void qc.invalidateQueries({ queryKey: ["campaign"] });
    }, 15_000);
    return () => clearInterval(t);
  }, [waiting, qc]);
  if (!reels.length && !(canMake && byRatio.length)) return null;
  const Heading = level === 2 ? "h2" : "h3";
  return (
    <section className="flex flex-col gap-3" aria-label="Reels">
      <Heading className={level === 2 ? "display text-xl" : "text-sm font-semibold"}>Reels</Heading>
      {reels.map((r) => (
        <ReelCard key={r.id} reel={r} frame={frame} scope={scope} />
      ))}
      {info.data && !info.data.available ? <ResultBox ok={null} title="Reels are not available" note={info.data.note} /> : null}
      {canMake && info.data?.available && byRatio.length ? (
        open ? (
          <div className="flex flex-col gap-3 rounded-control border border-line p-3">
            {byRatio.length > 1 ? (
              <label className="flex items-center gap-2 text-sm">
                Size
                <select className="h-8 rounded-control border border-line bg-sunken px-2" value={chosenRatio ?? ""} onChange={(e) => setRatio(e.target.value)}>
                  {byRatio.map(([r]) => (
                    <option key={r} value={r}>
                      {groupLabel(r)}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
            <ol className="flex flex-col gap-2" aria-label="Shots, in the order they play">
              {frames.map((f, n) => (
                <li key={f.id} className="flex items-start gap-2">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={f.url ?? ""} alt={`Frame ${f.frame_index + 1}`} className="h-16 w-12 shrink-0 rounded-control border border-line object-cover" />
                  <label className="flex min-w-0 flex-1 flex-col gap-1 text-sm">
                    Shot {n + 1}: how should frame {f.frame_index + 1} move?
                    <input className="h-9 rounded-control border border-line bg-sunken px-2" value={motion[f.id] ?? ""} onChange={(e) => setMotion({ ...motion, [f.id]: e.target.value })} placeholder="A slow push in" />
                  </label>
                </li>
              ))}
            </ol>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" className="accent-[var(--athena-accent)]" checked={fade} onChange={(e) => setFade(e.target.checked)} />
              Cross-fade between shots (otherwise hard cuts)
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" className="accent-[var(--athena-accent)]" checked={endCard} onChange={(e) => setEndCard(e.target.checked)} />
              End on the last frame held still, so its words and logo finish sharp (free)
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" className="accent-[var(--athena-accent)]" checked={final} onChange={(e) => setFinal(e.target.checked)} />
              Final quality: costs more; leave off while trying ideas
            </label>
            <p className="text-xs text-muted" aria-live="polite">
              {price.data
                ? `Higgsfield's price: US$${price.data.total_usd.toFixed(2)} for ${price.data.shots.length} shots with ${price.data.label} (${price.data.shots.map((s) => `US$${s.usd.toFixed(2)}`).join(" + ")}). Joining them is free. The reel has no sound.`
                : price.error
                  ? `Higgsfield did not give a price: ${price.error.message}`
                  : "Asking Higgsfield for the price…"}
            </p>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="ai" disabled={make.isPending || shots.length < 2} onClick={() => make.mutate(body, { onSuccess: () => setOpen(false) })}>
                <Sparkles aria-hidden /> {make.isPending ? "Starting…" : `Make the reel${price.data ? ` (US$${price.data.total_usd.toFixed(2)})` : ""}`}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
                Cancel
              </Button>
            </div>
            {make.error ? <ResultBox ok={false} title="Could not do that" note={make.error.message} /> : null}
          </div>
        ) : (
          <div className={suggested ? "flex flex-col gap-2 rounded-control border border-accent/40 bg-accent/5 p-3" : undefined}>
            {suggested ? (
              <p className="flex items-center gap-2 text-sm font-medium" data-testid="reel-suggested">
                <Sparkles aria-hidden className="size-4 text-accent" /> Suggested for this post
                <span className="font-normal text-muted">: {suggestedWhy || "it has several frames and a video placement."}</span>
              </p>
            ) : null}
            <div>
              <Button size="sm" variant={suggested ? "primary" : "secondary"} onClick={() => setOpen(true)}>
                <Film aria-hidden /> Make a reel from these frames
              </Button>
            </div>
          </div>
        )
      ) : null}
    </section>
  );
}
