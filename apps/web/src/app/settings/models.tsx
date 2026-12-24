"use client";

import { ListLoading } from "@/components/loading";
import { type ModelSettings, useModelSettings, useRestoreModels, useSaveModels } from "@athena/api-client";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { ErrorHelp } from "@/components/error-help";

const PROVIDER_NAMES: Record<string, string> = {
  anthropic: "Anthropic",
  openai: "OpenAI API",
  openai_codex: "ChatGPT plan",
  google_ai: "Google Gemini",
};

type Option = ModelSettings["catalogue"][number];
type Reasoning = "low" | "medium" | "high";
type Choice = { primary: string; fallback: string; reasoning: Reasoning | null };

const REASONING_LABEL: Record<Reasoning, string> = {
  low: "Low: quickest and cheapest",
  medium: "Medium",
  high: "High: thinks longest, costs most",
};
type Draft = Record<string, Choice>;

const when = (iso: string) =>
  new Date(iso).toLocaleDateString("en-SG", { day: "numeric", month: "short", year: "numeric" });

const price = (o: Option) =>
  o.usd_per_mtok_in === 0 && o.usd_per_mtok_out === 0
    ? "ChatGPT plan, no extra cost"
    : `$${o.usd_per_mtok_in} / $${o.usd_per_mtok_out} per 1M tokens`;

function draftFrom(data: ModelSettings): Draft {
  return Object.fromEntries(
    data.tasks.map((t) => [t.task, { primary: t.primary, fallback: t.fallbacks[0] ?? "", reasoning: t.reasoning ?? null }]),
  );
}

function groupByProvider(options: Option[]): [string, Option[]][] {
  const groups = new Map<string, Option[]>();
  for (const o of options) groups.set(o.provider, [...(groups.get(o.provider) ?? []), o]);
  return [...groups.entries()];
}

function ModelSelect(props: {
  id: string;
  options: Option[];
  value: string;
  onChange: (v: string) => void;
  allowNone?: boolean;
}) {
  return (
    <select
      id={props.id}
      value={props.value}
      onChange={(e) => props.onChange(e.target.value)}
      className="h-11 w-full rounded-control border border-line-strong bg-sunken px-3 text-base text-fg"
    >
      {props.allowNone ? <option value="">No fallback</option> : null}
      {groupByProvider(props.options).map(([provider, opts]) => (
        <optgroup key={provider} label={PROVIDER_NAMES[provider] ?? provider}>
          {opts.map((o) => (
            <option key={o.ref} value={o.ref} disabled={!o.available && o.ref !== props.value}>
              {`${o.label}: ${price(o)}${o.available ? "" : " (needs a key)"}`}
            </option>
          ))}
        </optgroup>
      ))}
    </select>
  );
}

export function Models() {
  const settings = useModelSettings();
  const save = useSaveModels();
  const restore = useRestoreModels();
  // Only what staff changed since the last save; everything else comes from the server.
  const [edits, setEdits] = useState<Draft>({});
  const [savedId, setSavedId] = useState<number | null>(null);
  const data = settings.data;

  if (settings.isError) {
    return (
      <p role="alert" className="text-bad">
        {settings.error.message}
      </p>
    );
  }
  if (!data) return <ListLoading label="Loading the models" />;

  const original = draftFrom(data);
  const draft: Draft = { ...original, ...edits };
  const changed = Object.keys(edits).filter(
    (k) =>
      draft[k]?.primary !== original[k]?.primary ||
      draft[k]?.fallback !== original[k]?.fallback ||
      draft[k]?.reasoning !== original[k]?.reasoning,
  );
  const error = save.error?.message ?? restore.error?.message;

  const onSave = () => {
    const routes = Object.fromEntries(
      changed.map((k) => {
        const c = draft[k] as Choice;
        return [k, { primary: c.primary, fallbacks: c.fallback ? [c.fallback] : [], reasoning: c.reasoning }];
      }),
    );
    save.mutate(
      { routes },
      {
        onSuccess: (r) => {
          setEdits({});
          setSavedId(r.current?.id ?? null);
        },
      },
    );
  };

  return (
    <div className="flex flex-col gap-4">
      <p className="max-w-2xl text-sm text-muted">
        Choose the model for each kind of work. A model needs its provider&apos;s key or login above. Prices are list
        prices checked on {data.catalogue[0]?.checked}. No choice has been evaluated on the golden set yet, so compare
        results before relying on a change.
      </p>
      <div className="grid gap-4 md:grid-cols-2">
        {data.tasks.map((task) => {
          const options = data.catalogue.filter((o) => task.needs.every((n) => o.capabilities.includes(n)));
          const d = draft[task.task] ?? { primary: task.primary, fallback: "", reasoning: null };
          const levels = (data.catalogue.find((o) => o.ref === d.primary)?.reasoning ?? []) as Reasoning[];
          const set = (patch: Partial<Choice>) => setEdits({ ...edits, [task.task]: { ...d, ...patch } });
          return (
            <Card key={task.task} className="flex flex-col gap-3">
              <div>
                <h3 className="font-medium text-fg">{task.label}</h3>
                <p className="text-sm text-muted">{task.description}</p>
              </div>
              <div className="flex flex-col gap-2">
                <Label htmlFor={`${task.task}-primary`}>Model</Label>
                <ModelSelect
                  id={`${task.task}-primary`}
                  options={options}
                  value={d.primary}
                  onChange={(v) => {
                    const takes = data.catalogue.find((o) => o.ref === v)?.reasoning ?? [];
                    set({
                      primary: v,
                      fallback: d.fallback === v ? "" : d.fallback,
                      reasoning: d.reasoning && takes.includes(d.reasoning) ? d.reasoning : null,
                    });
                  }}
                />
              </div>
              <div className="flex flex-col gap-2">
                <Label htmlFor={`${task.task}-fallback`}>If it fails, use</Label>
                <ModelSelect
                  id={`${task.task}-fallback`}
                  options={options.filter((o) => o.ref !== d.primary)}
                  value={d.fallback}
                  onChange={(v) => set({ fallback: v })}
                  allowNone
                />
              </div>
              {levels.length ? (
                <div className="flex flex-col gap-2">
                  <Label htmlFor={`${task.task}-reasoning`}>Reasoning</Label>
                  <select
                    id={`${task.task}-reasoning`}
                    value={d.reasoning ?? ""}
                    onChange={(e) => set({ reasoning: (e.target.value || null) as Reasoning | null })}
                    className="h-11 w-full rounded-control border border-line-strong bg-sunken px-3 text-base text-fg"
                  >
                    <option value="">The model&apos;s default</option>
                    {levels.map((l) => (
                      <option key={l} value={l}>
                        {REASONING_LABEL[l]}
                      </option>
                    ))}
                  </select>
                </div>
              ) : null}
              <p className="text-sm text-muted">
                {task.source === "saved" ? "Saved choice" : "Default"} · not evaluated yet
              </p>
            </Card>
          );
        })}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="primary" disabled={changed.length === 0 || save.isPending} onClick={onSave}>
          {save.isPending
            ? "Saving…"
            : changed.length
              ? `Save ${changed.length} change${changed.length > 1 ? "s" : ""}`
              : "No changes"}
        </Button>
        {savedId && !changed.length ? <p className="text-sm text-ok">Saved as version {savedId}.</p> : null}
      </div>
      <div id="models-error">{error ? <ErrorHelp title="Not saved" message={error} where="Settings, Models" /> : null}</div>

      {data.history.length ? (
        <div className="flex flex-col gap-2">
          <h3 className="font-medium text-fg">History</h3>
          <ul className="flex flex-col divide-y divide-line rounded-card border border-line bg-surface">
            {data.history.map((v) => (
              <li key={v.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-sm">
                <span>
                  <span className="font-mono">v{v.id}</span> · {v.saved_by} · {when(v.created_at)}
                  {v.note ? <span className="text-muted"> · {v.note}</span> : null}
                </span>
                {v.id === data.current?.id ? (
                  <span className="text-muted">In use</span>
                ) : (
                  <Button size="sm" variant="ghost" onClick={() => restore.mutate(v.id, { onSuccess: () => setEdits({}) })} disabled={restore.isPending}>
                    Restore v{v.id}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
