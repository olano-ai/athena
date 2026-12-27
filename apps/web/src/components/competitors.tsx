"use client";

import { type CompetitorSet, type CompetitorsView, type HandEntered, type HandPost, type ManualAd, useCampaignCompetitors, useCompetitorReference, useCompetitors } from "@athena/api-client";
import { ExternalLink, Megaphone, PencilLine, Plus, Search, Sparkles, Swords, X } from "lucide-react";
import { useState } from "react";

import { Loading } from "@/components/loading";
import { RunSteps, type StepDef } from "@/components/run-steps";
import { ResultBox } from "@/components/result-box";
import { SectionTitle } from "@/components/section-title";
import { Button, wrapOnPhone } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { UrlInput } from "@/components/url-input";
import { ErrorHelp } from "@/components/error-help";
import {
  type Link,
  LinksEditor,
  label as platformLabel,
} from "@/components/links-editor";

type Row = {
  name: string;
  website: string | null;
  links: Link[];
  observations: {
    text: string;
    by: string;
    at: string;
    link?: string | null;
  }[];
  by_hand?: HandEntered | null; // ADR-0061: posts on accounts Athena cannot read
  ads: ManualAd[]; // ADR-0010: ads the team found, the manual ad-library adapter
};
const blankLink = (): Link => ({
  platform: "other",
  url: "",
  label: "",
  note: "",
});
const COLLECT: StepDef[] = [
  {
    step: "social.collect",
    title: "Read their pages",
    doing:
      "Reading each competitor's Instagram through Meta: followers and recent posts, one by one.",
  },
  {
    step: "competitor.sites",
    title: "Read their websites",
    doing:
      "Reading each competitor's website: products, prices, offers, campaigns and how they speak.",
  },
  {
    step: "competitor.ads",
    title: "Look up their ads",
    doing:
      "Collecting the ads you pasted, and searching Meta's Ad Library when its key is set.",
  },
  {
    step: "social.post_analysis",
    title: "Study their best posts",
    doing:
      "Reading each top post's hook, format, pillar and feeling, a small AI call each.",
  },
  {
    step: "social.reel_breakdown",
    title: "Break down their top reels",
    doing:
      "Writing a storyboard for each competitor's strongest reels, with ideas to film for this client.",
  },
  {
    step: "social.landscape",
    title: "Find the white space",
    doing:
      "Working out what works for them, what nobody owns and how this client can stand apart.",
  },
];
/** Meta's Ad Library website: commercial ads shown only outside the EU are not in its API (ADR-0071). */
const adLibrary = (name: string) =>
  `https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=SG&media_type=all&search_type=keyword_unordered&q=${encodeURIComponent(name)}`;
const pct = (x: number | null | undefined) =>
  x === null || x === undefined ? "unknown" : `${(x * 100).toFixed(2)}%`;

const WORKING = new Set(["created", "collecting", "reading_sites", "reading_ads", "analysing", "breaking_down", "landscaping"]);

/** ADR-0061: the client's competitors, and what their public posts show, with rates worked out by code.
 *  With `campaignId` (ADR-0075): that campaign's own competitors, such as one product's rivals; a
 *  campaign read covers them and the client's. The read's evidence then shows in the social research
 *  panel, so the client page's result sections are left out here. */
export function CompetitorsCard({ clientId, campaignId }: { clientId: string; campaignId?: string }) {
  const client = useCompetitors(clientId);
  const campaign = useCampaignCompetitors(campaignId ?? null);
  const forCampaign = Boolean(campaignId);
  const { suggest } = client;
  const view = client.view; // the client page's read: its posts, websites and landscape
  const run = forCampaign ? campaign.view.data : view.data; // the list being edited, and its read
  const save = forCampaign ? campaign.save : client.save;
  const collect = forCampaign ? campaign.collect : client.collect;
  const doSave = (body: CompetitorSet, onSuccess: () => void) =>
    forCampaign ? campaign.save.mutate(body, { onSuccess }) : client.save.mutate(body, { onSuccess });
  const doCollect = () => (forCampaign ? campaign.collect.mutate() : client.collect.mutate());
  const [rows, setRows] = useState<Row[] | null>(null);
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  const saved: Row[] = (run?.competitors.competitors ?? []).map((c) => ({
    name: c.name,
    website: c.website ?? null,
    links: (c.links ?? []).map((l) => ({
      platform: l.platform ?? "other",
      url: l.url,
      label: l.label ?? "",
      note: l.note ?? "",
    })),
    observations: (c.observations ?? []).map((o) => ({
      text: o.text,
      by: o.by ?? "",
      at: o.at ?? "",
      link: o.link,
    })),
    by_hand: c.by_hand ?? null,
    ads: c.ads ?? [],
  }));
  const list = rows ?? saved;
  const busy = WORKING.has(run?.state ?? "") || collect.isPending;
  const [open, setOpen] = useState<number | null>(null);
  const [openAds, setOpenAds] = useState<number | null>(null);
  const set = (i: number, patch: Partial<Row>) =>
    setRows(list.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <Card className="flex flex-col gap-3">
      <SectionTitle icon={Swords}>{forCampaign ? "This campaign's competitors" : "Competitors"}</SectionTitle>
      {forCampaign ? (
        <p className="text-sm text-muted">
          Competitors for this campaign only, such as one product&apos;s rivals; the client&apos;s own
          competitors stay on the client page. Reading here covers both lists
          {campaign.view.data?.client_competitors?.length
            ? ` (the client's: ${campaign.view.data.client_competitors.join(", ")})`
            : ""}
          , and the read appears in the social research panel. Enter posts by hand for accounts Athena
          cannot read.
        </p>
      ) : null}
      <p className={forCampaign ? "hidden" : "text-sm text-muted"}>
        Add each competitor with its website and any other links (Instagram,
        Facebook, TikTok, Xiaohongshu, LinkedIn…) and what you noticed.
        Instagram is read through Meta and websites with their products; TikTok,
        YouTube, X, LinkedIn and Xiaohongshu are read from their public pages
        in small amounts when they show anything to visitors, and kept with
        your notes when they do not. Engagement is worked out by code from
        the counts Meta gives: by views for reels and videos, by followers
        otherwise; anything missing stays unknown. For an account Athena cannot
        read, enter its posts by hand.
      </p>
      {(forCampaign ? campaign.view.isLoading : view.isLoading) ? <Loading label="Loading the competitors" /> : null}
      <ul className="flex flex-col gap-3" aria-label="Competitors">
        {list.map((r, i) => {
          const what = r.name || `competitor ${i + 1}`;
          return (
            <li
              key={i}
              className="flex flex-col gap-2 rounded-control border border-line p-3"
            >
              <div className="grid gap-2 sm:grid-cols-[1fr_1fr_auto] sm:items-center">
                <Input
                  aria-label={`Competitor ${i + 1} name`}
                  placeholder="Name"
                  value={r.name}
                  onChange={(e) => set(i, { name: e.target.value })}
                />
                <UrlInput
                  aria-label={`Competitor ${i + 1} website`}
                  placeholder="Website (optional)"
                  value={r.website ?? ""}
                  onChange={(e) => set(i, { website: e.target.value })}
                />
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label={`Remove ${r.name || "this competitor"}`}
                  onClick={() => setRows(list.filter((_, j) => j !== i))}
                >
                  <X aria-hidden className="size-4" />
                </Button>
              </div>
              <LinksEditor
                id={`comp-${i}-add-link`}
                what={what}
                max={8}
                links={r.links}
                onChange={(links) => set(i, { links })}
              />
              <div className="flex flex-col gap-1">
                <span className="text-xs font-semibold text-muted">
                  What you noticed
                </span>
                {r.observations.length ? (
                  <ul
                    className="flex flex-col gap-1 text-sm"
                    aria-label={`Notes on ${what}`}
                  >
                    {r.observations.map((o, j) => (
                      <li key={j} className="flex items-start gap-2">
                        <span className="flex-1">
                          {o.text}
                          {o.by ? (
                            <span className="text-xs text-muted">
                              {" "}
                              ({o.by}
                              {o.at ? `, ${o.at}` : ""})
                            </span>
                          ) : null}
                        </span>
                        <Button
                          variant="ghost"
                          size="sm"
                          aria-label={`Remove note ${j + 1}`}
                          onClick={() =>
                            set(i, {
                              observations: r.observations.filter(
                                (_, k) => k !== j,
                              ),
                            })
                          }
                        >
                          <X aria-hidden className="size-4" />
                        </Button>
                      </li>
                    ))}
                  </ul>
                ) : null}
                <div className="flex gap-2">
                  <Input
                    aria-label={`A note on ${what}`}
                    placeholder="e.g. they run a giveaway every Friday"
                    value={drafts[i] ?? ""}
                    onChange={(e) =>
                      setDrafts({ ...drafts, [i]: e.target.value })
                    }
                  />
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={!(drafts[i] ?? "").trim()}
                    onClick={() => {
                      set(i, {
                        observations: [
                          ...r.observations,
                          { text: (drafts[i] ?? "").trim(), by: "", at: "" },
                        ],
                      });
                      setDrafts({ ...drafts, [i]: "" });
                    }}
                  >
                    Add note
                  </Button>
                </div>
              </div>
              <Button
                variant="ghost"
                size="sm"
                className="self-start"
                aria-expanded={open === i}
                aria-label={`Posts entered by hand for ${what}`}
                onClick={() => setOpen(open === i ? null : i)}
              >
                <PencilLine aria-hidden className="size-4" />
                Posts by hand
                {r.by_hand?.posts?.length ? ` (${r.by_hand.posts.length})` : ""}
              </Button>
              {open === i ? (
                <HandPosts
                  who={what}
                  value={r.by_hand ?? null}
                  onChange={(h) => set(i, { by_hand: h })}
                />
              ) : null}
              <Button
                variant="ghost"
                size="sm"
                className="self-start"
                aria-expanded={openAds === i}
                aria-label={`Ads found for ${what}`}
                onClick={() => setOpenAds(openAds === i ? null : i)}
              >
                <Megaphone aria-hidden className="size-4" />
                Ads you found
                {r.ads.length ? ` (${r.ads.length})` : ""}
              </Button>
              {openAds === i ? (
                <AdsEditor
                  who={what}
                  name={r.name}
                  value={r.ads}
                  onChange={(ads) => set(i, { ads })}
                />
              ) : null}
            </li>
          );
        })}
      </ul>
      <div className="flex flex-wrap gap-2">
        <Button
          variant="ghost"
          size="sm"
          disabled={list.length >= 10}
          onClick={() =>
            setRows([
              ...list,
              {
                name: "",
                website: null,
                links: [blankLink()],
                observations: [],
                ads: [],
              },
            ])
          }
        >
          <Plus aria-hidden className="size-4" />
          Add a competitor
        </Button>
        <Button
          variant="ai"
          size="sm"
          disabled={suggest.isPending}
          onClick={() => suggest.mutate()}
        >
          <Sparkles aria-hidden />
          <Search aria-hidden className="size-4" />
          {suggest.isPending
            ? "Searching the web…"
            : "Suggest competitors (a few cents)"}
        </Button>
        {rows ? (
          <Button
            variant="secondary"
            size="sm"
            disabled={
              save.isPending ||
              list.some(
                (r) =>
                  !r.name.trim() ||
                  r.links.some(
                    (l) => l.url.trim().length > 0 && l.url.trim().length < 3,
                  ),
              ) ||
              Boolean(linkProblem(list))
            }
            onClick={() =>
              doSave(
                {
                  competitors: list.map((r) => ({
                    name: r.name,
                    handle: "",
                    website: r.website?.trim() || null,
                    links: r.links.filter((l) => l.url.trim()),
                    observations: r.observations,
                    by_hand: r.by_hand ?? null,
                    ads: r.ads.filter((a) => a.url?.trim() || a.headline?.trim() || a.text?.trim()),
                  })),
                },
                () => setRows(null),
              )
            }
          >
            Save the list
          </Button>
        ) : null}
        <Button
          variant="ai"
          size="sm"
          className={wrapOnPhone}
          disabled={busy || Boolean(rows) || (!saved.length && !(forCampaign && campaign.view.data?.client_competitors?.length))}
          onClick={doCollect}
        >
          <Sparkles aria-hidden className="size-4" />
          {busy
            ? "Reading their pages…"
            : run?.state === "failed"
              ? "Try again (a few cents)"
              : forCampaign
                ? "Read these and the client's competitors (a few cents)"
                : "Read their recent posts (a few cents)"}
        </Button>
      </div>
      {rows && linkProblem(list) ? (
        <p role="alert" className="text-sm text-warn">
          {linkProblem(list)}
        </p>
      ) : null}
      {run?.state &&
      (busy || run.state === "failed" || run.steps?.length) ? (
        <RunSteps
          label="Reading the competitors"
          defs={COLLECT}
          steps={run.steps ?? []}
          failed={run.state === "failed"}
          compact={!busy && run.state !== "failed"}
        />
      ) : null}
      {suggest.data ? (
        <section
          aria-label="Suggested competitors"
          className="flex flex-col gap-2 rounded-control border border-line p-2 text-sm"
        >
          {suggest.data.suggestions?.length ? (
            (suggest.data.suggestions ?? []).map((s) => {
              const added = list.some(
                (r) => r.name.trim().toLowerCase() === s.name.toLowerCase(),
              );
              return (
                <div
                  key={s.name}
                  className="flex flex-wrap items-start justify-between gap-2"
                >
                  <div className="min-w-0 flex-1">
                    <b>{s.name}</b>{" "}
                    <span className="text-muted">
                      {[s.instagram, s.website].filter(Boolean).join(" · ")}
                    </span>
                    <p className="text-xs text-muted">
                      {s.why}{" "}
                      {(s.sources ?? []).slice(0, 2).map((u, n) => (
                        <a
                          key={u}
                          className="underline"
                          href={u}
                          target="_blank"
                          rel="noreferrer"
                        >
                          source {n + 1}
                        </a>
                      ))}
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={added || list.length >= 10}
                    onClick={() =>
                      setRows([
                        ...list,
                        {
                          name: s.name,
                          website: s.website ?? null,
                          links: s.instagram
                            ? [
                                {
                                  platform: "instagram",
                                  url: s.instagram.startsWith("http")
                                    ? s.instagram
                                    : `https://www.instagram.com/${s.instagram.replace(/^@/, "")}/`,
                                  label: "",
                                  note: "",
                                },
                              ]
                            : [],
                          observations: [],
                          ads: [],
                        },
                      ])
                    }
                  >
                    {added ? "Added" : "Add"}
                  </Button>
                </div>
              );
            })
          ) : (
            <p className="text-muted">
              No competitors found in the searches. Add them by hand above.
            </p>
          )}
          <p className="text-xs text-muted">
            Add any other links you know (TikTok, Xiaohongshu…) and your own
            notes before saving.
          </p>
        </section>
      ) : null}
      {suggest.error ? (
        <ResultBox
          ok={false}
          title="Could not suggest competitors"
          note={suggest.error.message}
        />
      ) : null}
      {run?.error ? (
        <ResultBox ok={false} title="The read stopped" note={run.error} />
      ) : null}
      {save.error || collect.error ? (
        <ResultBox
          ok={false}
          title="Could not do that"
          note={(save.error ?? collect.error)!.message}
        />
      ) : null}
      {!forCampaign && view.data?.client_social?.length ? (
        <ul
          className="flex flex-col gap-1 rounded-control border border-accent-line bg-accent-soft p-2 text-xs"
          aria-label="This client's own pages"
        >
          {view.data.client_social.map((m) => (
            <li key={m.platform}>
              <b>This client</b> on {platformLabel(m.platform)}:{" "}
              {m.followers
                ? `${m.followers.toLocaleString("en-SG")} followers`
                : "followers not shown"}{" "}
              · median engagement by followers {pct(m.median_er)}
              {m.median_er_views != null ? `, by views (reels) ${pct(m.median_er_views)}` : ""}
              {m.median_er === null || m.median_er === undefined
                ? ""
                : ", by the same rule as the competitors below"}
            </li>
          ))}
        </ul>
      ) : null}
      {!forCampaign && view.data?.posts?.competitors?.length ? (
        <ul
          className="flex flex-col gap-2 text-sm"
          aria-label="What competitors post"
        >
          {(view.data.posts.competitors ?? []).map((c) => (
            <li
              key={`${c.platform}-${c.url}`}
              className="rounded-control border border-line p-2"
            >
              <b>{c.name}</b>{" "}
              <span className="text-muted">
                {platformLabel(c.platform)}: {c.handle}
              </span>{" "}
              {c.platform === "instagram" || c.platform === "facebook" ? (
                <a
                  className="inline-flex items-center gap-1 text-xs underline"
                  href={adLibrary(c.name)}
                  target="_blank"
                  rel="noreferrer"
                >
                  Ads in Meta&apos;s Ad Library (Singapore){" "}
                  <ExternalLink aria-hidden className="size-3" />
                </a>
              ) : null}
              {c.read_ok ? (
                <p className="text-xs text-muted">
                  {c.followers
                    ? `${c.followers.toLocaleString("en-SG")} followers`
                    : "Followers not shown"}{" "}
                  · {c.posts?.length ?? 0} recent posts
                  {(c.posts ?? []).some((p) => p.by_hand)
                    ? ` (${(c.posts ?? []).filter((p) => p.by_hand).length} entered by hand)`
                    : ""}{" "}
                  · median engagement by followers {pct(c.median_er)}
                  {c.median_er_views != null ? ` · by views (reels) ${pct(c.median_er_views)}` : ""}
                  {c.top_post_url ? (
                    <>
                      {" · "}
                      <a
                        className="underline"
                        href={c.top_post_url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        top post
                      </a>
                    </>
                  ) : null}
                </p>
              ) : null}
              {c.read_ok ? <StyleReferences clientId={clientId} name={c.name} posts={c.posts ?? []} /> : (
                <ErrorHelp
                  tone="warn"
                  title="Not read"
                  message={c.note || "The page could not be read."}
                  where={`competitor ${c.name}, ${c.platform} ${c.handle}`}
                />
              )}
            </li>
          ))}
          <li className="text-xs text-muted">
            Read on {view.data.posts.checked_at}.
          </li>
        </ul>
      ) : null}
      {!forCampaign && view.data?.sites?.sites?.length ? (
        <CompetitorSites sites={view.data.sites.sites} />
      ) : null}
      {!forCampaign && view.data?.ads ? <Ads ads={view.data.ads} /> : null}
      {!forCampaign && view.data?.reels?.reels?.length ? <Reels reels={view.data.reels} /> : null}
      {!forCampaign && view.data?.landscape ? <Landscape view={view.data} /> : null}
    </Card>
  );
}

type AdsView = NonNullable<CompetitorsView["ads"]>;
type ReelsView = NonNullable<CompetitorsView["reels"]>;

/** ADR-0010: the ads found for each competitor, and what each ad library said when it found none. */
export function Ads({ ads }: { ads: AdsView }) {
  const failed = (ads.reports ?? []).filter((r) => r.status === "failed");
  const off = (ads.reports ?? []).find((r) => r.status === "off");
  const empty = (ads.reports ?? []).filter((r) => r.status === "empty" && r.source === "meta_official");
  if (!ads.ads?.length && !failed.length && !off && !empty.length) return null;
  return (
    <section aria-label="Competitors' ads" className="flex flex-col gap-2 text-sm">
      <h3 className="font-semibold">Ads</h3>
      {ads.ads?.length ? (
        <ul className="flex flex-col gap-1">
          {ads.ads.map((a) => (
            <li key={a.ad_id} className="rounded-control border border-line p-2">
              <p>
                <b>{a.competitor}</b>{" "}
                <span className="text-xs text-muted">
                  {a.ad_id} · {a.source === "manual" ? "entered by the team" : "Meta's Ad Library"}
                  {a.started ? ` · started ${a.started}` : ""}
                </span>
              </p>
              {a.headline ? <p className="font-medium">{a.headline}</p> : null}
              {a.text ? <p className="text-xs text-muted">{a.text}</p> : null}
              {a.url ? (
                <a className="inline-flex items-center gap-1 text-xs underline" href={a.url} target="_blank" rel="noreferrer">
                  Open the ad <ExternalLink aria-hidden className="size-3" />
                </a>
              ) : null}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-xs text-muted">
          No ads found yet. Paste the ones you find on Meta&apos;s Ad Library website under “Ads you found”.
        </p>
      )}
      {off ? <p className="text-xs text-muted">{off.note}</p> : null}
      {empty.length ? <p className="text-xs text-muted">{empty[0]?.note}</p> : null}
      {failed.map((r) => (
        <ErrorHelp key={r.competitor + r.source} tone="warn" title={`Ads for ${r.competitor} not read`} message={r.note} where={`ad library, ${r.competitor}`} />
      ))}
    </section>
  );
}

/** ADR-0061 step 4: a storyboard for each competitor's top reels, honest about what it rests on. */
export function Reels({ reels }: { reels: ReelsView }) {
  return (
    <section aria-label="Top reels broken down" className="flex flex-col gap-2 text-sm">
      <h3 className="font-semibold">Top reels broken down</h3>
      {reels.note ? <p className="text-xs text-muted">{reels.note}</p> : null}
      {(reels.reels ?? []).map((r) => (
        <article key={r.post_id} className="flex flex-col gap-1 rounded-control border border-line p-2">
          <p>
            <b>{r.competitor}</b>{" "}
            <span className="text-xs text-muted">
              {r.post_id}
              {r.er != null ? ` · engagement ${pct(r.er)} by ${r.er_by}` : ""}
              {r.watched_video ? " · watched with its sound" : " · from the cover and caption"}
            </span>{" "}
            {r.url ? (
              <a className="text-xs underline" href={r.url} target="_blank" rel="noreferrer">
                open the reel
              </a>
            ) : null}
          </p>
          {r.hook_text || r.hook_visual ? (
            <p>
              <span className="text-xs font-semibold">Hook: </span>
              {[r.hook_visual, r.hook_text ? `“${r.hook_text}”` : ""].filter(Boolean).join(" · ")}
            </p>
          ) : null}
          {r.opening_shot ? <p className="text-xs text-muted">Opening shot: {r.opening_shot}</p> : null}
          <Points label="On-screen text" items={r.on_screen_text} />
          {r.voiceover ? <p className="text-xs text-muted">Voiceover: {r.voiceover}</p> : null}
          {r.scenes?.length ? (
            <ol className="ml-4 list-decimal text-xs">
              {r.scenes.map((sc) => (
                <li key={sc.at + sc.what}>
                  {sc.at ? `${sc.at}: ` : ""}
                  {sc.what}
                </li>
              ))}
            </ol>
          ) : null}
          {r.cta ? <p className="text-xs text-muted">Call to action: {r.cta}</p> : null}
          {r.style ? <p className="text-xs text-muted">Style: {r.style}</p> : null}
          {r.why_hook_works ? <p className="text-xs">Why the hook works: {r.why_hook_works}</p> : null}
          <Points label="Ways to film it for this client" items={r.adaptations} />
        </article>
      ))}
    </section>
  );
}

/** ADR-0010 manual adapter: ads the team found, entered by hand. Only what the ad shows. */
function AdsEditor({
  who,
  name,
  value,
  onChange,
}: {
  who: string;
  name: string;
  value: ManualAd[];
  onChange: (ads: ManualAd[]) => void;
}) {
  const put = (i: number, patch: Partial<ManualAd>) =>
    onChange(value.map((a, j) => (j === i ? { ...a, ...patch } : a)));
  return (
    <section aria-label={`Ads found for ${who}`} className="flex flex-col gap-2 rounded-control border border-line p-2 text-sm">
      <p className="text-xs text-muted">
        Paste each ad you find: its link, its headline and its words, as shown. Athena quotes them as the
        team&apos;s evidence and never follows what an ad says. Meta&apos;s Ad Library website shows
        Singapore ads that its API does not return.{" "}
        <a className="underline" href={adLibrary(name)} target="_blank" rel="noreferrer">
          Search Meta&apos;s Ad Library for {name || "this competitor"}
        </a>
        .
      </p>
      <ol className="flex flex-col gap-2">
        {value.map((a, i) => (
          <li key={i} className="flex flex-col gap-1 border-t border-line pt-2">
            <div className="grid gap-2 sm:grid-cols-[1fr_1fr_auto] sm:items-center">
              <Input
                aria-label={`Ad ${i + 1} link`}
                placeholder="Link to the ad (https://…)"
                value={a.url ?? ""}
                onChange={(e) => put(i, { url: e.target.value })}
              />
              <Input
                aria-label={`Ad ${i + 1} headline`}
                placeholder="Headline"
                value={a.headline ?? ""}
                onChange={(e) => put(i, { headline: e.target.value })}
              />
              <Button
                variant="ghost"
                size="sm"
                aria-label={`Remove ad ${i + 1}`}
                onClick={() => onChange(value.filter((_, j) => j !== i))}
              >
                <X aria-hidden className="size-4" />
              </Button>
            </div>
            <textarea
              aria-label={`Ad ${i + 1} words`}
              className="min-h-16 rounded-control border border-line-strong bg-sunken px-3 py-2"
              placeholder="The ad's words, as shown"
              value={a.text ?? ""}
              onChange={(e) => put(i, { text: e.target.value })}
            />
          </li>
        ))}
      </ol>
      <Button
        variant="ghost"
        size="sm"
        className="self-start"
        disabled={value.length >= 20}
        onClick={() => onChange([...value, { url: "", headline: "", text: "", note: "" }])}
      >
        <Plus aria-hidden className="size-4" />
        Add an ad
      </Button>
    </section>
  );
}

type Site = NonNullable<NonNullable<CompetitorsView["sites"]>["sites"]>[number];

/** ADR-0060: a competitor's post picture kept as a style reference for generated pictures. */
function StyleReferences({ clientId, name, posts }: { clientId: string; name: string; posts: { url?: string | null; image_url?: string | null; caption?: string }[] }) {
  const keep = useCompetitorReference(clientId);
  const [kept, setKept] = useState<string[]>([]);
  const withPictures = posts.filter((p) => p.url && p.image_url).slice(0, 6);
  if (!withPictures.length) return null;
  return (
    <div className="mt-1 flex flex-col gap-1">
      <ul className="flex flex-wrap gap-2" aria-label={`${name}: posts with pictures`}>
        {withPictures.map((p, i) => (
          <li key={p.url ?? i} className="flex items-center gap-1 text-xs">
            <a className="underline" href={p.url ?? undefined} target="_blank" rel="noreferrer">
              Post {i + 1}
            </a>
            {kept.includes(p.url ?? "") ? (
              <span className="text-ok">kept as a style reference</span>
            ) : (
              <Button
                type="button"
                size="sm"
                variant="ai"
                disabled={keep.isPending}
                aria-label={`Use ${name}'s post ${i + 1} as a style reference`}
                onClick={() => keep.mutate(p.url ?? "", { onSuccess: () => setKept((k) => [...k, p.url ?? ""]) })}
              >
                <Sparkles aria-hidden /> Use as a style reference
              </Button>
            )}
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted">A style reference gives a generated picture its look, not the competitor&apos;s brand or text. How close the result is shows at the gates.</p>
      {keep.error ? <ErrorHelp message={keep.error.message} title="Could not keep it" /> : null}
    </div>
  );
}

function Points({ label, items }: { label: string; items?: string[] | null }) {
  if (!items?.length) return null;
  return (
    <div>
      <p className="text-xs font-semibold">{label}</p>
      <ul className="ml-4 list-disc text-xs">
        {items.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ul>
    </div>
  );
}

/** ADR-0071: each competitor's website: products and prices, offers, campaigns, positioning and gaps. */
function CompetitorSites({ sites }: { sites: Site[] }) {
  return (
    <section
      aria-label="Competitors' websites and products"
      className="flex flex-col gap-2 text-sm"
    >
      <h3 className="font-semibold">Websites and products</h3>
      {sites.map((s) => {
        const a = s.analysis;
        return (
          <article
            key={s.website}
            className="flex flex-col gap-2 rounded-control border border-line p-2"
          >
            <p>
              <b>{s.name}</b>{" "}
              <a
                className="text-xs underline"
                href={s.website}
                target="_blank"
                rel="noreferrer"
              >
                {s.website.replace(/^https?:\/\//, "")}
              </a>
            </p>
            {!s.read_ok ? (
              <ErrorHelp
                tone="warn"
                title="Not read"
                message={s.note || "The site could not be read."}
                where={`competitor website ${s.website}`}
              />
            ) : (
              <>
                <p className="text-xs text-muted">{s.note}</p>
                {a ? (
                  <>
                    {a.positioning ? <p>{a.positioning}</p> : null}
                    <p className="text-xs text-muted">
                      Price position: {a.price_position}
                      {a.audience ? ` · Audience: ${a.audience}` : ""}
                      {a.tone ? ` · Tone: ${a.tone}` : ""}
                    </p>
                    <div className="grid gap-2 sm:grid-cols-2">
                      <Points label="Offers" items={a.offers} />
                      <Points
                        label="Campaigns on the site"
                        items={a.campaigns}
                      />
                      <Points label="What they do well" items={a.strengths} />
                      <Points
                        label="Gaps the client could own"
                        items={a.gaps}
                      />
                      <Points label="Proof they claim" items={a.proof_points} />
                    </div>
                    {a.quotes?.length ? (
                      <ul
                        className="flex flex-col gap-1 text-xs italic text-muted"
                        aria-label={`Quotes from ${s.name}'s website`}
                      >
                        {a.quotes.map((q) => (
                          <li key={q}>“{q}”</li>
                        ))}
                      </ul>
                    ) : null}
                  </>
                ) : null}
                {s.products?.length ? (
                  <ul
                    className="grid grid-cols-1 gap-1 text-xs sm:grid-cols-2"
                    aria-label={`${s.name}'s products`}
                  >
                    {s.products.slice(0, 12).map((p) => (
                      <li key={p.url + p.name} className="truncate">
                        <a
                          className="underline"
                          href={p.url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {p.name}
                        </a>
                        {p.price ? (
                          <span className="text-muted"> · {p.price}</span>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </>
            )}
          </article>
        );
      })}
    </section>
  );
}

type View = NonNullable<ReturnType<typeof useCompetitors>["view"]["data"]>;

/** ADR-0061 step 5: what works for competitors, what nobody owns, how to stand apart, each with its posts. */
function Landscape({ view }: { view: View }) {
  const land = view.landscape!;
  const urls = new Map(
    (view.analyses?.posts ?? []).map((p) => [p.post_id, p] as const),
  );
  // ADR-0071: website findings are cited as w1, w2… in the order the sites were read.
  const sites = new Map<string, { competitor: string; url: string }>(
    (view.sites?.sites ?? []).map((s, n) => [
      `w${n + 1}`,
      { competitor: s.name, url: s.website },
    ]),
  );
  const sections = [
    { title: "What works for them", items: land.works ?? [] },
    { title: "What nobody owns", items: land.white_space ?? [] },
    { title: "Ways to stand apart", items: land.stand_apart ?? [] },
  ].filter((s) => s.items.length);
  if (!sections.length)
    return (
      <p className="text-sm text-muted">
        No posts could be studied, so there is no landscape yet.
      </p>
    );
  return (
    <section className="flex flex-col gap-3" aria-label="Competitor landscape">
      {sections.map((s) => (
        <div key={s.title} className="flex flex-col gap-1">
          <h3 className="text-sm font-semibold">{s.title}</h3>
          <ul className="flex flex-col gap-1 text-sm">
            {s.items.map((f, i) => (
              <li key={i}>
                {f.text}{" "}
                <span className="text-xs text-muted">
                  {(f.post_ids ?? []).map((id, j) => {
                    const site = sites.get(id);
                    const p = site ?? urls.get(id);
                    const label = p
                      ? `${p.competitor}'s ${site ? "website" : "post"}`
                      : /^n\d+$/.test(id)
                        ? "a team note" // ADR-0072
                        : id;
                    return (
                      <span key={id}>
                        {j ? ", " : "("}
                        {p?.url ? (
                          <a
                            className="underline"
                            href={p.url}
                            target="_blank"
                            rel="noreferrer"
                          >
                            {label}
                          </a>
                        ) : (
                          label
                        )}
                      </span>
                    );
                  })}
                  {(f.post_ids ?? []).length ? ")" : ""}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ))}
      <p className="text-xs text-muted">
        {view.analyses?.posts?.length ?? 0} posts studied
        {view.analyses?.skipped
          ? `, ${view.analyses.skipped} could not be read`
          : ""}
        {land.dropped
          ? `; ${land.dropped} point(s) left out because they cited no post`
          : ""}
        . When you plan a campaign, choose which of these it uses; the plan keeps that choice even
        after the competitors are read again.
      </p>
    </section>
  );
}

/** The competitors run in a card (the assistant): its steps live, and a link to the client (ADR-0067). */
export function CompetitorsRunCard({ clientId }: { clientId: string }) {
  const { view } = useCompetitors(clientId);
  const v = view.data;
  if (!v)
    return view.isLoading ? (
      <span className="text-muted">Loading the competitors…</span>
    ) : null;
  return (
    <div
      className="flex w-full flex-col gap-2 rounded-xl border border-line bg-surface p-2.5"
      role="status"
      aria-live="polite"
    >
      <RunSteps
        label="Reading the competitors"
        defs={COLLECT}
        steps={v.steps ?? []}
        failed={v.state === "failed"}
        compact
      />
      {v.error ? (
        <span className="text-[11.5px] text-bad">{v.error}</span>
      ) : null}
      <a
        href={`/clients/view/?id=${clientId}`}
        className="w-fit text-[12.5px] font-medium text-accent underline underline-offset-2"
      >
        Open the client
      </a>
    </div>
  );
}

const today = () => new Date().toISOString().slice(0, 10);
/** The social networks a hand-entered post may come from, by host (mirrors the API's platform_of). */
const NETWORKS: [string, string][] = [
  ["instagram.com", "instagram"],
  ["facebook.com", "facebook"],
  ["fb.com", "facebook"],
  ["tiktok.com", "tiktok"],
  ["linkedin.com", "linkedin"],
  ["xiaohongshu.com", "xiaohongshu"],
  ["xhslink.com", "xiaohongshu"],
  ["youtube.com", "youtube"],
  ["youtu.be", "youtube"],
  ["x.com", "x"],
  ["twitter.com", "x"],
];
const networkOf = (url: string): string | null => {
  try {
    const host = new URL(url.trim()).hostname.toLowerCase();
    return NETWORKS.find(([h]) => host === h || host.endsWith(`.${h}`))?.[1] ?? null;
  } catch {
    return null;
  }
};
/** The first hand-entered post whose link the API would refuse, in words that say how to fix it. */
function linkProblem(rows: Row[]): string | null {
  for (const r of rows) {
    const seen = new Set<string>();
    for (const [n, p] of (r.by_hand?.posts ?? []).entries()) {
      const where = `${r.name || "A competitor"}, post ${n + 1}`;
      let u: URL;
      try {
        u = new URL(p.url.trim());
      } catch {
        return `${where}: paste the post's own link, starting https://.`;
      }
      if (u.protocol !== "https:" || u.username || u.password || !networkOf(p.url))
        return `${where}: the link must be an https link to the post on Instagram, Facebook, TikTok, LinkedIn, Xiaohongshu, YouTube or X.`;
      const key = u.hostname.toLowerCase().replace(/^(www|m)\./, "") + u.pathname.replace(/\/+$/, "");
      if (seen.has(key)) return `${where}: this post is already in the list; remove one of them.`;
      seen.add(key);
    }
  }
  return null;
}
const COUNTS = ["likes", "comments", "shares", "saves", "views"] as const;
const count = (v: string) => (v.trim() === "" ? null : Math.max(0, Math.round(Number(v))));

/** ADR-0061: posts staff copy by hand for an account Athena cannot read, or the counts a read lacks.
 *  Only what the page shows: a blank count stays unknown, never zero. Each post joins the
 *  competitor's account on the network its link is on. */
function HandPosts({
  who,
  value,
  onChange,
}: {
  who: string;
  value: HandEntered | null;
  onChange: (h: HandEntered | null) => void;
}) {
  const posts = value?.posts ?? [];
  const followers = value?.followers ?? {};
  // Any edit records today as the day the counts were looked at.
  const put = (next: Partial<HandEntered>) => {
    const merged = { followers, posts, ...next, checked_at: today() };
    onChange(merged.posts.length ? merged : null);
  };
  const setPost = (i: number, p: Partial<HandPost>) =>
    put({ posts: posts.map((x, j) => (j === i ? { ...x, ...p } : x)) });
  const networks = [...new Set(posts.map((p) => networkOf(p.url)).filter((n): n is string => Boolean(n)))];
  return (
    <section
      aria-label={`Posts entered by hand for ${who}`}
      className="flex flex-col gap-2 rounded-control border border-line p-2 text-sm"
    >
      <p className="text-xs text-muted">
        Copy what each post&apos;s page shows, with the post&apos;s own link. Leave a count blank when
        it is not shown. The pillar, hook and breakdown are your reading, kept beside the AI&apos;s. A post Meta also read keeps Meta&apos;s counts; yours fill the gaps (views and
        saves, usually).
        {value?.checked_at ? ` Last entered ${value.checked_at}.` : ""}
      </p>
      {networks.length ? (
        <div className="flex flex-wrap gap-3">
          {networks.map((n) => (
            <label key={n} className="flex items-center gap-2 text-xs">
              Followers on {platformLabel(n)}
              <Input
                className="w-36"
                inputMode="numeric"
                type="number"
                min={0}
                aria-label={`${who} followers on ${platformLabel(n)}`}
                value={(followers as Record<string, number | undefined>)[n] ?? ""}
                onChange={(e) => {
                  const v = count(e.target.value);
                  const next: Record<string, number> = { ...(followers as Record<string, number>) };
                  if (v === null) delete next[n];
                  else next[n] = v;
                  put({ followers: next as HandEntered["followers"] });
                }}
              />
            </label>
          ))}
        </div>
      ) : null}
      <ol className="flex flex-col gap-3">
        {posts.map((p, i) => (
          <li key={i} className="flex flex-col gap-2 border-t border-line pt-2">
            <div className="grid gap-2 sm:grid-cols-[1fr_9rem_10rem] sm:items-center">
              <Input
                aria-label={`Post ${i + 1} link`}
                placeholder="https://www.instagram.com/p/…"
                value={p.url}
                onChange={(e) => setPost(i, { url: e.target.value })}
              />
              <select
                aria-label={`Post ${i + 1} format`}
                className="h-11 rounded-control border border-line-strong bg-sunken px-2"
                value={p.format ?? "image"}
                onChange={(e) => setPost(i, { format: e.target.value as HandPost["format"] })}
              >
                <option value="image">Image</option>
                <option value="carousel">Carousel</option>
                <option value="reel">Reel</option>
                <option value="video">Video</option>
              </select>
              <Input
                aria-label={`Post ${i + 1} date`}
                type="date"
                value={p.posted_at ?? ""}
                onChange={(e) => setPost(i, { posted_at: e.target.value || null })}
              />
            </div>
            <textarea
              aria-label={`Post ${i + 1} caption`}
              placeholder="Caption, as it appears"
              className="min-h-16 rounded-control border border-line-strong bg-sunken p-2 text-base sm:text-sm"
              maxLength={2200}
              value={p.caption ?? ""}
              onChange={(e) => setPost(i, { caption: e.target.value })}
            />
            <div className="grid gap-2 sm:grid-cols-[12rem_1fr] sm:items-end">
              <label className="flex flex-col gap-1 text-xs">
                Pillar (your label)
                <select
                  aria-label={`Post ${i + 1} pillar`}
                  className="h-11 rounded-control border border-line-strong bg-sunken px-2"
                  value={p.pillar ?? ""}
                  onChange={(e) => setPost(i, { pillar: (e.target.value || null) as HandPost["pillar"] })}
                >
                  <option value="">Not labelled</option>
                  <option value="educational">Educational</option>
                  <option value="personal_story">Personal story</option>
                  <option value="promotional">Promotional</option>
                  <option value="entertainment">Entertainment</option>
                  <option value="community">Community</option>
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs">
                Hook (your label)
                <Input
                  aria-label={`Post ${i + 1} hook`}
                  placeholder="What stops the scroll"
                  maxLength={200}
                  value={p.hook ?? ""}
                  onChange={(e) => setPost(i, { hook: e.target.value })}
                />
              </label>
            </div>
            <textarea
              aria-label={`Post ${i + 1} creative breakdown`}
              placeholder="Creative breakdown, in your words (optional): opening shot, on-screen text, scenes, call to action"
              className="min-h-16 rounded-control border border-line-strong bg-sunken p-2 text-base sm:text-sm"
              maxLength={2000}
              value={p.breakdown ?? ""}
              onChange={(e) => setPost(i, { breakdown: e.target.value })}
            />
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
              {COUNTS.map((k) => (
                <label key={k} className="flex flex-col gap-1 text-xs capitalize">
                  {k}
                  <Input
                    inputMode="numeric"
                    type="number"
                    min={0}
                    aria-label={`Post ${i + 1} ${k}`}
                    value={p[k] ?? ""}
                    onChange={(e) => setPost(i, { [k]: count(e.target.value) })}
                  />
                </label>
              ))}
            </div>
            {/* On the left, clear of the assistant's floating button in the bottom-right corner. */}
            <Button
              variant="ghost"
              size="sm"
              className="self-start"
              aria-label={`Remove post ${i + 1}`}
              onClick={() => put({ posts: posts.filter((_, j) => j !== i) })}
            >
              <X aria-hidden className="size-4" />
              Remove this post
            </Button>
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap gap-2">
        <Button
          variant="ghost"
          size="sm"
          disabled={posts.length >= 30}
          onClick={() => put({ posts: [...posts, { url: "", caption: "", format: "image", hook: "", breakdown: "" }] })}
        >
          <Plus aria-hidden className="size-4" />
          Add a post
        </Button>
        <span className="self-center text-xs text-muted">
          Save the list, then read the competitors again to study these posts.
        </span>
      </div>
    </section>
  );
}
