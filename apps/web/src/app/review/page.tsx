"use client";

import { ApiError, type ReviewItem, useReviewPage } from "@athena/api-client";
import { CircleAlert, CircleCheck, Film, Send } from "lucide-react";
import { useState, useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";
import { Wordmark } from "@/components/wordmark";

// The key to this link is in the address fragment (#t=...), which a browser never sends to a server,
// so it stays out of access logs. Read on the client only: the page is a static export.
const subscribe = () => () => {};
const readToken = () => new URLSearchParams(window.location.hash.slice(1)).get("t") ?? new URLSearchParams(window.location.search).get("t");

const when = (iso: string) => new Date(iso).toLocaleString("en-SG", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
const day = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-SG", { weekday: "short", day: "numeric", month: "short" });

function Notice({ title, children, tone = "info" }: { title: string; children: React.ReactNode; tone?: "info" | "bad" | "ok" }) {
  const box = { info: "border-info/40 bg-info/10", bad: "border-bad/40 bg-bad/10", ok: "border-ok/40 bg-ok/10" }[tone];
  const Icon = tone === "ok" ? CircleCheck : CircleAlert;
  return (
    <div role={tone === "bad" ? "alert" : "status"} className={`flex items-start gap-3 rounded-control border px-4 py-3 text-sm ${box}`}>
      <Icon aria-hidden className="mt-0.5 size-5 shrink-0" />
      <div className="flex flex-col gap-1">
        <p className="font-semibold text-fg">{title}</p>
        <p className="text-fg">{children}</p>
      </div>
    </div>
  );
}

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-col gap-5 px-4 py-6 sm:py-10">
      <Wordmark />
      {children}
    </main>
  );
}

function Post({ item, gate, open, busy, onDecide }: { item: ReviewItem; gate: number; open: boolean; busy: boolean; onDecide: (action: "approve" | "reject", comment: string) => void }) {
  const [comment, setComment] = useState(item.comment);
  const pictures = item.pictures ?? [];
  const copy = item.copy ?? [];
  const id = `post-${item.id}`;
  return (
    <article aria-labelledby={`${id}-title`} className="flex min-w-0 flex-col gap-4 break-words rounded-card border border-line bg-surface p-4 sm:p-5">
      <header className="flex flex-col gap-1">
        <p className="text-xs text-muted">
          {day(item.date)} · {item.channel.replace(/_/g, " ")}
        </p>
        <h2 id={`${id}-title`} className="display text-xl leading-tight text-fg">
          {item.hook}
        </h2>
        {item.decision ? (
          <p className={`text-sm font-medium ${item.decision === "approve" ? "text-ok" : "text-bad"}`}>{item.decision === "approve" ? "You approved this" : "You rejected this"}</p>
        ) : (
          <p className="text-sm text-warn">Waiting for your decision</p>
        )}
      </header>
      {pictures.length ? (
        <ul className="relative flex snap-x gap-3 overflow-x-auto pb-1" aria-label="Pictures">
          {pictures.map((p) => (
            <li key={`${p.frame_index}-${p.ratio}-${p.language}`} className="w-48 shrink-0 snap-start sm:w-56">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={p.url} alt={`${item.hook}: picture ${p.frame_index + 1}, ${p.ratio}`} className="w-full rounded-control border border-line" />
              <p className="mt-1 text-xs text-muted">{p.ratio}</p>
            </li>
          ))}
        </ul>
      ) : null}
      {gate === 1 ? (
        <ol className="flex flex-col gap-3" aria-label="What each picture will say">
          {item.frames.map((f, i) => (
            <li key={`${f.headline}-${i}`} className="flex gap-3">
              {f.photo_url ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={f.photo_url} alt={`Photo for: ${f.headline}`} className="size-20 shrink-0 rounded-control border border-line object-cover" />
              ) : null}
              <div className="min-w-0">
                <p className="font-semibold text-fg">{f.headline}</p>
                {f.subline ? <p className="text-sm text-muted">{f.subline}</p> : null}
                {f.to_film ? (
                  <p className="mt-1 flex items-start gap-1 text-sm text-fg">
                    <Film aria-hidden className="mt-0.5 size-4 shrink-0 text-accent" />
                    <span><b>For you to film:</b> {f.to_film}</span>
                  </p>
                ) : null}
              </div>
            </li>
          ))}
        </ol>
      ) : null}
      {copy.length ? (
        <div className="flex flex-col gap-3">
          {copy.map((c) => (
            <div key={c.placement} className="rounded-control bg-sunken px-3 py-2">
              <p className="text-xs font-semibold uppercase tracking-wide text-muted">Caption, {c.placement.replace(/_/g, " ")}</p>
              <p className="mt-1 whitespace-pre-wrap text-sm text-fg">{c.caption}</p>
              {(c.hashtags ?? []).length ? <p className="mt-1 break-words text-sm text-muted">{(c.hashtags ?? []).map((h) => (h.startsWith("#") ? h : `#${h}`)).join(" ")}</p> : null}
            </div>
          ))}
        </div>
      ) : null}
      {open ? (
        <div className="flex flex-col gap-3 border-t border-line pt-4">
          <div className="flex flex-col gap-1.5">
            <label htmlFor={`${id}-comment`} className="text-sm font-semibold text-fg">
              Your comment <span className="font-normal text-muted">(needed if you reject)</span>
            </label>
            <textarea
              id={`${id}-comment`}
              rows={3}
              maxLength={2000}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              className="w-full rounded-control border border-line-strong bg-sunken px-3 py-2 text-base text-fg placeholder:text-faint"
              placeholder="What do you like, or what should change?"
            />
          </div>
          <div className="flex flex-col gap-2 sm:flex-row">
            <Button className="h-12 flex-1" variant="primary" disabled={busy} onClick={() => onDecide("approve", comment)}>
              <CircleCheck aria-hidden /> Approve
            </Button>
            <Button className="h-12 flex-1" variant="secondary" disabled={busy || !comment.trim()} onClick={() => onDecide("reject", comment)}>
              <Send aria-hidden /> Reject and send back
            </Button>
          </div>
        </div>
      ) : null}
    </article>
  );
}

export default function ReviewPage() {
  const token = useSyncExternalStore(subscribe, readToken, () => null);
  const hydrated = useSyncExternalStore(subscribe, () => true, () => false);
  const { page, decide } = useReviewPage(token);
  const [sent, setSent] = useState<string | null>(null);
  const data = page.data;

  if (!hydrated || (token && page.isLoading)) {
    return (
      <Shell>
        <p role="status" className="text-muted">
          Opening your review…
        </p>
      </Shell>
    );
  }
  if (!token) {
    return (
      <Shell>
        <h1 className="display text-3xl text-fg">This link cannot be opened</h1>
        <Notice title="The link is incomplete" tone="bad">
          The address is missing the part that unlocks your review. Open the link exactly as the agency sent it, or ask them for a new one.
        </Notice>
      </Shell>
    );
  }
  if (!data) {
    const err = page.error;
    return (
      <Shell>
        <h1 className="display text-3xl text-fg">This link cannot be opened</h1>
        <Notice title="We could not open your review" tone="bad">
          {err instanceof ApiError ? err.message : (err?.message ?? "Something went wrong.")} If you think this is a mistake, ask the agency for a new link.
        </Notice>
      </Shell>
    );
  }
  const total = data.items.length;
  const decideError = decide.error;
  return (
    <Shell>
      <header className="flex flex-col gap-1">
        <p className="text-sm text-muted">{data.client_name}</p>
        <h1 className="display text-3xl leading-tight text-fg">{data.campaign_name}</h1>
        <p className="text-muted">
          {data.stage_title} for your review · for {data.reviewer} · this link works until {when(data.expires_at)}
        </p>
      </header>
      {!data.open ? <Notice title="This review is closed">The agency has moved the campaign on, so decisions can no longer be changed. You can still see what you decided.</Notice> : null}
      {sent ? (
        <Notice title="Sent" tone="ok">
          {sent}
        </Notice>
      ) : null}
      {decideError ? (
        <Notice title="That did not go through" tone="bad">
          {decideError.message}
        </Notice>
      ) : null}
      {total === 0 ? (
        <Notice title="Nothing is waiting for you">There are no posts for you to review right now. If you rejected one, it is back with the agency, and you will get a link again when it is ready.</Notice>
      ) : (
        <p role="status" className="text-sm text-muted">
          {data.waiting === 0 ? `You have decided all ${total} ${total === 1 ? "post" : "posts"}. Thank you.` : `${data.waiting} of ${total} ${total === 1 ? "post is" : "posts are"} waiting for your decision.`}
        </p>
      )}
      <div className="flex flex-col gap-4">
        {data.items.map((item) => (
          <Post
            key={`${item.id}-${item.decision ?? "none"}`}
            item={item}
            gate={data.gate}
            open={data.open}
            busy={decide.isPending}
            onDecide={(action, comment) => {
              setSent(null);
              decide.mutate(
                { conceptId: item.id, body: { action, comment } },
                { onSuccess: () => setSent(action === "approve" ? `You approved “${item.hook}”.` : `“${item.hook}” went back to the agency with your comment.`) },
              );
            }}
          />
        ))}
      </div>
    </Shell>
  );
}
