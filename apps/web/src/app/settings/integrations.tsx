"use client";

import {
  type ApiKey,
  type ApiKeyCreated,
  type IntegrationsStatus,
  type WebhookDelivery,
  type WebhookEndpoint,
  type WebhookEndpointCreated,
  useApiKeys,
  useClients,
  useIntegrations,
  useWebhooks,
} from "@athena/api-client";
import { useState } from "react";

import { ErrorHelp } from "@/components/error-help";
import { ListLoading } from "@/components/loading";
import { ResultBox } from "@/components/result-box";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const when = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString("en-SG", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "never";

const VERIFY = `# Verify a request (Python). The secret is the whsec_ value shown when the endpoint was made.
import hashlib, hmac, time

def verify(secret: str, header: str, body: bytes, tolerance: int = 300) -> bool:
    parts = dict(p.split("=", 1) for p in header.split(","))
    t, v1 = parts["t"], parts["v1"]
    if abs(time.time() - int(t)) > tolerance:
        return False
    expected = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, v1)

# Header:  Athena-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">
# Answer 200 within 10 seconds. Payloads hold ids and state only: fetch details from the API.`;

/** Shown once: a new secret or key, with a copy button. Athena keeps only a sealed secret or a hash. */
function ShownOnce({ label, value, onDone }: { label: string; value: string; onDone: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <div role="status" className="flex flex-col gap-2 rounded-control border border-ok/40 bg-ok/10 p-3 text-sm">
      <p>
        <span className="font-semibold">{label}.</span> Copy it now: it is shown only this once.
      </p>
      <code className="break-all rounded-control bg-sunken px-2 py-1 text-xs">{value}</code>
      <div className="flex gap-2">
        <Button
          size="sm"
          variant="secondary"
          onClick={() => {
            void navigator.clipboard?.writeText(value).then(() => setCopied(true));
          }}
        >
          {copied ? "Copied" : "Copy"}
        </Button>
        <Button size="sm" variant="ghost" onClick={onDone}>
          I have saved it
        </Button>
      </div>
    </div>
  );
}

function Switches({ s }: { s: IntegrationsStatus }) {
  const { setSwitch } = useIntegrations();
  const rows = [
    { key: "webhooks_enabled" as const, on: s.webhooks_enabled, name: "Webhooks", text: "Athena posts events to the endpoints below." },
    { key: "public_api_enabled" as const, on: s.public_api_enabled, name: "Read-only API", text: "API keys can read runs and artifacts at /api/v1." },
  ];
  return (
    <Card className="flex flex-col gap-3">
      <p className="text-sm text-muted">
        Both are off until you decide: while Athena is an internal tool nothing is sent out and no key works. Switching one on affects every client.
      </p>
      <ul className="flex flex-col gap-2">
        {rows.map((r) => (
          <li key={r.key} className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line p-3">
            <div>
              <p className="font-medium">
                {r.name}: <span className={r.on ? "text-ok" : "text-muted"}>{r.on ? "on" : "off"}</span>
              </p>
              <p className="text-sm text-muted">{r.text}</p>
            </div>
            <Button size="sm" variant={r.on ? "secondary" : "primary"} disabled={setSwitch.isPending} onClick={() => setSwitch.mutate({ [r.key]: !r.on })}>
              {r.on ? "Switch off" : "Switch on"}
            </Button>
          </li>
        ))}
      </ul>
      {setSwitch.error ? <ErrorHelp message={setSwitch.error.message} title="Could not change it" where="Settings, Webhooks and API" /> : null}
    </Card>
  );
}

function DeliveryRow({ d, onReplay, busy }: { d: WebhookDelivery; onReplay: () => void; busy: boolean }) {
  const tone = d.status === "succeeded" ? "text-ok" : d.status === "failed" ? "text-bad" : "text-warn";
  return (
    <li className="flex flex-col gap-1 rounded-control border border-line p-2 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span>
          <b>{d.event}</b> <span className={tone}>{d.status}</span>
          <span className="text-muted">
            {" "}
            · {d.attempts} {d.attempts === 1 ? "attempt" : "attempts"}
            {d.last_status ? ` · answered ${d.last_status}` : ""} · {when(d.created_at)}
            {d.replay_of ? " · a replay" : ""}
          </span>
        </span>
        <Button size="sm" variant="ghost" disabled={busy} onClick={onReplay}>
          Replay
        </Button>
      </div>
      {d.status === "pending" && d.next_attempt_at ? <p className="text-xs text-muted">Next attempt {when(d.next_attempt_at)}.</p> : null}
      {d.last_error && d.status !== "succeeded" ? <p className="text-xs text-bad">{d.last_error}</p> : null}
      <details className="text-xs text-muted">
        <summary className="cursor-pointer">Payload and attempts</summary>
        <pre className="mt-1 overflow-x-auto rounded-control bg-sunken p-2">{JSON.stringify(d.payload, null, 2)}</pre>
        <ul className="mt-1">
          {d.attempt_log.map((a) => (
            <li key={a.at}>
              {when(a.at)}: {a.status ?? "no answer"} {a.error ? `(${a.error})` : ""} · {a.ms} ms
            </li>
          ))}
        </ul>
      </details>
    </li>
  );
}

function EndpointCard({ ep, status }: { ep: WebhookEndpoint; status: IntegrationsStatus }) {
  const [log, setLog] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [secret, setSecret] = useState<WebhookEndpointCreated | null>(null);
  const h = useWebhooks(log ? ep.id : null);
  const last = h.test.data;
  const error = h.update.error ?? h.remove.error ?? h.rotate.error ?? h.test.error ?? h.replay.error;
  return (
    <li className="flex flex-col gap-2 rounded-control border border-line p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="font-medium">
          {ep.label} <span className="text-sm text-muted">for {ep.workspace_name}</span>
        </span>
        <span className={`text-sm ${ep.active ? "text-ok" : "text-muted"}`}>{ep.active ? "on" : "off"}</span>
      </div>
      <p className="break-all text-sm text-muted">{ep.url}</p>
      <p className="text-xs text-muted">
        {ep.events.length ? ep.events.join(", ") : "every event"} · secret ••••{ep.secret_suffix}
        {ep.last_delivery_status ? ` · last delivery ${ep.last_delivery_status} (${when(ep.last_delivery_at)})` : ""}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="secondary" disabled={h.test.isPending} onClick={() => h.test.mutate(ep.id)}>
          {h.test.isPending ? "Sending…" : "Send a test"}
        </Button>
        <Button size="sm" variant="secondary" disabled={h.update.isPending} onClick={() => h.update.mutate({ id: ep.id, body: { active: !ep.active } })}>
          {ep.active ? "Switch off" : "Switch on"}
        </Button>
        <Button size="sm" variant="secondary" disabled={h.rotate.isPending} onClick={() => h.rotate.mutate(ep.id, { onSuccess: setSecret })}>
          New secret
        </Button>
        <Button size="sm" variant="ghost" aria-expanded={log} onClick={() => setLog(!log)}>
          {log ? "Hide the log" : "Delivery log"}
        </Button>
        {confirm ? (
          <>
            <Button size="sm" variant="secondary" disabled={h.remove.isPending} onClick={() => h.remove.mutate(ep.id)}>
              Delete for good
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setConfirm(false)}>
              Keep it
            </Button>
          </>
        ) : (
          <Button size="sm" variant="ghost" onClick={() => setConfirm(true)}>
            Delete
          </Button>
        )}
      </div>
      {!status.webhooks_enabled && ep.active ? <p className="text-xs text-warn">Webhooks are switched off, so nothing is sent automatically. A test still goes out.</p> : null}
      {last ? (
        <ResultBox
          ok={last.status === "succeeded"}
          title={last.status === "succeeded" ? "Test delivered" : "Test not delivered"}
          note={last.status === "succeeded" ? `The endpoint answered ${last.last_status}.` : (last.last_error ?? "The endpoint did not accept it.")}
        />
      ) : null}
      {secret ? <ShownOnce label="New signing secret" value={secret.secret} onDone={() => setSecret(null)} /> : null}
      {error ? <ErrorHelp message={error.message} title="Could not do that" where="Settings, Webhooks" /> : null}
      {log ? (
        h.deliveries.isLoading ? (
          <ListLoading label="Loading the log" />
        ) : (h.deliveries.data ?? []).length === 0 ? (
          <p className="text-sm text-muted">Nothing has been sent to this endpoint yet.</p>
        ) : (
          <ul className="flex flex-col gap-1" aria-label="Delivery log">
            {(h.deliveries.data ?? []).map((d) => (
              <DeliveryRow key={d.id} d={d} busy={h.replay.isPending} onReplay={() => h.replay.mutate(d.id)} />
            ))}
          </ul>
        )
      ) : null}
    </li>
  );
}

function NewEndpoint({ status }: { status: IntegrationsStatus }) {
  const clients = useClients();
  const h = useWebhooks(null);
  const [workspace, setWorkspace] = useState("");
  const [url, setUrl] = useState("");
  const [label, setLabel] = useState("");
  const [events, setEvents] = useState<string[]>([]);
  const [made, setMade] = useState<WebhookEndpointCreated | null>(null);
  return (
    <Card className="flex flex-col gap-3">
      <h3 className="font-medium">Add an endpoint</h3>
      {!status.can_store_secrets ? (
        <ErrorHelp tone="warn" title="Not ready" message="Athena cannot keep a signing secret yet: the server's encryption key (ATHENA_SECRETS_KEY) is not set." where="Settings, Webhooks" />
      ) : null}
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1">
          <Label htmlFor="hook-client">Client</Label>
          <select id="hook-client" className="h-11 rounded-control border border-line-strong bg-sunken px-3 text-base" value={workspace} onChange={(e) => setWorkspace(e.target.value)}>
            <option value="">Choose a client</option>
            {(clients.data ?? []).map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <Label htmlFor="hook-label">Name (optional)</Label>
          <Input id="hook-label" value={label} placeholder="Their CRM" onChange={(e) => setLabel(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1 sm:col-span-2">
          <Label htmlFor="hook-url">Address that receives the events</Label>
          <Input id="hook-url" type="url" inputMode="url" value={url} placeholder="https://example.com/hooks/athena" onChange={(e) => setUrl(e.target.value)} />
        </div>
      </div>
      <fieldset className="flex flex-col gap-1">
        <legend className="text-sm">Events (none ticked means every event)</legend>
        <div className="flex flex-col gap-1">
          {status.events.map((e) => (
            <label key={e.name} className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-1 accent-[var(--athena-accent)]"
                checked={events.includes(e.name)}
                onChange={(ev) => setEvents(ev.target.checked ? [...events, e.name] : events.filter((x) => x !== e.name))}
              />
              <span>
                <b>{e.name}</b> <span className="text-muted">{e.help}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      <div>
        <Button
          variant="primary"
          disabled={!workspace || !url.trim() || h.create.isPending || !status.can_store_secrets}
          onClick={() =>
            h.create.mutate(
              { workspace_id: workspace, url: url.trim(), label: label.trim(), events },
              {
                onSuccess: (c) => {
                  setMade(c);
                  setUrl("");
                  setLabel("");
                  setEvents([]);
                },
              },
            )
          }
        >
          {h.create.isPending ? "Adding…" : "Add the endpoint"}
        </Button>
      </div>
      {made ? <ShownOnce label="Signing secret" value={made.secret} onDone={() => setMade(null)} /> : null}
      {h.create.error ? <ErrorHelp message={h.create.error.message} title="Could not add it" where="Settings, Webhooks" /> : null}
    </Card>
  );
}

export function Webhooks() {
  const { status } = useIntegrations();
  const { endpoints } = useWebhooks(null);
  if (status.error) return <p className="text-sm text-muted">Only admins can manage webhooks.</p>;
  if (!status.data) return <ListLoading label="Loading webhooks" />;
  return (
    <div className="flex flex-col gap-3">
      <Switches s={status.data} />
      <Card className="flex flex-col gap-3">
        <p className="max-w-2xl text-sm text-muted">
          Each client can have endpoints that receive events as they happen: a run changes state, something waits for a decision, a picture is ready or needs attention, an export is ready, a budget runs low. Payloads hold ids and state only; every request is signed, and a failed one is tried again for 24 hours.
        </p>
        {endpoints.isLoading ? (
          <ListLoading label="Loading endpoints" />
        ) : (endpoints.data ?? []).length === 0 ? (
          <p className="text-sm text-muted">No endpoints yet.</p>
        ) : (
          <ul className="flex flex-col gap-2" aria-label="Webhook endpoints">
            {(endpoints.data ?? []).map((ep) => (
              <EndpointCard key={ep.id} ep={ep} status={status.data} />
            ))}
          </ul>
        )}
        <details className="text-sm">
          <summary className="cursor-pointer text-muted">How a receiver checks the signature</summary>
          <pre className="mt-2 overflow-x-auto rounded-control bg-sunken p-3 text-xs">{VERIFY}</pre>
        </details>
      </Card>
      <NewEndpoint status={status.data} />
    </div>
  );
}

function KeyRow({ k }: { k: ApiKey }) {
  const { rotate, revoke } = useApiKeys();
  const [shown, setShown] = useState<ApiKeyCreated | null>(null);
  const error = rotate.error ?? revoke.error;
  return (
    <li className="flex flex-col gap-2 rounded-control border border-line p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="font-medium">
          {k.name} <span className="text-sm text-muted">{k.prefix}…</span>
        </span>
        <span className={`text-sm ${k.revoked_at ? "text-bad" : "text-ok"}`}>{k.revoked_at ? "revoked" : "active"}</span>
      </div>
      <p className="text-xs text-muted">
        {k.workspace_name ?? "Every client"} · {k.scopes.join(", ")} · {k.rate_limit_per_min} a minute · last used {when(k.last_used_at)}
      </p>
      {k.revoked_at ? null : (
        <div className="flex gap-2">
          <Button size="sm" variant="secondary" disabled={rotate.isPending} onClick={() => rotate.mutate(k.id, { onSuccess: setShown })}>
            New secret
          </Button>
          <Button size="sm" variant="ghost" disabled={revoke.isPending} onClick={() => revoke.mutate(k.id)}>
            Revoke
          </Button>
        </div>
      )}
      {shown ? <ShownOnce label="New API key (the old one has stopped working)" value={shown.key} onDone={() => setShown(null)} /> : null}
      {error ? <ErrorHelp message={error.message} title="Could not do that" where="Settings, API keys" /> : null}
    </li>
  );
}

export function ApiKeys() {
  const { status } = useIntegrations();
  const { keys, create } = useApiKeys();
  const clients = useClients();
  const [name, setName] = useState("");
  const [workspace, setWorkspace] = useState("");
  const [scopes, setScopes] = useState<string[]>([]);
  const [made, setMade] = useState<ApiKeyCreated | null>(null);
  if (status.error) return <p className="text-sm text-muted">Only admins can manage API keys.</p>;
  if (!status.data) return <ListLoading label="Loading API keys" />;
  return (
    <Card className="flex flex-col gap-3">
      <p className="max-w-2xl text-sm text-muted">
        A key lets another system read runs and artifacts, and nothing else: there is no way to create, approve or spend through it. Send it as <code>Authorization: Bearer …</code> to <code>/api/v1/runs</code> and <code>/api/v1/artifacts</code>. Athena keeps only a hash, so a key is shown once.
      </p>
      {keys.isLoading ? (
        <ListLoading label="Loading keys" />
      ) : (keys.data ?? []).length === 0 ? (
        <p className="text-sm text-muted">No keys yet.</p>
      ) : (
        <ul className="flex flex-col gap-2" aria-label="API keys">
          {(keys.data ?? []).map((k) => (
            <KeyRow key={k.id} k={k} />
          ))}
        </ul>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1">
          <Label htmlFor="key-name">Name</Label>
          <Input id="key-name" value={name} placeholder="Reporting dashboard" onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1">
          <Label htmlFor="key-client">Reads</Label>
          <select id="key-client" className="h-11 rounded-control border border-line-strong bg-sunken px-3 text-base" value={workspace} onChange={(e) => setWorkspace(e.target.value)}>
            <option value="">Every client</option>
            {(clients.data ?? []).map((c) => (
              <option key={c.id} value={c.id}>
                Only {c.name}
              </option>
            ))}
          </select>
        </div>
      </div>
      <fieldset className="flex flex-col gap-1">
        <legend className="text-sm">What it may read</legend>
        {status.data.scopes.map((s) => (
          <label key={s.name} className="flex items-start gap-2 text-sm">
            <input
              type="checkbox"
              className="mt-1 accent-[var(--athena-accent)]"
              checked={scopes.includes(s.name)}
              onChange={(e) => setScopes(e.target.checked ? [...scopes, s.name] : scopes.filter((x) => x !== s.name))}
            />
            <span>
              <b>{s.name}</b> <span className="text-muted">{s.help}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <div>
        <Button
          variant="primary"
          disabled={!name.trim() || scopes.length === 0 || create.isPending}
          onClick={() =>
            create.mutate(
              { name: name.trim(), workspace_id: workspace || null, scopes, rate_limit_per_min: 60 },
              {
                onSuccess: (c) => {
                  setMade(c);
                  setName("");
                  setScopes([]);
                },
              },
            )
          }
        >
          {create.isPending ? "Making the key…" : "Make a key"}
        </Button>
      </div>
      {made ? <ShownOnce label="API key" value={made.key} onDone={() => setMade(null)} /> : null}
      {create.error ? <ErrorHelp message={create.error.message} title="Could not make the key" where="Settings, API keys" /> : null}
    </Card>
  );
}
