"use client";

import { type AssetEditPlan, type FileInfo, useApplyEdit, useProposeEdit } from "@athena/api-client";
import { Columns2, History, Sparkles } from "lucide-react";
import { useState } from "react";

import { AiProgress } from "@/components/ai-progress";
import { ResultBox } from "@/components/result-box";
import { Button, wrapOnPhone } from "@/components/ui/button";

const usd = (n: number) => "US" + String.fromCharCode(36) + n.toFixed(2);

const KIND: Record<AssetEditPlan["kind"], string> = {
  text_layout: "Change the text or layout",
  replace_photo: "Use another photo",
  edit_image: "Edit the picture",
};

/**
 * Edit with AI on one picture (ADR-0054): say what to change, see the typed change and its cost,
 * apply it as a new version. Text and layout changes and photo swaps are free; image edits are metered.
 */
export function EditWithAI({
  itemId,
  photos = [],
  version = 1,
  canRestore = false,
  regenerateUsd = null,
  currentUrl = null,
  previousUrl = null,
  change = null,
}: {
  itemId: string;
  photos?: FileInfo[];
  version?: number;
  canRestore?: boolean;
  /** Set for a generated picture: a fresh one can be made for about this much. */
  regenerateUsd?: number | null;
  /** ADR-0054: the picture now and the one it replaced, to compare side by side. */
  currentUrl?: string | null;
  previousUrl?: string | null;
  /** What this version changed: the edit asked for, or "Made again". */
  change?: string | null;
}) {
  const [open, setOpen] = useState(false);
  const [compare, setCompare] = useState(false);
  const [again, setAgain] = useState(false);
  const [message, setMessage] = useState("");
  const [attach, setAttach] = useState<string | null>(null);
  const propose = useProposeEdit(itemId);
  const { apply, restore, regenerate } = useApplyEdit(itemId);
  const proposal = propose.data;
  const id = `edit-${itemId}`;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="ai" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
          <Sparkles aria-hidden /> Edit with AI
        </Button>
        {regenerateUsd != null ? (
          <Button size="sm" variant="ai" aria-expanded={again} onClick={() => setAgain(!again)}>
            <Sparkles aria-hidden /> Regenerate
          </Button>
        ) : null}
        {canRestore ? (
          <Button size="sm" variant="ghost" disabled={restore.isPending} onClick={() => restore.mutate()}>
            <History aria-hidden /> Use the previous version
          </Button>
        ) : null}
        {previousUrl && currentUrl ? (
          <Button size="sm" variant="ghost" aria-expanded={compare} aria-controls={`${id}-compare`} onClick={() => setCompare(!compare)}>
            <Columns2 aria-hidden /> Compare
          </Button>
        ) : null}
        {version > 1 ? <span className="self-center text-xs text-muted">Version {version}</span> : null}
      </div>
      {compare && previousUrl && currentUrl ? (
        <figure id={`${id}-compare`} className="flex flex-col gap-2 rounded-control border border-line bg-sunken p-3 text-sm">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="flex flex-col gap-1">
              <span className="text-xs text-muted">Before (version {Math.max(1, version - 1)})</span>
              {/* eslint-disable-next-line @next/next/no-img-element -- signed storage URL, static export */}
              <img src={previousUrl} alt={`Version ${Math.max(1, version - 1)}, before the change`} className="w-full rounded-control border border-line" />
            </div>
            <div className="flex flex-col gap-1">
              <span className="text-xs text-muted">Now (version {version})</span>
              {/* eslint-disable-next-line @next/next/no-img-element -- signed storage URL, static export */}
              <img src={currentUrl} alt={`Version ${version}, now`} className="w-full rounded-control border border-line" />
            </div>
          </div>
          {change ? <figcaption className="text-muted">What changed: {change}</figcaption> : null}
        </figure>
      ) : null}
      {again && regenerateUsd != null ? (
        <div className="flex flex-col gap-2 rounded-control border border-accent-line bg-sunken p-3 text-sm" role="group" aria-label="Regenerate the picture">
          <p>Make a fresh picture from the post&apos;s idea? The text and template stay, and this version stays one click away. About {usd(regenerateUsd)} on the agency&apos;s account.</p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="ai" className={wrapOnPhone} disabled={regenerate.isPending} onClick={() => regenerate.mutate(undefined, { onSuccess: () => setAgain(false) })}>
              <Sparkles aria-hidden />
              {regenerate.isPending ? "Starting…" : `Regenerate (about ${usd(regenerateUsd)})`}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setAgain(false)}>
              Cancel
            </Button>
          </div>
          {regenerate.error ? <ResultBox ok={false} title="Could not regenerate it" note={regenerate.error.message} /> : null}
        </div>
      ) : null}
      {open ? (
        <div id={id} className="flex flex-col gap-2 rounded-control border border-accent-line bg-sunken p-3">
          <label htmlFor={`${id}-msg`} className="text-sm font-medium text-fg">
            What should change?
          </label>
          <textarea
            id={`${id}-msg`}
            rows={3}
            className="w-full rounded-control border border-accent-line bg-surface px-3 py-2 text-sm text-fg placeholder:text-faint"
            placeholder="e.g. shorter headline · use the photo I attached · warmer light, less clutter on the table"
            value={message}
            onChange={(e) => setMessage(e.target.value)}
          />
          {photos.length ? (
            <label className="flex flex-col gap-1 text-sm">
              <span className="text-muted">Attach a photo (optional)</span>
              <select className="h-9 w-full min-w-0 rounded-control border border-accent-line bg-surface px-2 text-sm text-fg" value={attach ?? ""} onChange={(e) => setAttach(e.target.value || null)}>
                <option value="">None</option>
                {photos.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.filename}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <div>
            <Button size="sm" variant="ai" disabled={propose.isPending || message.trim().length < 3} onClick={() => propose.mutate({ message, fileIds: attach ? [attach] : [] })}>
              <Sparkles aria-hidden />
              {propose.isPending ? "Thinking…" : "Show me the change"}
            </Button>
            <AiProgress action={propose} what="Working out the change" />
          </div>
          {propose.error ? <ResultBox ok={false} title="Could not do that" note={propose.error.message} /> : null}
          {proposal ? (
            <div className="flex flex-col gap-2 rounded-control border border-line bg-surface p-3 text-sm" role="status">
              <b className="text-accent">{KIND[proposal.plan.kind]}</b>
              <span className="text-fg">{proposal.plan.summary}</span>
              {proposal.plan.headline ? <span className="text-muted">Headline: {proposal.plan.headline}</span> : null}
              {proposal.plan.instruction ? <span className="text-muted">Change: {proposal.plan.instruction}</span> : null}
              <span className="text-xs text-muted">{proposal.note}</span>
              <div className="flex gap-2">
                <Button
                  size="sm"
                  variant="ai"
                  disabled={apply.isPending}
                  onClick={() =>
                    apply.mutate(proposal.plan, {
                      onSuccess: () => {
                        setOpen(false);
                        setMessage("");
                        propose.reset();
                      },
                    })
                  }
                >
                  <Sparkles aria-hidden />
                  {apply.isPending ? "Starting…" : proposal.cost_usd ? `Apply (about US$${proposal.cost_usd.toFixed(2)})` : "Apply (free)"}
                </Button>
                <Button size="sm" variant="ghost" onClick={() => propose.reset()}>
                  Cancel
                </Button>
              </div>
              {apply.error ? <ResultBox ok={false} title="Could not apply it" note={apply.error.message} /> : null}
            </div>
          ) : null}
        </div>
      ) : null}
      {restore.error ? <ResultBox ok={false} title="Could not go back" note={restore.error.message} /> : null}
    </div>
  );
}
