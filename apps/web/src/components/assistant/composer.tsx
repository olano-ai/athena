"use client";

import { type AssistantAttachment, useApi } from "@athena/api-client";
import { ArrowUp, Mic, Paperclip, Square } from "lucide-react";
import { type ReactNode, type Ref, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";

import { type Pending, PendingChip } from "./attachments";
import { useSpeech } from "./use-speech";

export const MAX_FILES = 10;

export type ComposerHandle = { addFiles: (files: File[]) => void; focus: () => void };

/**
 * The message box: grows with the text, Enter sends and Shift+Enter starts a new line. Files can be
 * attached with the clip, dropped on the panel or pasted; each uploads at once and shows its state.
 * The microphone types what people say as they speak (the browser's own speech recognition).
 */
export function Composer({
  ref,
  busy,
  onSend,
  footer,
}: {
  ref?: Ref<ComposerHandle>;
  busy: boolean;
  onSend: (text: string, attachments: AssistantAttachment[]) => void;
  footer?: ReactNode;
}) {
  const api = useApi();
  const [text, setText] = useState("");
  const [files, setFiles] = useState<Pending[]>([]);
  const box = useRef<HTMLTextAreaElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const before = useRef(""); // the text typed before dictation started
  const speech = useSpeech((heard) => setText(before.current + (before.current && heard ? " " : "") + heard.trimStart()));

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 168)}px`;
  }, [text]);

  const update = (key: string, patch: Partial<Pending>) => setFiles((fs) => fs.map((f) => (f.key === key ? { ...f, ...patch } : f)));

  const addFiles = (incoming: File[]) => {
    const room = MAX_FILES - files.length;
    const take = incoming.slice(0, Math.max(0, room));
    const added: Pending[] = take.map((file) => ({
      key: `${file.name}-${file.size}-${Math.random().toString(36).slice(2)}`,
      file,
      preview: file.type.startsWith("image/") ? URL.createObjectURL(file) : null,
      status: "uploading",
    }));
    setFiles((fs) => [...fs, ...added]);
    for (const p of added) {
      api
        .uploadAssistantAttachment(p.file)
        .then((attachment) => update(p.key, { status: "ready", attachment }))
        .catch((e: unknown) => update(p.key, { status: "error", error: e instanceof Error ? e.message : "Upload failed" }));
    }
  };

  useImperativeHandle(ref, () => ({ addFiles, focus: () => box.current?.focus() }));

  const remove = (key: string) =>
    setFiles((fs) => {
      const gone = fs.find((f) => f.key === key);
      if (gone?.preview) URL.revokeObjectURL(gone.preview);
      return fs.filter((f) => f.key !== key);
    });

  const uploading = files.some((f) => f.status === "uploading");
  const ready = files.filter((f) => f.status === "ready" && f.attachment).map((f) => f.attachment!);
  const canSend = !busy && !uploading && (text.trim().length > 0 || ready.length > 0);

  const send = () => {
    if (!canSend) return;
    if (speech.listening) speech.stop();
    onSend(text.trim() || "(see the attached files)", ready);
    setText("");
    for (const f of files) if (f.preview) URL.revokeObjectURL(f.preview);
    setFiles([]);
  };

  const toggleMic = () => {
    if (speech.listening) {
      speech.stop();
      return;
    }
    before.current = text.trimEnd();
    speech.start();
    box.current?.focus();
  };

  return (
    <form
      className="flex flex-col gap-2 border-t border-line p-3"
      onSubmit={(e) => {
        e.preventDefault();
        send();
      }}
    >
      {files.length ? (
        <div className="flex flex-wrap gap-1.5" aria-label="Attached files">
          {files.map((p) => (
            <PendingChip key={p.key} p={p} onRemove={() => remove(p.key)} />
          ))}
        </div>
      ) : null}
      <div
        className={`flex items-end gap-1 rounded-2xl border bg-sunken p-1.5 transition-colors ${
          speech.listening ? "border-accent" : "border-line focus-within:border-accent-line"
        }`}
      >
        <input
          ref={picker}
          type="file"
          multiple
          hidden
          onChange={(e) => {
            addFiles(Array.from(e.target.files ?? []));
            e.target.value = "";
          }}
        />
        <button
          type="button"
          onClick={() => picker.current?.click()}
          disabled={files.length >= MAX_FILES}
          aria-label="Attach files"
          title="Attach files: images, audio, video, PDF, PowerPoint, Word, text…"
          className="grid size-9 shrink-0 place-items-center rounded-xl text-muted hover:bg-raised hover:text-fg disabled:opacity-40"
        >
          <Paperclip aria-hidden className="size-[18px]" />
        </button>
        <textarea
          ref={box}
          rows={1}
          aria-label="Ask the assistant"
          data-focus="frame"
          placeholder={speech.listening ? "Listening… speak now" : "Ask, or say what to change"}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              send();
            }
          }}
          onPaste={(e) => {
            const pasted = Array.from(e.clipboardData.files);
            if (pasted.length) {
              e.preventDefault();
              addFiles(pasted);
            }
          }}
          className="max-h-[168px] min-h-9 min-w-0 flex-1 resize-none bg-transparent px-1 py-2 text-sm leading-5 text-fg outline-none placeholder:text-faint"
        />
        {speech.supported ? (
          <button
            type="button"
            onClick={toggleMic}
            aria-pressed={speech.listening}
            aria-label={speech.listening ? "Stop voice input" : "Speak your message"}
            title={speech.listening ? "Stop listening" : "Speak: the words appear as you talk"}
            className={`grid size-9 shrink-0 place-items-center rounded-xl ${
              speech.listening ? "animate-pulse bg-accent text-black" : "text-muted hover:bg-raised hover:text-fg"
            }`}
          >
            {speech.listening ? <Square aria-hidden className="size-3.5 fill-current" /> : <Mic aria-hidden className="size-[18px]" />}
          </button>
        ) : null}
        <button
          type="submit"
          disabled={!canSend}
          aria-label="Send"
          title={uploading ? "Wait for the files to upload" : "Send (Enter)"}
          className="grid size-9 shrink-0 place-items-center rounded-xl bg-accent text-black disabled:opacity-40"
        >
          <ArrowUp aria-hidden className="size-[18px]" />
        </button>
      </div>
      {footer}
      {speech.error ? (
        <p role="alert" className="text-[12px] text-bad">
          {speech.error}
        </p>
      ) : (
        <p className="sr-only" aria-live="polite">
          {speech.listening ? "Listening" : ""}
        </p>
      )}
    </form>
  );
}
