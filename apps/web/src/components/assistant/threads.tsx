"use client";

import { type AssistantThread, useAssistantThreadActions, useAssistantThreads } from "@athena/api-client";
import { Check, Gauge, LoaderCircle, Pencil, SquarePen, Trash2, X } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";

const when = (iso: string) => {
  const d = new Date(iso);
  const today = new Date();
  return d.toDateString() === today.toDateString()
    ? d.toLocaleTimeString("en-SG", { hour: "numeric", minute: "2-digit" })
    : d.toLocaleDateString("en-SG", { day: "numeric", month: "short" });
};

const tokens = (n: number) => (n >= 1000 ? `${(n / 1000).toFixed(n >= 10_000 ? 0 : 1)}k` : String(n));

/** A title that becomes a text box to rename it. */
function Rename({ value, label, onSave, onCancel, busy }: { value: string; label: string; onSave: (t: string) => void; onCancel: () => void; busy: boolean }) {
  const [text, setText] = useState(value);
  return (
    <form
      className="flex min-w-0 flex-1 items-center gap-1"
      onSubmit={(e) => {
        e.preventDefault();
        if (text.trim()) onSave(text.trim());
      }}
    >
      <input
        autoFocus
        aria-label={label}
        maxLength={120}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") onCancel();
        }}
        className="h-8 min-w-0 flex-1 rounded-control border border-accent-line bg-sunken px-2 text-[13px] text-fg"
      />
      <Button type="submit" size="sm" variant="ghost" aria-label="Save the name" disabled={busy || !text.trim()}>
        <Check aria-hidden />
      </Button>
      <Button type="button" size="sm" variant="ghost" aria-label="Cancel renaming" onClick={onCancel}>
        <X aria-hidden />
      </Button>
    </form>
  );
}

/**
 * The open conversation's name (click to rename) and how much the assistant reads each turn: the tokens
 * the model read for the latest answer, as metered, and how many recent messages it still sees (ADR-0066).
 */
export function ThreadBar({ thread, clientId, disabled }: { thread?: AssistantThread; clientId: string | null; disabled: boolean }) {
  const { rename } = useAssistantThreadActions(clientId);
  const [editing, setEditing] = useState(false);
  if (!thread) return null;
  const ctx = thread.context;
  return (
    <div className="flex items-center gap-2 border-b border-line px-3.5 py-1.5 text-[12px] text-muted">
      {editing ? (
        <Rename
          value={thread.title ?? "New chat"}
          label="Name of this conversation"
          busy={rename.isPending}
          onCancel={() => setEditing(false)}
          onSave={(title) => rename.mutate({ id: thread.id, title }, { onSuccess: () => setEditing(false) })}
        />
      ) : (
        <button
          type="button"
          disabled={disabled || !thread.messages.length}
          onClick={() => setEditing(true)}
          className="flex min-w-0 flex-1 items-center gap-1 text-left text-fg disabled:cursor-default"
          title="Rename this conversation"
        >
          <span className="truncate font-medium">{thread.title ?? "New chat"}</span>
          {thread.messages.length ? <Pencil aria-hidden className="size-3 shrink-0 text-muted" /> : null}
          <span className="sr-only">: rename</span>
        </button>
      )}
      {ctx && !editing ? (
        <span
          className="flex shrink-0 items-center gap-1"
          title={`The model read ${ctx.last_input_tokens ?? 0} tokens for the latest answer (instructions, the page, the last ${ctx.history_messages} messages and what it looked up). It sees the last ${ctx.remembered} of ${ctx.messages} messages here.`}
        >
          <Gauge aria-hidden className="size-3.5" />
          <span>
            {ctx.last_input_tokens ? `${tokens(ctx.last_input_tokens)} tokens` : "No answers yet"}
            {ctx.messages > ctx.history_messages ? ` · sees last ${ctx.remembered} of ${ctx.messages}` : ""}
          </span>
        </span>
      ) : null}
    </div>
  );
}

/** Every conversation: open one, start a new one, rename or delete. Shown over the messages. */
export function ThreadList({ clientId, currentId, onClose }: { clientId: string | null; currentId?: string; onClose: () => void }) {
  const list = useAssistantThreads(true);
  const { start, open, rename, remove } = useAssistantThreadActions(clientId);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const error = start.error ?? open.error ?? rename.error ?? remove.error;
  return (
    <section aria-label="Conversations" className="absolute inset-0 z-10 flex flex-col gap-2 overflow-y-auto bg-surface p-3.5">
      <div className="flex items-center gap-2">
        <h2 className="flex-1 text-sm font-semibold text-fg">Conversations</h2>
        <Button type="button" size="sm" variant="secondary" disabled={start.isPending} onClick={() => start.mutate(undefined, { onSuccess: onClose })}>
          <SquarePen aria-hidden /> New chat
        </Button>
        <Button type="button" size="sm" variant="ghost" aria-label="Back to the conversation" onClick={onClose}>
          <X aria-hidden />
        </Button>
      </div>
      {list.isLoading ? (
        <p className="flex items-center gap-2 text-[13px] text-muted">
          <LoaderCircle aria-hidden className="size-4 animate-spin" /> Loading…
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="text-[12px] text-bad">
          {error.message}
        </p>
      ) : null}
      <ul className="flex flex-col gap-1" aria-label="Your conversations">
        {(list.data ?? []).map((t) => (
          <li key={t.id} className={`flex items-start gap-1 rounded-control border px-2 py-1.5 ${t.id === currentId ? "border-accent-line bg-accent-soft" : "border-line"}`}>
            {renaming === t.id ? (
              <Rename
                value={t.title}
                label={`New name for ${t.title}`}
                busy={rename.isPending}
                onCancel={() => setRenaming(null)}
                onSave={(title) => rename.mutate({ id: t.id, title }, { onSuccess: () => setRenaming(null) })}
              />
            ) : deleting === t.id ? (
              <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2 text-[13px]">
                <span className="min-w-0 flex-1 truncate text-fg">Delete “{t.title}”?</span>
                <Button type="button" size="sm" variant="secondary" disabled={remove.isPending} onClick={() => remove.mutate(t.id, { onSuccess: () => setDeleting(null) })}>
                  Delete
                </Button>
                <Button type="button" size="sm" variant="ghost" onClick={() => setDeleting(null)}>
                  Keep
                </Button>
              </div>
            ) : (
              <>
                <button
                  type="button"
                  aria-current={t.id === currentId ? "true" : undefined}
                  disabled={open.isPending}
                  onClick={() => (t.id === currentId ? onClose() : open.mutate(t.id, { onSuccess: onClose }))}
                  className="flex min-w-0 flex-1 flex-col text-left"
                >
                  <span className="flex items-baseline gap-2">
                    <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-fg">{t.title}</span>
                    <span className="shrink-0 text-[11px] text-muted">{when(t.updated_at)}</span>
                  </span>
                  <span className="truncate text-[12px] text-muted">{t.messages ? `${t.messages} messages · ${t.preview}` : "Empty"}</span>
                </button>
                <Button type="button" size="sm" variant="ghost" aria-label={`Rename ${t.title}`} onClick={() => setRenaming(t.id)}>
                  <Pencil aria-hidden />
                </Button>
                <Button type="button" size="sm" variant="ghost" aria-label={`Delete ${t.title}`} onClick={() => setDeleting(t.id)}>
                  <Trash2 aria-hidden />
                </Button>
              </>
            )}
          </li>
        ))}
      </ul>
      {list.data && !list.data.length ? <p className="text-[13px] text-muted">No conversations yet.</p> : null}
    </section>
  );
}
