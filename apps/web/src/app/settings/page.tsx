"use client";

import { Activity, Cpu, Eye, FlaskConical, Globe, KeyRound, Plug, Sparkles, Users } from "lucide-react";
import {
  type DeviceLogin,
  type ProviderStatus,
  useApi,
  useProviders,
  useRemoveProviderKey,
  useSetProviderKey,
  useChooseKey,
  useTestProvider,
  useMe,
  useSetWebSearchOrder,
  useWebSearchSettings,
} from "@athena/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { Suspense, useEffect, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ListLoading, Loading } from "@/components/loading";
import { ResultBox } from "@/components/result-box";
import { writeViewMode } from "@/components/view-mode";

import { DeviceLoginPanel } from "./device-login";
import { HiggsfieldAccount } from "./higgsfield";
import { ClientLinks } from "./client-links";
import { ApiKeys, Webhooks } from "./integrations";
import { SystemHealth } from "./health";
import { RunInspector } from "./run-inspector";
import { Models } from "./models";
import { SampleClients } from "./samples";
import { Team } from "./team";
import { SectionTitle } from "@/components/section-title";

const when = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleDateString("en-SG", { day: "numeric", month: "short", year: "numeric" }) : "";

function Dot({ tone }: { tone: "ok" | "bad" | "off" }) {
  const c = tone === "ok" ? "bg-ok" : tone === "bad" ? "bg-bad" : "bg-faint";
  return <span aria-hidden className={`mt-1.5 size-2 shrink-0 rounded-full ${c}`} />;
}

function ProviderCard({ p }: { p: ProviderStatus }) {
  const [value, setValue] = useState("");
  const [confirmForget, setConfirmForget] = useState(false);
  const save = useSetProviderKey();
  const forget = useRemoveProviderKey();
  const test = useTestProvider();
  const choose = useChooseKey();
  const [last, setLast] = useState<"save" | "test" | null>(null);
  const [choosing, setChoosing] = useState<"env" | "console" | null>(null); // shown at once, confirmed by the server
  const both = p.env_set && p.stored && p.stored_readable;
  const error = save.error?.message ?? forget.error?.message ?? test.error?.message ?? choose.error?.message;
  const result =
    last === "test" && test.data
      ? { ok: test.data.ok, note: test.data.note }
      : last === "save" && save.data
        ? { ok: save.data.checked ?? null, note: save.data.check_note ?? "Saved." }
        : null;

  return (
    <Card className="flex flex-col gap-4">
      <div>
        <h3 className="font-medium text-fg">{p.label}</h3>
        <p className="text-sm text-muted">{p.used_for}</p>
      </div>

      <ul className="flex flex-col gap-2 text-sm">
        <li className="flex items-start gap-2">
          <Dot tone={p.env_set ? "ok" : "off"} />
          <div>
            <span className="text-muted">DigitalOcean: </span>
            <span>{p.env_set ? `key set ••••${p.env_suffix ?? ""}` : "no key"}</span>
            {p.source === "env" ? <span className="ml-2 text-accent">in use</span> : null}
          </div>
        </li>
        <li className="flex items-start gap-2">
          <Dot tone={p.stored ? (p.stored_readable && p.checked !== false ? "ok" : "bad") : "off"} />
          <div>
            <span className="text-muted">Athena: </span>
            <span>
              {p.stored ? `key set ••••${p.suffix ?? ""}, by ${p.set_by} on ${when(p.set_at)}` : "no key"}
            </span>
            {p.source === "console" ? <span className="ml-2 text-accent">in use</span> : null}
          </div>
        </li>
      </ul>

      {p.source === "missing" && p.keyless ? (
        <ResultBox
          info="Works without a key"
          note="Athena uses Parallel's free server, with lower rate limits. Add a key for higher limits."
        />
      ) : null}
      {p.stored && !p.stored_readable && p.check_note ? <ResultBox ok={false} note={p.check_note} /> : null}

      {both ? (
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-sm text-muted">Which key Athena uses</legend>
          {(["env", "console"] as const).map((src) => (
            <label key={src} className="flex items-center gap-2 text-sm max-sm:min-h-11">
              <input
                type="radio"
                name={`${p.provider}-use`}
                className="size-4 accent-[var(--athena-accent)]"
                checked={(choosing ?? p.source) === src}
                onChange={() => {
                  setChoosing(src);
                  choose.mutate({ provider: p.provider, use: src }, { onSettled: () => setChoosing(null) });
                }}
              />
              {src === "env" ? "The DigitalOcean key" : "The key set here in Athena"}
            </label>
          ))}
        </fieldset>
      ) : null}

      {p.can_store ? (
        <form
          className="flex flex-col gap-2 sm:flex-row sm:items-end"
          onSubmit={(e) => {
            e.preventDefault();
            setLast("save");
            save.mutate({ provider: p.provider, value }, { onSuccess: () => setValue("") });
          }}
        >
          <div className="flex flex-1 flex-col gap-2">
            <Label htmlFor={`${p.provider}-key`}>{p.stored ? "Replace the key in Athena" : "Add a key in Athena"}</Label>
            <Input
              id={`${p.provider}-key`}
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={value}
              onChange={(e) => setValue(e.target.value)}
              aria-invalid={Boolean(save.error)}
            />
          </div>
          <Button type="submit" variant="primary" disabled={value.trim().length < 8 || save.isPending}>
            {save.isPending ? "Checking…" : "Save key"}
          </Button>
        </form>
      ) : null}

      <div className="flex flex-wrap gap-2">
        {p.source !== "missing" || p.keyless ? (
          <Button
            size="sm"
            onClick={() => {
              setLast("test");
              test.mutate({ provider: p.provider });
            }}
            disabled={test.isPending}
          >
            {test.isPending ? "Testing…" : p.source === "missing" ? "Test the free server" : "Test connection"}
          </Button>
        ) : null}
        {p.stored && !confirmForget ? (
          <Button size="sm" variant="ghost" onClick={() => setConfirmForget(true)}>
            Forget the Athena key
          </Button>
        ) : null}
        {confirmForget ? (
          <>
            <Button
              size="sm"
              onClick={() => forget.mutate(p.provider, { onSettled: () => setConfirmForget(false) })}
              disabled={forget.isPending}
            >
              Yes, forget it
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setConfirmForget(false)}>
              Cancel
            </Button>
          </>
        ) : null}
      </div>

      {result ? <ResultBox id={`${p.provider}-result`} ok={result.ok} note={result.note} /> : null}
      {error ? <ResultBox id={`${p.provider}-error`} ok={false} note={error} /> : null}
    </Card>
  );
}

function ChatGptCard({ p }: { p: ProviderStatus }) {
  const api = useApi();
  const qc = useQueryClient();
  const test = useTestProvider();
  const disconnect = useRemoveProviderKey();
  const [login, setLogin] = useState<DeviceLogin | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const connected = p.stored && p.stored_readable;
  const broken = connected && p.checked === false;

  useEffect(() => {
    if (!login) return;
    let stopped = false;
    const deadline = Date.now() + 15 * 60 * 1000;
    const tick = async () => {
      if (stopped) return;
      if (Date.now() > deadline) {
        setLogin(null);
        setError("The code expired. Start again.");
        return;
      }
      try {
        const r = await api.pollCodexLogin(login.device_auth_id, login.user_code);
        if (r.status === "connected") {
          setLogin(null);
          await qc.invalidateQueries({ queryKey: ["settings"] });
          return;
        }
      } catch (e) {
        setLogin(null);
        setError(e instanceof Error ? e.message : "Sign-in failed. Start again.");
        return;
      }
      timer = window.setTimeout(tick, Math.max(login.interval, 3) * 1000);
    };
    let timer = window.setTimeout(tick, Math.max(login.interval, 3) * 1000);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [login, api, qc]);

  const start = async () => {
    setError(null);
    setStarting(true);
    try {
      setLogin(await api.startCodexLogin());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start the sign-in.");
    } finally {
      setStarting(false);
    }
  };

  const shownError = error ?? disconnect.error?.message ?? test.error?.message;
  return (
    <Card className="flex flex-col gap-4 md:col-span-2">
      <div>
        <h3 className="font-medium text-fg">{p.label}</h3>
        <p className="text-sm text-muted">{p.used_for}</p>
      </div>
      <p className="flex items-start gap-2 text-sm">
        <Dot tone={connected ? (broken ? "bad" : "ok") : "off"} />
        <span>
          {connected ? `Connected as ${p.account_label}, by ${p.set_by} on ${when(p.set_at)}` : "Not connected"}
        </span>
      </p>
      <p className="text-sm text-muted">
        Work anyone does in Athena on this route counts against this ChatGPT plan. Text and image checking only.
      </p>
      {!p.can_store ? (
        <ResultBox
          ok={null}
          note="Athena can't store logins right now because the server's encryption key is missing. Ask Claude to restore ATHENA_SECRETS_KEY."
        />
      ) : null}
      {broken && p.check_note ? <ResultBox ok={false} note={p.check_note} /> : null}

      {login ? (
        <DeviceLoginPanel login={login} onCancel={() => setLogin(null)} />
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button variant={connected && !broken ? "secondary" : "primary"} onClick={start} disabled={starting || !p.can_store}>
            {starting ? "Starting…" : connected ? "Sign in again" : "Connect your ChatGPT plan"}
          </Button>
          {connected ? (
            <>
              <Button size="sm" onClick={() => test.mutate({ provider: p.provider })} disabled={test.isPending}>
                {test.isPending ? "Testing…" : "Test connection"}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => disconnect.mutate(p.provider)} disabled={disconnect.isPending}>
                Disconnect
              </Button>
            </>
          ) : null}
        </div>
      )}
      {test.data ? <ResultBox id={`${p.provider}-result`} ok={test.data.ok} note={test.data.note} /> : null}
      {shownError ? <ResultBox id={`${p.provider}-error`} ok={false} note={shownError} /> : null}
    </Card>
  );
}

function Providers() {
  const providers = useProviders();
  if (providers.isError) {
    return (
      <p role="alert" className="text-bad">
        {providers.error.message}
      </p>
    );
  }
  if (!providers.data) return <ListLoading label="Loading providers and keys" />;
  const cannotStore = providers.data.some((p) => !p.can_store);
  return (
    <div className="grid gap-4 md:grid-cols-2">
      {cannotStore ? (
        <div className="md:col-span-2">
          <ResultBox
            ok={null}
            note="This server's encryption key (ATHENA_SECRETS_KEY) is missing, so keys and the ChatGPT login can't be stored in Athena. Keys set in DigitalOcean still work."
          />
        </div>
      ) : null}
      {providers.data.map((p) =>
        p.kind === "oauth" ? <ChatGptCard key={p.provider} p={p} /> : <ProviderCard key={p.provider} p={p} />,
      )}
    </div>
  );
}

/** The Advanced view (ADR-0033): models, renderers and raw prompts on each picture. Per browser. */
function ViewSetting() {
  const me = useMe();
  const qc = useQueryClient();
  const current = me.data?.view ?? "staff";
  const pick = (v: "staff" | "advanced") => {
    writeViewMode(v);
    void qc.invalidateQueries();
  };
  return (
    <Card className="flex flex-col gap-3">
      <p className="text-sm text-muted">
        Everyone sees costs and plain-language checks. The Advanced view also shows which model made each picture, its renderer and the exact prompt, for working out why a picture
        came out as it did. This is saved in this browser only.
      </p>
      <fieldset className="flex flex-wrap gap-4">
        <legend className="sr-only">View</legend>
        {(["staff", "advanced"] as const).map((v) => (
          <label key={v} className="flex items-center gap-2 text-sm">
            <input type="radio" name="view" className="accent-[var(--athena-accent)]" checked={current === v} onChange={() => pick(v)} />
            {v === "staff" ? "Standard" : "Advanced: models and prompts"}
          </label>
        ))}
      </fieldset>
    </Card>
  );
}

const WEB_ORDER = [
  { value: "free_first", label: "Free server first (default)", hint: "Parallel's free server answers at no cost; the paid key is used only when it fails or is rate-limited." },
  { value: "paid_first", label: "Paid key first", hint: "The paid API answers (about US$0.001 a search or page; Parallel includes US$5 a month free); the free server is the fallback." },
  { value: "paid_only", label: "Paid key only", hint: "The free server is never used; every search and page goes to the paid API with the key." },
] as const;

/** Which Parallel route the assistant and research use first (ADR-0057). */
function WebSearchOrder() {
  const settings = useWebSearchSettings();
  const save = useSetWebSearchOrder();
  const data = settings.data;
  if (settings.isError) {
    return (
      <p role="alert" className="text-sm text-bad">
        {settings.error.message}
      </p>
    );
  }
  if (!data) return <Loading label="Loading the web search setting" />;
  return (
    <Card className="flex flex-col gap-3">
      <fieldset className="flex flex-col gap-2" disabled={save.isPending}>
        <legend className="mb-1 font-medium text-fg">Web search and page reading</legend>
        {WEB_ORDER.map((o) => (
          <label key={o.value} className="flex items-start gap-2.5 text-sm">
            <input
              type="radio"
              name="web-order"
              className="mt-1 accent-[var(--athena-accent)]"
              checked={data.order === o.value}
              disabled={o.value === "paid_only" && !data.has_key && data.order !== "paid_only"}
              onChange={() => save.mutate(o.value)}
            />
            <span>
              <span className="font-medium text-fg">{o.label}</span>
              <span className="block text-muted">{o.hint}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <p className="text-sm text-muted">
        {data.source === "saved"
          ? `Chosen here by ${data.updated_by ?? "staff"}. `
          : "Using App Platform's default (ATHENA_PARALLEL_FREE_FIRST). "}
        {data.has_key
          ? "A Parallel key is set."
          : data.order === "paid_only"
            ? "No Parallel key is set, so web search will fail until one is added under Providers and keys or another choice is made."
            : "No Parallel key is set, so only the free server is available."}
        {data.source === "saved" ? (
          <>
            {" "}
            <button type="button" className="font-medium text-accent underline underline-offset-2" onClick={() => save.mutate(null)}>
              Use the default
            </button>
          </>
        ) : null}
      </p>
      <p role="alert" className="text-sm text-bad empty:hidden">
        {save.error?.message ?? ""}
      </p>
    </Card>
  );
}

export default function SettingsPage() {
  return (
    <AppShell>
      {() => (
        <>
          <h1 className="display text-4xl sm:text-5xl">Settings</h1>
          <section aria-labelledby="providers-heading" className="flex flex-col gap-3">
            <SectionTitle icon={KeyRound} id="providers-heading">Providers and keys</SectionTitle>
            <p className="max-w-2xl text-sm text-muted">
              Each provider can have a key in DigitalOcean, a key set here in Athena, or both; when both exist, choose which one Athena uses. Keys set here are checked with the provider, stored encrypted, and never shown again, only their last four characters.
            </p>
            <Providers />
          </section>
          <section id="higgsfield" aria-labelledby="higgsfield-heading" className="flex scroll-mt-20 flex-col gap-3">
            <SectionTitle icon={Sparkles} id="higgsfield-heading">Your Higgsfield account</SectionTitle>
            <Suspense fallback={null}>
              <HiggsfieldAccount />
            </Suspense>
          </section>
          <section aria-labelledby="web-heading" className="flex flex-col gap-3">
            <SectionTitle icon={Globe} id="web-heading">Web search</SectionTitle>
            <WebSearchOrder />
          </section>
          <section aria-labelledby="models-heading" className="flex flex-col gap-3">
            <SectionTitle icon={Cpu} id="models-heading">Models</SectionTitle>
            <Models />
          </section>
          <section aria-labelledby="team-heading" className="flex flex-col gap-3">
            <SectionTitle icon={Users} id="team-heading">Team</SectionTitle>
            <Team />
          </section>
          <section aria-labelledby="integrations-heading" className="flex scroll-mt-20 flex-col gap-3">
            <SectionTitle icon={Plug} id="integrations-heading">Webhooks, API keys and client links</SectionTitle>
            <Webhooks />
            <ApiKeys />
            <ClientLinks />
          </section>
          <section aria-labelledby="health-heading" className="flex flex-col gap-3">
            <SectionTitle icon={Activity} id="health-heading">System health</SectionTitle>
            <SystemHealth />
            <RunInspector />
          </section>
          <section aria-labelledby="view-heading" className="flex flex-col gap-3">
            <SectionTitle icon={Eye} id="view-heading">What you see</SectionTitle>
            <ViewSetting />
          </section>
          <section aria-labelledby="samples-heading" className="flex flex-col gap-3">
            <SectionTitle icon={FlaskConical} id="samples-heading">Sample clients</SectionTitle>
            <SampleClients />
          </section>
        </>
      )}
    </AppShell>
  );
}
