"use client";

import { type VideoClip, useMakeVideo, useVideoInfo, useVideoPrice } from "@athena/api-client";
import { Clapperboard, Sparkles } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { ResultBox } from "@/components/result-box";
import { Button } from "@/components/ui/button";

/**
 * A short clip from a finished picture (ADR-0008). The picture, with its text and logo, is the first
 * frame; the person says how it moves and sees Higgsfield's own price for that exact clip (length and
 * sound) before anything is made (ADR-0064).
 */
export function VideoMaker({ itemId, clips = [] }: { itemId: string; clips?: VideoClip[] }) {
  const info = useVideoInfo();
  const make = useMakeVideo(itemId);
  const [open, setOpen] = useState(false);
  const [motion, setMotion] = useState("");
  const [duration, setDuration] = useState(5);
  const [sound, setSound] = useState(false);
  const models = info.data?.models ?? [];
  const [final, setFinal] = useState(false); // draft by default: the cheaper model (cost, ADR-0044)
  const model = models.find((m) => m.purpose === (final ? "final" : "draft")) ?? models[models.length - 1];
  const lengths = model?.durations?.length ? model.durations : [5, 10];
  const price = useVideoPrice(itemId, duration, sound, open && Boolean(info.data?.available), final ? "final" : "draft");
  const id = `motion-${itemId}`;
  const qc = useQueryClient();
  const waiting = clips.some((c) => !c.url && c.state !== "needs_attention");
  useEffect(() => {
    if (!waiting) return;
    // ADR-0008: clips render at the provider for minutes; look again until they are in.
    const t = setInterval(() => void qc.invalidateQueries(), 20_000);
    return () => clearInterval(t);
  }, [waiting, qc]);
  return (
    <div className="flex flex-col gap-2">
      {clips.map((c) =>
        c.url ? (
          <video key={c.id} src={c.url} controls playsInline className="w-full rounded-control border border-line" aria-label={`A ${c.duration}-second clip`} />
        ) : (
          <p key={c.id} className={`text-xs ${c.state === "needs_attention" ? "text-warn" : "text-muted"}`}>
            {c.state === "needs_attention"
              ? `The clip could not be made${c.error ? `: ${c.error}` : "."}`
              : "Making a clip: this takes a few minutes, and the page updates when it is ready."}
          </p>
        ),
      )}
      {info.data?.available ? (
        open ? (
          <div className="flex flex-col gap-2 rounded-control border border-line p-2">
            <label htmlFor={id} className="text-sm">
              How should it move?
            </label>
            <textarea
              id={id}
              rows={2}
              className="rounded-control border border-line bg-sunken p-2 text-sm"
              value={motion}
              onChange={(e) => setMotion(e.target.value)}
              placeholder="Steam rises from the pastry; a slow push in"
            />
            <label className="flex items-center gap-2 text-sm">
              Length
              <select className="h-8 rounded-control border border-line bg-sunken px-2" value={duration} onChange={(e) => setDuration(Number(e.target.value))}>
                {lengths.map((d) => (
                  <option key={d} value={d}>
                    {d} seconds
                  </option>
                ))}
              </select>
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" className="accent-[var(--athena-accent)]" checked={final} onChange={(e) => setFinal(e.target.checked)} />
              Final quality: costs more; leave off while trying ideas
            </label>
            {model?.sound ? (
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="accent-[var(--athena-accent)]" checked={sound} onChange={(e) => setSound(e.target.checked)} />
                Generated sound
              </label>
            ) : null}
            <p className="text-xs text-muted" aria-live="polite">
              {price.data
                ? `Higgsfield's price: US$${price.data.usd.toFixed(2)} for ${price.data.duration} seconds with ${price.data.label}${price.data.sound ? ", with sound" : ""}.`
                : price.error
                  ? `Higgsfield did not give a price: ${price.error.message}`
                  : "Asking Higgsfield for the price…"}
            </p>
            <div className="flex flex-wrap gap-2">
              <Button
                size="sm"
                variant="ai"
                disabled={make.isPending || motion.trim().length < 3}
                onClick={() => make.mutate({ motion, duration, purpose: final ? "final" : "draft", sound }, { onSuccess: () => setOpen(false) })}
              >
                <Sparkles aria-hidden />
                {make.isPending ? "Making…" : `Make it${price.data ? ` (US$${price.data.usd.toFixed(2)})` : ""}`}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
                Cancel
              </Button>
            </div>
            {make.error ? <ResultBox ok={false} title="Could not do that" note={make.error.message} /> : null}
          </div>
        ) : (
          <div>
            <Button size="sm" variant="ai" onClick={() => setOpen(true)}>
              <Sparkles aria-hidden />
              <Clapperboard aria-hidden /> Make a short video
            </Button>
          </div>
        )
      ) : null}
    </div>
  );
}
