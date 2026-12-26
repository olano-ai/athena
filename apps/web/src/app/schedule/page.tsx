"use client";

import { type ScheduledPostView, usePublishNow, useSchedule, useScheduleOnMeta, useSetPostState } from "@athena/api-client";
import { AlarmClock, CalendarDays, Send } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { AppShell } from "@/components/app-shell";
import { ResultBox } from "@/components/result-box";
import { SectionTitle } from "@/components/section-title";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { UrlInput } from "@/components/url-input";
import { Label } from "@/components/ui/label";

type Post = ScheduledPostView;
type Next = "scheduled" | "published" | "failed" | "cancelled" | "ready";

const SG = "Asia/Singapore";
const day = (iso: string) => new Date(iso).toLocaleDateString("en-SG", { timeZone: SG, weekday: "short", day: "numeric", month: "short" });
const clock = (iso: string) => new Date(iso).toLocaleTimeString("en-SG", { timeZone: SG, hour: "2-digit", minute: "2-digit" });
const dayKey = (iso: string) => new Date(iso).toLocaleDateString("en-CA", { timeZone: SG });

const STATE: Record<Post["state"], { label: string; tone: string }> = {
  ready: { label: "Ready to schedule", tone: "text-accent" },
  scheduled: { label: "Scheduled elsewhere", tone: "text-info" },
  published: { label: "Published", tone: "text-ok" },
  failed: { label: "Failed", tone: "text-bad" },
  cancelled: { label: "Cancelled", tone: "text-muted" },
  needs_republish: { label: "Changed after scheduling", tone: "text-warn" },
};

// What a person may do next, as on the server (athena/scheduling.py MOVES).
const MOVES: Record<Post["state"], { to: Next; label: string }[]> = {
  ready: [
    { to: "scheduled", label: "Scheduled elsewhere" },
    { to: "published", label: "Published" },
    { to: "cancelled", label: "Cancel" },
  ],
  scheduled: [
    { to: "published", label: "Published" },
    { to: "failed", label: "Failed" },
    { to: "ready", label: "Back to ready" },
    { to: "cancelled", label: "Cancel" },
  ],
  needs_republish: [
    { to: "scheduled", label: "Rescheduled" },
    { to: "published", label: "Published" },
    { to: "cancelled", label: "Cancel" },
  ],
  failed: [
    { to: "scheduled", label: "Scheduled again" },
    { to: "published", label: "Published" },
    { to: "cancelled", label: "Cancel" },
  ],
  cancelled: [{ to: "ready", label: "Back to ready" }],
  published: [],
};

const NETWORK: Record<string, string> = { instagram: "Instagram", facebook: "Facebook" };

/** Scheduled through Athena: it goes out by itself at its time (ADR-0043). */
const onAthena = (p: Post) => p.state === "scheduled" && p.publisher === "meta_graph";

/** ADR-0043: publish or schedule through the client's connected Page and account, after an explicit confirmation. */
function PublishNow({ p }: { p: Post }) {
  const publish = usePublishNow();
  const schedule = useScheduleOnMeta();
  const [asking, setAsking] = useState<"now" | "later" | null>(null);
  const network = NETWORK[p.placement.split("_")[0] ?? ""];
  if (!network || !["ready", "failed", "needs_republish", "scheduled"].includes(p.state)) return null;
  const future = !p.overdue; // the server says whether its time has passed
  const when = `${day(p.scheduled_at)}, ${clock(p.scheduled_at)}`;
  if (!asking)
    return (
      <>
        <Button variant="secondary" size="sm" onClick={() => setAsking("now")}>
          <Send className="size-4" aria-hidden /> Publish now on {network}
        </Button>
        {future && !onAthena(p) ? (
          <Button variant="secondary" size="sm" onClick={() => setAsking("later")}>
            <AlarmClock className="size-4" aria-hidden /> Schedule on {network}
          </Button>
        ) : null}
      </>
    );
  const now = asking === "now";
  const m = now ? publish : schedule;
  return (
    <div className="flex w-full flex-col gap-2 rounded-control border border-accent-line p-2" role="group" aria-label={now ? "Publish now" : "Schedule"}>
      <p className="text-sm">
        {now
          ? `Publish this post to ${p.client_name}'s ${network} now? It goes live straight away.`
          : `Schedule this post on ${p.client_name}'s ${network} for ${when}? Athena publishes it then, in your name; change the post and it waits for you again.`}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" size="sm" disabled={m.isPending} onClick={() => m.mutate(p.id, { onSuccess: () => setAsking(null) })}>
          {now ? (publish.isPending ? "Publishing…" : "Publish") : schedule.isPending ? "Scheduling…" : "Schedule"}
        </Button>
        <Button variant="ghost" size="sm" onClick={() => setAsking(null)}>
          Cancel
        </Button>
      </div>
      {m.error ? <ResultBox ok={false} title={now ? "Not published" : "Not scheduled"} note={m.error.message} /> : null}
    </div>
  );
}

function PostRow({ p }: { p: Post }) {
  const set = useSetPostState();
  const [confirm, setConfirm] = useState<Next | null>(null);
  const [link, setLink] = useState(p.external_ref ?? "");
  const id = `link-${p.id}`;
  const s = STATE[p.state];
  return (
    <li className="flex min-w-0 flex-col gap-2 rounded-control border border-line p-3">
      <div className="flex min-w-0 items-start gap-3">
        {p.thumb_url ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={p.thumb_url} alt="" className="size-16 shrink-0 rounded-control object-cover" />
        ) : (
          <div className="size-16 shrink-0 rounded-control bg-sunken" />
        )}
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="text-sm">
            <span className="font-mono">{clock(p.scheduled_at)}</span> · {p.placement.replace("_", " ")}
            {p.frames > 1 ? ` · ${p.frames} frames` : ""}
            {p.has_video ? ` · video${p.video_seconds ? ` ${Math.round(p.video_seconds)} s` : ""}` : ""}
          </span>
          <span className="truncate font-medium">{p.hook}</span>
          <span className="truncate text-xs text-muted">
            {p.client_name} ·{" "}
            <Link href={`/campaigns/view/?id=${p.campaign_id}`} className="underline">
              {p.campaign_name || "Campaign"}
            </Link>
          </span>
          <span className={`text-xs ${p.overdue ? "text-warn" : s.tone}`}>
            {onAthena(p) ? `Athena publishes this at ${clock(p.scheduled_at)}` : s.label}
            {p.overdue && !onAthena(p) ? ", past its time: say what happened" : ""}
            {p.external_ref?.startsWith("https://") ? (
              <>
                {" · "}
                <a href={p.external_ref} className="underline" target="_blank" rel="noreferrer">
                  the post
                </a>
              </>
            ) : null}
          </span>
          {p.note ? <span className="text-xs text-muted">{p.note}</span> : null}
        </div>
      </div>
      {confirm ? (
        <form
          className="flex flex-col gap-2 rounded-control border border-accent-line p-2"
          onSubmit={(e) => {
            e.preventDefault();
            set.mutate({ id: p.id, body: { state: confirm, external_ref: confirm === "published" && link.trim() ? link.trim() : null, note: "" } }, { onSuccess: () => setConfirm(null) });
          }}
        >
          {confirm === "published" ? (
            <>
              <Label htmlFor={id}>Link to the published post (optional)</Label>
              <UrlInput id={id} value={link} onChange={(e) => setLink(e.target.value)} placeholder="https://www.instagram.com/p/…" aria-label="Link to the published post (optional)" />
            </>
          ) : (
            <p className="text-sm">Mark this post {STATE[confirm === "ready" ? "ready" : confirm].label.toLowerCase()}?</p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="primary" size="sm" disabled={set.isPending}>
              Confirm
            </Button>
            <Button type="button" variant="ghost" size="sm" onClick={() => setConfirm(null)}>
              Cancel
            </Button>
          </div>
          {set.error ? <ResultBox ok={false} title="Could not do that" note={set.error.message} /> : null}
        </form>
      ) : MOVES[p.state].length ? (
        <div className="flex flex-wrap gap-2">
          <PublishNow p={p} />
          {MOVES[p.state].map((m) => (
            <Button key={m.to} variant={m.to === "cancelled" ? "ghost" : "secondary"} size="sm" onClick={() => setConfirm(m.to)}>
              {m.label}
            </Button>
          ))}
        </div>
      ) : null}
    </li>
  );
}

function Schedule() {
  const q = useSchedule();
  const v = q.data;
  const posts = v?.posts ?? [];
  const today = new Set(v?.publishing_today ?? []);
  const overdue = posts.filter((p) => p.overdue);
  const upcoming = posts.filter((p) => !p.overdue && !today.has(p.id));
  const days = [...new Set(upcoming.map((p) => dayKey(p.scheduled_at)))];
  return (
    <>
      <h1 className="display text-4xl sm:text-5xl">Schedule</h1>
      <p className="max-w-2xl text-muted">
        Every exported post with its time in Singapore. Schedule them in Metricool, Buffer or Hootsuite with the files on each campaign page, then mark what happened here. Athena does not
        publish by itself.
      </p>
      {q.isError ? <ResultBox ok={false} title="Could not do that" note={q.error.message} /> : null}
      {v && !posts.length ? <ResultBox info="Nothing scheduled yet" note="Posts appear here when a campaign's approved posts are exported." /> : null}
      {overdue.length ? (
        <Card className="flex flex-col gap-3">
          <SectionTitle icon={AlarmClock}>{`Past their time (${overdue.length})`}</SectionTitle>
          <ul className="flex flex-col gap-2">
            {overdue.map((p) => (
              <PostRow key={p.id} p={p} />
            ))}
          </ul>
        </Card>
      ) : null}
      {v ? (
        <Card className="flex flex-col gap-3">
          <SectionTitle icon={Send}>{`Publishing today (${today.size})`}</SectionTitle>
          {today.size ? (
            <ul className="flex flex-col gap-2">
              {posts
                .filter((p) => today.has(p.id) && !p.overdue)
                .map((p) => (
                  <PostRow key={p.id} p={p} />
                ))}
            </ul>
          ) : (
            <p className="text-sm text-muted">Nothing goes out today.</p>
          )}
        </Card>
      ) : null}
      {days.length ? (
        <Card className="flex flex-col gap-4">
          <SectionTitle icon={CalendarDays}>Coming up</SectionTitle>
          {days.map((d) => {
            const list = upcoming.filter((p) => dayKey(p.scheduled_at) === d);
            const label = list[0] ? day(list[0].scheduled_at) : d;
            return (
              <section key={d} className="flex flex-col gap-2" aria-label={label}>
                <h3 className="text-sm font-semibold text-muted">{label}</h3>
                <ul className="flex flex-col gap-2">
                  {list.map((p) => (
                    <PostRow key={p.id} p={p} />
                  ))}
                </ul>
              </section>
            );
          })}
        </Card>
      ) : null}
    </>
  );
}

export default function SchedulePage() {
  return <AppShell>{() => <Schedule />}</AppShell>;
}
