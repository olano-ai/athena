---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: [content planner]
informed: []
supersedes: []
related: [ADR-0003, ADR-0005, ADR-0010, ADR-0020, ADR-0023, ADR-0029, ADR-0030, ADR-0038, ADR-0059, ADR-0060, ADR-0062, ADR-0063]
---

# ADR-0061: Competitor social content analysis: collect posts and engagement, analyse every post, break down the top reels, find the white space

> **Implementation:** ✅ Completed: competitor handles and links per client; `social.collect` reads their Instagram through Meta's Business Discovery (ADR-0068), and staff can enter posts by hand for accounts it cannot read, with engagement by code (by views for reels and videos, by followers otherwise); `competitor.sites` reads their websites and products (ADR-0071); `social.post_analysis` studies each competitor's strongest posts (free tier first) and `social.landscape` writes what works, the white space and ways to stand apart, each citing posts, website findings or the team's notes on competitors (ADR-0072), with the client's own pages rated the same way as a benchmark; a social research panel in the plan form shows each read's evidence (each competitor's pillar mix and top performers, every post's counts, rate and basis, the AI's reading beside the team's labels), can have the AI analyse a read's posts again on demand, and staff choose which findings a plan uses, from any read, and the plan pins them for its alignment, directions, strategy, calendar and posts, and for later always-on months. `social.reel_breakdown` writes a storyboard and two or three adaptations for each competitor's top three reels, and the landscape can cite it. `social.reel` 2.0 watches the reel with its sound (every on-screen line, timed scenes, the voiceover or "No voiceover"), promoted on 2026-11-14 after the `social_reel` suite passed 6/6 and the judge preferred it to 1.0 on all six; when the video cannot be read it falls back to the cover and the artifact says the reel was not watched; competitors' ads can be read through an ad-library interface (ADR-0010). Meta's video address is kept with each post, the reel is fetched within Gemini's inline limit, and the task type "Watching videos" sends it only to models that read video; shot lists for reels the client films are built (a frame can be `film`: Gate 1 makes and charges nothing for it, the plan, the client link and a `shot-list.txt` in the export say what to film, and the scheduler waits for the footage); `plan.concepts` 3.0 proposes them only when the team's notes say the client can film, promoted after the `plan_concepts` suite passed 6/6 (a barber who films their own reels among them) and the judge found it non-inferior to 2.0 (checked 2026-11-14; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0068](0068-social-reads-through-meta-graph-api.md) (2026-11-08).** Instagram is read through Meta's Graph API (Business Discovery on the client's connection) now; the logged-out browser route (`playwright_public`) is not built, because Instagram and Facebook show login walls to servers and Firecrawl refuses them.

## Context and problem statement

ADR-0010's research covers search demand, trends and ads. It does not look at what competitors post organically on Instagram and TikTok, how those posts perform, or why the best ones work. The agency's content planner works in four steps: scrape competitors' posts with their metrics and engagement rate (ER); give every post a basic analysis (hook, topic, format, pillar and so on) with a model that watches video and hears audio; break down the top-performing reels in depth (hook, opening shot, on-screen text, voiceover, timed scenes, CTA, style, why the hook works, how to adapt it); then decide how the client can stand apart. She built a prototype with a Playwright scraper and Gemini Flash. This ADR brings that workflow into Athena.

## Decision drivers

- Competitors' organic social content is the most direct evidence of what works in a client's category.
- Metrics must say where they came from and which are missing; logged-out pages hide some of them.
- Video analysis needs a model that takes video and audio (ADR-0059 puts the free tier first).
- The source of posts and metrics must be swappable: a scraper now, Meta's official API later.
- Every step stays a typed, single LLM call or plain code (ADR-0003), and every call is metered (ADR-0020).

## Considered options

1. **Four steps in Athena behind a `SocialSource` interface: Playwright on public pages for the prototype, Meta's business discovery API next, manual entry always.**
2. Meta's business discovery API only.
3. A third-party social analytics provider.
4. Keep the content planner's tool outside Athena and paste its results into the brief.

## Decision outcome

**Chosen option 1.**

### Where it runs

A plan can include **competitor analysis** next to web research (ADR-0010), before the alignment step (ADR-0062). Its inputs are the competitors' social handles in the brand library's `CompetitorSet` (ADR-0030), which gains `handles: [{platform, handle}]`. Instagram comes first; TikTok later uses the same interface. Results are stored per client and reused across campaigns until staff refresh them, so a monthly always-on run does not scrape again unless asked.

### 1. `social.collect` → `CompetitorPosts`

A `SocialSource` interface with three adapters:

| Adapter | When | What it gives |
|---|---|---|
| `playwright_public` | **Now (prototype)** | Logged-out public profile and post pages: caption, date, media type, image or video file, and the counts the page shows (likes, comments, views where shown). Shares, saves and reposts are usually missing. |
| `meta_business_discovery` | **Next**, when the agency's Facebook app is set up | Instagram Graph API business discovery: followers, and per post `like_count`, `comments_count` and `view_count`. Business and creator accounts only. Free to call. |
| `manual` | Always | Staff paste post URLs and metrics, or upload a CSV, for anything the others cannot read. |

- Limits: at most 30 recent posts per competitor and 10 competitors per client by default (`config/social.yaml`). Pages load one at a time with a delay; no logging in, no CAPTCHA solving. A blocked or login-walled page is recorded as unreadable, never guessed (the same rule as the client's own profiles in `social.analyse`).
- Each metric carries `source` (`page`, `graph_api`, `manual`) and `checked_at`. A missing metric is `null`, never zero.
- Video files are kept in blob storage like crawl snapshots (ADR-0023 retention: 180 days after last use).

### 2. Engagement rate, by code

- **ER by followers** = (likes + comments + shares + saves, counting only the ones we have) ÷ followers.
- **ER by views** (reels) = the same interactions ÷ views.
- Each post records `er_basis`, the metrics that went into it, so an ER from likes and comments alone is labelled as such. "Top performers" are ranked by ER by views for reels and ER by followers otherwise, within each competitor, so a large account does not crowd out a small one.

### 3. `social.post_analysis` → `PostAnalysis` per post

One V-tier call per post with its video (or images), audio and caption, free tier first (ADR-0059). Typed fields, from the content planner's prototype: hook (opening text), hook mechanism, topic, narrative, format, recurring format (series), setting, subject, visual style, product placement, personal or informational, and content pillar (educational, personal story, promotional, entertainment, community). Captions and transcripts are untrusted input (ADR-0023).

### 4. `social.reel_breakdown` → `ReelBreakdown` for the top performers

For the top 3 reels per competitor by ER (configurable), one V-tier call writes a storyboard:

- **Hook:** visual and on-screen text.
- **Opening shot:** scene, framing, subject, angle, lighting.
- **On-screen text:** in order.
- **Voiceover:** tone, and the spoken lines.
- **Scenes and flow:** timed segments, each with what happens.
- **CTA:** visual and spoken.
- **Style:** colour palette, music, caption styling, editing style.
- **Why the hook works.**
- **Adaptation for this client:** two or three versions written from the client's brand library and offer.

Reproducing the format, or even the look, is allowed (ADR-0060).

### 5. `social.landscape` → `CompetitorLandscape`

One T1 call over the posts' analyses, ER figures and breakdowns writes:

- what each competitor posts (pillars, formats, series, cadence, ER benchmarks);
- what works across the category, with the posts that show it;
- **the white space:** angles, formats or emotions nobody owns;
- three to five ways the client can stand apart.

Every point cites post ids, and findings that cite nothing are dropped and counted, as in research (ADR-0010).

### What uses it

- The alignment step (ADR-0062) and the creative directions read `CompetitorLandscape`; each direction must say how it stands apart.
- The planner may base a concept on a `ReelBreakdown`. A reel the client films becomes a concept whose frames are a **shot list** (`media: film`): the breakdown's scenes rewritten for the client, with on-screen text and voiceover lines. This works before video generation (Phase 5) and costs nothing to produce.

### Consequences

- Good, because planning starts from evidence of what performs in the category, not only from search and ads data.
- Good, because the source of posts is swappable, so moving from the scraper to Meta's API changes one adapter.
- Bad, because scraping Instagram with Playwright breaks Instagram's terms of use. Pages can block us or change layout without notice, and logged-out pages hide some metrics. We accept this for the prototype and keep volumes small.
- Bad, because business discovery needs the agency's own Instagram professional account linked to a Facebook Page, a Facebook app, and a user token with `instagram_basic`, `instagram_manage_insights` and `pages_read_engagement`. It only reads business and creator accounts, gives no shares or saves, and omits the video file for some reels, so video for analysis may still come from the public page.
- Neutral, analysis runs on the free tier first, so its cost is mostly rate limits rather than money.

### Confirmation

- Contract tests for each adapter against recorded pages and API responses (ADR-0025).
- Every `CompetitorPosts` metric has a `source`; ER is never computed from a `null`.
- `CompetitorLandscape` citations all resolve to stored posts.
- Spend per client-month for competitor analysis is shown in the console (ADR-0044).

## Pros and cons of the options

### `SocialSource` with Playwright now and the Meta API next (chosen)

- Good, because it starts from the prototype that already works and leaves room for the official route.
- Bad, because the prototype route is against Instagram's terms.

### Meta business discovery only

- Good, because it is official, free and stable, and includes views.
- Bad, because it needs the Facebook app and token set-up first, and misses personal accounts and some video files.

### A third-party analytics provider

- Good, because metrics would be more complete.
- Bad, because of monthly cost and the same terms questions one step removed (ADR-0010 requires legal review).

### Keep the tool outside

- Good, because nothing to build.
- Bad, because the results would not be typed artifacts, so planning could not cite them or keep them up to date.

## Challenges to the brief

The brief names research sources for search, ads and news, not organic social content. This ADR adds it on the content planner's and the owner's request.

## Revisit triggers

- Instagram blocks the scraper, or changes its pages so that a public page no longer shows counts.
- The agency's Facebook app and token are ready: make `meta_business_discovery` the default for metrics.
- Competitor analysis cost or latency exceeds research's budget (ADR-0010: p90 US$2.50, 8 minutes).
- Plans that use the landscape do not beat plans without it in blind comparisons.

## More information

- Meta's business discovery documentation, checked 2026-11-08: the request goes through the querying account's IG user, targets business or creator accounts, and the documented example requests `comments_count`, `like_count` and `view_count` (which mixes paid and organic views). Age-gated accounts return nothing. `media_url` is omitted for some videos with licensed audio and for reels whose owner turned off downloads. Rate limits and whether app review is needed for an app used only by its own team were not on the page; verify before building the adapter.
- The content planner's prototype: a Playwright scraper with ER, Gemini Flash analysis per post, and storyboards of the best reels.
- Extends ADR-0010; adds `handles` to ADR-0030's `CompetitorSet`.
