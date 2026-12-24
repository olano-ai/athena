"use client";

import { type ReviewLink, useReviewLinks } from "@athena/api-client";
import { Check, Copy, Link2, ShieldOff } from "lucide-react";
import { useState } from "react";

import { Field, FIELD, Pill, Section } from "@/components/brief-parts";
import { ErrorHelp } from "@/components/error-help";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

const when = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString("en-SG", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "never";

const STATUS: Record<ReviewLink["status"], { label: string; tone: "open" | "suggested" | "answered" | "neutral" }> = {
  active: { label: "Live", tone: "answered" },
  expired: { label: "Expired", tone: "neutral" },
  revoked: { label: "Switched off", tone: "neutral" },
  closed: { label: "Closed: the campaign moved on", tone: "neutral" },
};

const DAYS = [1, 3, 7, 14, 30];

/** The address a person can paste: the API sends a path when the app's public address is not set. */
const absolute = (url: string) => (typeof window === "undefined" ? url : new URL(url, window.location.origin).href);

function LinkRow({ link, onRevoke, busy }: { link: ReviewLink; onRevoke: () => void; busy: boolean }) {
  const [copied, setCopied] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const s = STATUS[link.status];
  return (
    <li className="flex flex-col gap-2 rounded-control border border-line p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <b className="text-fg">{link.label}</b>
        <Pill tone={s.tone}>{s.label}</Pill>
        <span className="text-muted">Gate {link.gate}</span>
      </div>
      <p className="text-muted">
        {link.status === "active" ? `Works until ${when(link.expires_at)}` : `Ended ${when(link.revoked_at ?? link.expires_at)}`} · opened {link.views} {link.views === 1 ? "time" : "times"}
        {link.last_viewed_at ? `, last ${when(link.last_viewed_at)}` : ""}
        {link.status === "active" ? ` · ${link.decided} of ${link.items} ${link.items === 1 ? "post" : "posts"} decided` : ""}
      </p>
      {link.status === "active" ? (
        <div className="flex flex-wrap gap-2">
          {link.url ? (
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                void navigator.clipboard?.writeText(absolute(link.url as string)).then(() => setCopied(true));
              }}
            >
              {copied ? <Check aria-hidden /> : <Copy aria-hidden />} {copied ? "Copied" : "Copy the link"}
            </Button>
          ) : null}
          {confirm ? (
            <>
              <Button size="sm" variant="secondary" disabled={busy} onClick={onRevoke}>
                Switch it off now
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setConfirm(false)}>
                Keep it
              </Button>
            </>
          ) : (
            <Button size="sm" variant="ghost" onClick={() => setConfirm(true)}>
              <ShieldOff aria-hidden /> Switch it off
            </Button>
          )}
        </div>
      ) : null}
      <span role="status" className="sr-only">
        {copied ? `Link for ${link.label} copied` : ""}
      </span>
    </li>
  );
}

/**
 * ADR-0042: the signed link for a client reviewer. Staff make one for the gate the campaign is at,
 * copy it, see who opened it and how much they decided, and switch it off. It is off while the shared
 * staff login is the only login (ADR-0045): then this explains why, in words, instead of a form.
 */
export function ReviewLinksPanel({ campaignId }: { campaignId: string }) {
  const r = useReviewLinks(campaignId);
  const [label, setLabel] = useState("");
  const [email, setEmail] = useState("");
  const [days, setDays] = useState(7);
  const data = r.links.data;
  const links = data?.links ?? [];
  const error = r.create.error ?? r.revoke.error ?? r.links.error;
  return (
    <Section
      id="review-link"
      icon={Link2}
      title="Client review link"
      description="Send a client reviewer a private link to this gate, with no login. They see only the posts your team has approved, and approve or reject each with a comment. A post they reject comes back to you with their comment."
    >
      {data && !data.can_create ? <ErrorHelp tone="warn" title="Links are not available" message={data.note} where="the campaign's client review link" /> : null}
      {data?.can_create ? (
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            r.create.mutate(
              { label: label.trim(), email: email.trim() || null, days },
              {
                onSuccess: () => {
                  setLabel("");
                  setEmail("");
                },
              },
            );
          }}
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <Field id="rl-label" label="Who is it for?" help="Their name, kept with every decision they make.">
              <Input id="rl-label" required maxLength={120} value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Mei Lin, Kampong Crumb" />
            </Field>
            <Field id="rl-email" label="Their email (optional)" help="A note for your records. Athena does not send the link.">
              <Input id="rl-email" type="email" maxLength={200} value={email} onChange={(e) => setEmail(e.target.value)} />
            </Field>
          </div>
          <Field id="rl-days" label="Works for">
            <select id="rl-days" className={`h-10 w-fit rounded-control border px-3 text-sm text-fg ${FIELD}`} value={days} onChange={(e) => setDays(Number(e.target.value))}>
              {DAYS.map((d) => (
                <option key={d} value={d}>
                  {d} {d === 1 ? "day" : "days"}
                </option>
              ))}
            </select>
          </Field>
          <div>
            <Button type="submit" variant="primary" disabled={r.create.isPending || !label.trim()}>
              {r.create.isPending ? "Making the link…" : "Make a link"}
            </Button>
          </div>
        </form>
      ) : null}
      {error ? <ErrorHelp message={error.message} title="Could not do that" where="the campaign's client review link" /> : null}
      {links.length ? (
        <ul className="flex flex-col gap-2" aria-label="Review links">
          {links.map((l) => (
            <LinkRow key={l.id} link={l} busy={r.revoke.isPending} onRevoke={() => r.revoke.mutate(l.id)} />
          ))}
        </ul>
      ) : data?.can_create ? (
        <p className="text-sm text-muted">No link has been made for this gate yet.</p>
      ) : null}
    </Section>
  );
}
