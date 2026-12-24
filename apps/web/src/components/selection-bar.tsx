"use client";

import { CheckSquare, Square, Trash2 } from "lucide-react";
import { useState } from "react";

import { ResultBox } from "@/components/result-box";
import { Button } from "@/components/ui/button";

/**
 * Select all, clear, and delete the selected files, with a confirm first (the basics for any list of
 * attachments). `what` names the things, plural ("photos and videos", "attachments").
 */
export function SelectionBar({
  what,
  ids,
  selected,
  onSelect,
  onDelete,
  deleteNote,
  verb = "Delete",
}: {
  what: string;
  ids: string[];
  selected: string[];
  onSelect: (ids: string[]) => void;
  onDelete: (ids: string[]) => Promise<void>;
  deleteNote: string;
  /** "Delete" removes the files; "Remove" only takes them off a list. */
  verb?: "Delete" | "Remove";
}) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const picked = selected.filter((id) => ids.includes(id));
  if (!ids.length) return null;
  const all = picked.length === ids.length;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label={`Select ${what}`}>
        <Button type="button" size="sm" variant="ghost" onClick={() => onSelect(all ? [] : ids)}>
          {all ? <Square aria-hidden /> : <CheckSquare aria-hidden />} {all ? "Clear selection" : `Select all (${ids.length})`}
        </Button>
        <Button type="button" size="sm" variant="ghost" disabled={!picked.length || busy} onClick={() => setConfirming(true)}>
          <Trash2 aria-hidden /> {verb} selected{picked.length ? ` (${picked.length})` : ""}
        </Button>
        <span className="text-xs text-muted">{picked.length} of {ids.length} selected</span>
      </div>
      {confirming ? (
        <div className="flex flex-col gap-2 rounded-control border border-bad/40 bg-bad/10 p-3 text-sm" role="group" aria-label={`Confirm: ${verb.toLowerCase()} ${what}`}>
          <p>
            {verb} {picked.length} {picked.length === 1 ? "file" : "files"}? {deleteNote}
          </p>
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              size="sm"
              variant="primary"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                setError(null);
                try {
                  await onDelete(picked);
                  setConfirming(false);
                } catch (e) {
                  setError(e instanceof Error ? e.message : String(e));
                } finally {
                  setBusy(false);
                }
              }}
            >
              {busy ? (verb === "Delete" ? "Deleting…" : "Removing…") : `Yes, ${verb.toLowerCase()} ${picked.length}`}
            </Button>
            <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => setConfirming(false)}>
              Keep them
            </Button>
          </div>
        </div>
      ) : null}
      {error ? <ResultBox ok={false} title="Could not delete them all" note={error} /> : null}
    </div>
  );
}
