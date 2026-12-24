# Athena roadmap

The build order follows the brief and the ADRs: **BrandKit extraction → supplied-media compositing and PromptSpec compiler + critic loop (images) → gate UX, console and publishing files → research → video**, with a thin foundations phase first. Each phase exists to **prove** one risky thing, and ends on measurable exit criteria rather than a date. All quality metrics are measured on the golden eval set (ADR-0011) unless stated otherwise. Athena is an internal agency tool (ADR-0032): "pilot clients" means agency clients whose content the team produces with Athena. During Phases 0–2 the two team members share one staff login (ADR-0045); named accounts arrive before any client sees a link.

```mermaid
flowchart LR
    p0["Phase 0<br/>Foundations<br/>(DigitalOcean, sign-in)"] --> p1["Phase 1<br/>Brand library extraction"]
    p1 --> p2["Phase 2<br/>Supplied media + PromptSpec<br/>+ image gen + critic loop"]
    p2 --> p3["Phase 3<br/>Gates, planner, copy, console,<br/>assistant, publishing files, pilots"]
    p3 --> p3b["Phase 3b<br/>Always-on monthly content,<br/>languages, layout kits"]
    p3b --> p3c["Phase 3c<br/>Planning workspace +<br/>alignment step"]
    p3c --> p4["Phase 4<br/>Research, competitor social<br/>analysis + Meta publishing"]
    p4 --> p5["Phase 5<br/>Video"]
    p5 --> p6["Phase 6<br/>Feedback loop,<br/>(optional) productisation"]
```

## Where we are (checked 2026-12-24)

**Current phase: Phase 3. The software is built. Its exit criteria are still open.** Building went faster than the phase order expected. Most of the scope of Phases 0–3b is in `main`, and parts of Phases 4 and 5 started early. No phase has passed its exit criteria yet, because they need eval runs on the golden set and pilot clients. Athena stays on `athena-dev` only: the owner postponed `athena-prod` until the agency has paying clients (2026-11-08). The [ADR index](adr/README.md#index) shows how much of each decision is built.

Key: ✅ done · 🟡 started or mostly done · ⛔ blocked on someone outside the code · ⏸ postponed by the owner · ⏳ waiting on work still to do · ⬜ not started

| Phase | Code in `main` | Exit criteria |
|---|---|---|
| 0 Foundations | ✅ Done (trace storage ⏸ postponed, ADR-0021) | 🟡 Golden set of ten sites and five brief cases (PDF, PowerPoint, Word, email) labelled; evals run on demand (`--spend` or the manual `evals` workflow), never in CI (ADR-0076); `brief_extract` 5 of 5 on 2026-11-08 |
| 1 Brand library and brief intake | ✅ Done, including named accounts with optional Google sign-in (ADR-0080) | 🟡 Measured 2026-11-08 on the golden set (brand.interpret 1.3 with logo colours, OpenAI fallback, about US$1.30 a run, on demand only): 2 of 10 sites pass every check. Logo, tone quotes, cost and time 10/10; fonts 8/10; main colour 6/10 and second colour 6/10 within ΔE 5 (up from 5/10 each) |
| 2 Supplied media, generation, critic, carousels | ✅ Done | ⏳ Not measured: needs eval runs on the golden set and a labelled QA set |
| 3 Gates, planner, copy, console, assistant, publishing files | ✅ Done, including the client review link (ADR-0042), which an admin switches on in Settings; `athena-prod` ⏸ postponed until paying clients (ADR-0051) | ⏳ Not measured: no pilot client has run yet |
| 3b Always-on, languages, layout kits | ✅ Done | ⏳ Not measured: needs two monthly cycles with pilot clients |
| 3c Planning workspace and alignment | 🟡 Started: the alignment step, a card for every step's output, edit forms for the alignment, directions, strategy and calendar, versions with compare and restore, regenerate a step (or only the strategy or calendar) or one post's captions. No "this step only" for research or posts yet | ⬜ Not yet |
| 4 Research, competitor social analysis and Meta publishing | 🟡 Started: research before the directions; competitors' Instagram through Meta (an agency research account or the client's connection) or posts entered by hand, engagement by views for reels, their websites and products, suggested competitors, their top posts studied and a landscape with the white space, whose findings staff choose per plan; Meta Graph "Publish now" and "Schedule", sent at their time by the worker (waits on Meta app review). No reel breakdowns or ad-library adapters yet (Singapore ads are linked to Meta's Ad Library website) | ⬜ Not yet |
| 5 Video | 🟡 Started: short videos from finished pictures, as async jobs with a reconciler. No multi-shot reels yet | ⬜ Not yet |
| 6 Feedback loop, productisation | ⬜ Not started | ⬜ Not yet |

⚠️ **Next, to close Phases 0–3:**

1. ⏳ Run the eval suites on the golden set (10 sites chosen by the owner on 2026-11-08), starting with `brand_interpret`.
2. ✅ Row-level security (ADR-0019), added 2026-11-08.
3. ⏸ `athena-prod` (ADR-0051): postponed by the owner until the agency has paying clients; the build and the brand evals stay on `athena-dev`.
4. ⏳ Run the first pilot clients (paying clients of the agency, on `athena-prod` once it exists).

**Next to build (owner's request, 2026-11-08):** Phase 3c, the planning workspace and the alignment step, then competitor social analysis from Phase 4 (ADR-0061, starting with the Playwright prototype).

Update this section when a phase passes its exit criteria.

---

## Phase 0 — Foundations

> **Status:** ✅ Code done (⏸ storing traces is postponed by the owner: the export is built and off, ADR-0021) · ⏳ exit criteria wait on the first eval run on the golden set

**Proves:** the artifact + state-machine backbone works and is resumable on the DigitalOcean deployment. We can measure quality and cost from day one.

Scope:
- Monorepo layout (CLAUDE.md), Python core package, CI (lint, types, tests, schema codegen check). The `ci` job for docs and the prototype already runs on every pull request; the Python and TypeScript lanes join it with the code.
- `schemas/` with first artifact models; artifact/provenance/blob storage on Spaces (ADR-0005, ADR-0051).
- Orchestrator: run/work_item/step_run tables, transition table, Procrastinate adapter, reaper (ADR-0002). Built on 2026-11-07 in `services/core/athena/orchestration`, with the usage ledger and the chaos test; the deploy half of the chaos criterion (a real `backend` redeploy) is checked once the lean layout is live.
- `athena.llm` gateway with structured output, metering hook and tracing to Grafana Cloud (ADR-0006, ADR-0020, ADR-0021). On 2026-11-08 the owner postponed storing traces (Grafana Cloud's free trial lasts 14 days): the OpenTelemetry export stays built and off. The gateway, routing table and metering hook were built on 2026-11-07; real provider adapters and tracing arrive with the API keys in Phase 1.
- Prompt registry sync and eval harness skeleton (ADR-0011). The registry, its CI version check and the deploy-time sync were built on 2026-11-07; the eval harness follows with the golden set.
- Golden set v1: 10 SME sites selected, crawled and frozen; 3 goals each; 10 supplied photos per brand (ADR-0037).
- **App Platform `athena-dev`** (ADR-0051, ADR-0052): created on 2026-11-07 with the clickable prototype as a free static site. Phase 0 adds the lean development layout to `infra/do/app.dev.yaml`, about $25 a month: `web` as a static export, one 1 GiB `backend` service running the API, all workers and the egress proxy, a `migrate` pre-deploy job, an App Platform dev database and a private Spaces bucket. Firecrawl crawls in development. Terraform for Spaces and DNS. Docker Compose for local development. Crawler egress proxy with SSRF test suite (ADR-0023).
- **Staff sign-in**: first a shared account (ADR-0045), replaced on 2026-12-24 by named accounts (ADR-0080): per-person argon2id passwords, a first-run setup screen, invite and reset links, server-side sessions and rate limiting.
- Provider accounts and access (ADR-0047, ADR-0028, ADR-0032): a Higgsfield API organisation per environment (USD balance, no model-training opt-out needed under [ADR-0059](adr/0059-free-tiers-first-and-provider-training-allowed.md) and [ADR-0077](adr/0077-no-provider-training-control.md), separate keys for `dev` and `prod`); a Google AI Studio key for Nano Banana Pro, and a free-tier Google AI Studio key for analysis (ADR-0059); the OpenAI API key. Apply to OpenAI's "Sign in with ChatGPT" plan-usage partner programme. Ask Higgsfield in writing whether a hosted app may act on clients' accounts through MCP (its Developer Terms make the account holder responsible; written confirmation is still sought before the connection leaves its feature flag).

Exit criteria:
- A two-step fixture pipeline survives random worker kills and a redeploy of the `backend` container (chaos test) with zero duplicate metered calls.
- Golden set frozen and reproducible: re-running a fixture step on it gives identical inputs.
- SSRF suite passes, the CI schema codegen check is enforced, and no secret appears in any image layer.
- Only authenticated sessions reach the API; the deploy is reachable over HTTPS only.
- Runbook checklist done: retention header sent, one key per environment. (No Higgsfield training opt-out is needed: ADR-0077 removed the training control.)

## Phase 1 — Brand library extraction

> **Status:** ✅ Code done · ⏳ exit criteria wait on the first eval run on the golden set

> **Amended 2026-11-07 (ADR-0054).** Phase 1 also builds **brief intake**: a campaign from the client's brief, with PDF, PowerPoint, Word and email attachments parsed in the sandboxed worker, `brief.extract` with quoted sources and open questions, and the confirmed `Brief`. **Named Google sign-in for staff** moves here from before Phase 3, so client share links can open early. Phase 3 adds client feedback from any channel, counted revision rounds, re-planning after approval, the assistant's attachments and tools for every workflow action, and the "Edit with AI" conversation on assets.

**Proves:** from just a URL (plus uploads) we can produce a brand library (BrandKit, CompanyProfile, OfferingKits, media library) accurate enough to build on (ADR-0009, ADR-0030, ADR-0037). This is the foundation every asset inherits.

Scope: `ingest.crawl`, `brand.measure`, `brand.interpret`, `offering.extract` (products and services), the workspace brand library with "refresh from website" diffs, uploads override, missing-asset handling, verbatim-quote and candidate-only validators, **media library uploads with rights attestation and people-consent flags**, minimal internal UI or CLI to inspect results.

Exit criteria (golden set, hand-labelled references):
- Primary + secondary brand colours within ΔE2000 ≤ 5 of labels on ≥ 8/10 sites.
- Correct logo file selected on ≥ 9/10 sites. The rest are correctly flagged `logo_missing`/low-res.
- Heading/body font family correct, or the correct substitute class, on ≥ 8/10.
- 100 % of tone-of-voice quotes verbatim. 0 CompanyProfile claim-facts without evidence.
- Human rating of tone + visual DNA ≥ 4/5 on ≥ 8/10 sites.
- Cost ≤ US$0.50 and latency p95 ≤ 3 min per brand. Firecrawl fallback rate recorded.

## Phase 2 — Supplied media, PromptSpec compiler, image generation and critic loop (images only)

> **Status:** ✅ Code done · ⏳ exit criteria wait on eval runs on the golden set and the labelled QA set

**Proves:** we can turn a concept into on-brand posts reliably, first from the client's own photos and then from generation, and the critic agrees with humans (ADR-0037, ADR-0012, ADR-0013, ADR-0014, ADR-0047, ADR-0048, ADR-0038).

Scope, in order:
1. **Supplied-media path first** (ADR-0037): `media.prepare`, the layout compositor with the **base layout library** of 8–12 template families (ADR-0040), reduced QA, aspect-ratio derivation of supplied plates. Hand-authored fixture Concepts per golden-set brand (no planner yet).
2. **Generation path**: `spec.compile` with mechanical brand and product injection. Renderers for GPT Image (OpenAI direct), Nano Banana Pro (Gemini API direct) and Higgsfield catalogue models (Marketing Studio Image, Qwen Image 3 edit), per ADR-0047. Open-source background removal and upscaling, added to the dev app as a media worker or a larger `backend` when this step needs them (ADR-0052); reframe and outpaint through edit calls. Spikes: which Marketing Studio presets and Ads Studio options the Higgsfield API exposes and at what price, and Ads Studio batches against Athena's own concept-to-spec path (ADR-0048). Routing table and cost ceilings. Critic checks 1–7. Fix loop ≤ 2. Labelled QA set of ≥ 300 assets.
3. **Carousel frames** (ADR-0038): frames on Concepts, `AssetSet`, continuity reference injection, `qa.continuity`, per-frame layouts.
4. **Named accounts** (ADR-0080, ADR-0052): each person signs in with their own email and password, or with Google (handled by the API) when they are already on the team; the shared account is retired.

Exit criteria:
- A supplied-media post goes from upload to `ready` in ≤ 5 min with zero generation spend; supplied-plate QA pass at attempt 0 ≥ 90 %.
- ≥ 70 % of generated concepts yield at least one QA-passing asset within 2 retries.
- Critic vs human pass/fail agreement ≥ 80 %. Blocker false-pass ≤ 2 %.
- Human "would use this ad" rating ≥ 3.5/5 on QA-passed assets. On-brand rating ≥ 4/5. "Looks designed" rating ≥ 4/5 on composited assets.
- Carousel "frames belong together" rating ≥ 4/5 on ≥ 70 % of golden-set carousels.
- Cost per generated concept (2 variants, retries, 4 ratios) ≤ US$2.50 at p90.
- Renderer snapshot tests, template snapshot tests and routing eval slices in CI.
- Nano Banana Pro vs Marketing Studio Image vs Qwen Image 3 edit evaluated on reference-heavy cases and the routing table settled; open-source cut-out and upscale acceptable on ≥ 90 % of 50 product photos.
- Higgsfield brand kit fetch benchmarked against the golden-set labels (ADR-0048), reported in `evals/reports/`.
- Named accounts in use and the shared account retired before Phase 3 starts (done 2026-12-24, ADR-0080).

## Phase 3 — Gates, planner, copy, console, assistant, publishing files and pilot clients

> **Status:** 🟡 **Current phase.** Code mostly done (`athena-prod` ⏸ postponed until paying clients); the client review link, gate reminders and the console's campaign gates are missing · ⏳ exit criteria wait on pilot clients

**Proves:** agency staff can go from a client brief to client-approved, scheduled posts for several clients without an engineer, and clients approve what they see (ADR-0015, ADR-0016, ADR-0018, ADR-0039, ADR-0042, ADR-0043, ADR-0044, ADR-0032–0036).

Scope: Next.js review board built with shadcn/ui, TanStack Query and Table and the shared `packages/api-client` (ADR-0049). Gate triage, the client review link, today's publishing list and photo uploads work at iPhone width; the client link is mobile first; a web app manifest lets staff add Athena to the home screen, with web push if ADR-0050 is accepted. Board views: brand library check, strategy pick, Gate 1 with calendar view and post copy per placement, Gate 2). **Internal review stage** before the client stage, with `admin` / `approver` / `producer` roles (ADR-0042). Strategy stage and content calendar in **campaign mode** (ADR-0029): `strategy.directions`, `strategy.brief`, `calendar.plan` with the Singapore `MomentsCalendar`. `plan.concepts` without research: it plans from CompanyProfile, BrandKit, media library, goals and the calendar only, choosing media source and template family per concept. `copy.humanise` with lint packs. `copy.post` in the new `writing_posts` state (ADR-0039). Copy edits via re-layout. Out-of-date marking with "Regenerate selected / all" (ADR-0031). Role-based provenance views (ADR-0033). **AI assistant** side panel with confirmation cards (ADR-0035). **Operations console** (ADR-0044): clients, schedule, spend, queue and settings views; `Budget` per client-month and per campaign with budget checks replacing reservations; monthly cost-per-client report. **`ScheduledPost` and the `manual_export` publisher** (ADR-0043): per-post ZIPs, calendar CSV/ICS, manual state ticks, "publishing today" list. Aspect-ratio derivation. Export packages. One workspace per client; RLS (ADR-0032). Agency provider accounts, plus optional per-client connected accounts (ADR-0028): OpenAI API key, Google AI Studio key, and Higgsfield via MCP behind a feature flag until Higgsfield confirms in writing; encrypted credential storage. Client reviewer links (named accounts required, ADR-0045). `athena-prod` app and database (ADR-0051). Run 3–5 pilot clients through Athena.

Exit criteria:
- ≥ 10 end-to-end runs for pilot clients without engineer intervention, across ≥ 3 clients managed from the console at the same time.
- One client's month planned, approved (internal and client stages), costed and scheduled end to end from the console; the cost-per-client report matches `usage_event` totals.
- Gate 1: ≥ 60 % of concepts approved, as-is or with minor edits. Copy edit rate ≤ 40 %; caption edit rate at Gate 2 ≤ 20 %.
- Gate 2: ≥ 80 % of runs export or schedule at least one post.
- Humanised copy preferred over raw copy in ≥ 70 % of blind pairwise comparisons.
- The three creative directions are judged distinct and on-brand in ≥ 80 % of golden-set cases.
- Cost estimate ≥ actual for ≥ 90 % of runs; no run exceeds its budget; budget false stops ≤ 10 %.
- Funding source never switches without a person choosing it (ledger audit).
- No client link ever shows an item without an internal approval (audit).
- The assistant's proposals are accepted ≥ 70 % of the time, and no write happens without confirmation (audit).
- Phone screens pass Playwright at an iPhone viewport, and axe reports no serious or critical accessibility violations.
- Gate actions recorded with stage and reason codes. Provenance join from an export back to its prompt versions works (ADR-0026).

## Phase 3b — Always-on monthly content, languages and layout kits

> **Status:** ✅ Code done · ⏳ exit criteria wait on two monthly cycles with pilot clients

**Proves:** the team can run clients' monthly social calendars through Athena, in the languages the slots need and in each client's own look, with far less effort per month (ADR-0029, ADR-0034, ADR-0040, ADR-0041, ADR-0043).

Scope: `always_on` mode. `ContentStrategy` with recurring series and cadence. Monthly scheduled runs with "your month is ready" notifications. Repetition control against previous months. Campaigns placed inside the always-on calendar. Monthly client budgets (ADR-0044). **Auto mode** with grace period and guardrails, internal stage only (ADR-0034, ADR-0042). **Per-client layout kits** with the kit editor's first version (ADR-0040). **Locales** `zh-SG`, `ms-SG`, `ta-SG` with reviewed lint packs, `copy.localise`, script-aware compositing (ADR-0041), used first for festive calendar slots. **`scheduler_csv` publisher** (Meta Business Suite bulk upload and common scheduler imports).

Exit criteria:
- ≥ 3 pilot clients complete two consecutive monthly cycles.
- A month's plan is reviewed and approved at Gate 1 in ≤ 30 minutes (median).
- Near-duplicate concepts reaching Gate 1 ≤ 5 %. No template family above 40 % of a client's monthly slots unless marked signature.
- Native-speaker rating ≥ 4/5 on ≥ 80 % of localised golden-set cases; zero added or missing claims after the back-check.
- ≥ 80 % of a month's posts leave Athena through a publisher adapter rather than ad-hoc downloads.

Phase 3b can swap order with Phase 4 if the team needs always-on content before research depth.

## Phase 3c — Planning workspace and alignment

> **Status:** 🟡 Started: the progress panel, a card for every step's output, the alignment step (ADR-0062, complete), edit forms for the alignment, directions, strategy and calendar, versions with compare and restore, regenerating a step with instructions or one post's captions, and retrying from the failed step are built · ⬜ "this step only" for research and posts not started

**Proves:** staff can see a plan step by step, and fix or redo any step without starting over or losing control of spend (ADR-0063), after agreeing with Athena on the brand, audience, emotion and message (ADR-0062).

Scope, in build order:
1. **Step rail and cards** (ADR-0063): every plan step in order with its state and its output in a readable form, at desktop and iPhone widths. Research angles with sources, directions, strategy fields, the calendar as a month view, posts and captions. Version list per step.
2. **Regenerate** a step with instructions, "this step only" or "this step and everything after it", with a cost estimate first; **retry from the failed step**; out-of-date marking of later steps (ADR-0031).
3. **Alignment step** (ADR-0062): `strategy.align` → `StrategyAlignment`, the `awaiting_alignment` soft gate, `emotion` and `message` on directions and the strategy, and the brief question "What should people feel?".
4. **Edit forms** per artifact: directions, strategy, calendar slots (move, add, remove), alignment; concepts and captions keep their Gate 1 editors. Compare and restore versions.
5. **Regenerate one item**: one direction, one slot theme, one post, one caption.
6. The assistant proposes edits and regenerates on any step (ADR-0035).

Exit criteria:
- On pilot plans, ≥ 80 % of the plans that needed a change were fixed by editing or regenerating a step rather than planning again from the start.
- No regenerate spend without a person's action (ledger audit). A rerun never starts while a step is running (test).
- Staff confirm or lightly edit the alignment in ≤ 2 minutes (median), and every direction names an emotion from it.
- Playwright and axe pass at desktop and iPhone widths for open, edit, regenerate with instructions and restore.

## Phase 4 — Research stage, competitor social analysis and Meta publishing

> **Status:** 🟡 Started early: research before the directions (with DataForSEO search demand, Google Singapore results and Google Trends, and the `athena-seo` MCP server), competitor handles and suggestions, their Instagram through Meta or entered by hand, with engagement by code (by views for reels), their websites and products, post analysis, the landscape and the findings each plan pins, and competitors per campaign as well as per client (ADR-0061 steps 1, 2, 3 and 5; ADR-0068; ADR-0071; ADR-0075), reel breakdowns that watch the video with its sound (`social.reel` 2.0, promoted 2026-11-14) and shot lists for reels the client films, and Meta Graph "Publish now" and "Schedule" are built · ⛔ Meta app review · ⬜ third-party ad-library provider not chosen

**Proves:** research and competitor social analysis make concepts measurably better, enough to justify their cost (ADR-0010, ADR-0061), and approved posts can be published directly to clients' Facebook Pages and Instagram accounts (ADR-0043).

Scope: `research.collect` (DataForSEO Labs/SERP/Trends/Business Data, news, web search). Ad-library adapters: a spike on Meta's API scope plus selection of a third-party provider with legal review, and the manual adapter. The bounded `research.explore` loop with MCP tools. `research.synthesize` with citation validation. Research shown on the board with clickable sources. The planner consumes ResearchBrief. **Competitor social content analysis** (ADR-0061): social handles in `CompetitorSet`; `social.collect` behind a `SocialSource` interface, with the `playwright_public` adapter first (the content planner's prototype, logged-out public pages, small volumes), then `meta_business_discovery` once the agency's Facebook app and token are set up, and `manual` entry; ER by followers and by views with its basis recorded; `social.post_analysis` per post and `social.reel_breakdown` for the top reels on the Gemini free tier first (ADR-0059); `social.landscape` with the white space and ways to stand apart; shot-list concepts for reels the client films. Competitor creatives may be references and may be reproduced, with a similarity note at the gates (ADR-0060). **`meta_graph` publisher**: per-client Page and Instagram connections with minimum publishing scopes, Meta app review, container publishing for single images, carousels, reels and stories, scheduled publishing, token health in the console, `asset_external_ref` written on publish.

Exit criteria:
- 0 unsupported claims after validation. 100 % of citations resolve to stored sources.
- Concepts planned with research beat concepts planned without it in ≥ 60 % of blind pairwise judgements, by humans on the golden set and on pilot clients.
- Research cost p90 ≤ US$2.50. Latency p90 ≤ 8 min. Loop bound-hit rate tracked.
- Competitor analysis: ≥ 90 % of public competitor profiles read; every ER states its basis and none uses a missing metric; every landscape citation resolves to a stored post; plans that use the landscape beat plans without it in ≥ 60 % of blind pairwise judgements by the team.
- 100 consecutive staging publishes with no post published without a confirmation record and no duplicate publishes; token expiry surfaced in the console before it blocks a scheduled post.

## Phase 5 — Video

> **Status:** 🟡 Started early: short videos from finished pictures are built · ✅ async jobs with a per-minute reconciler · ⬜ multi-shot reels and the media worker not started

**Proves:** image-first video is on-brand and economically viable (ADR-0008), including multi-shot reels (ADR-0038).

Scope: `VideoProvider` with the Higgsfield API adapter (catalogue video models, signed webhooks). The dev app gains a media worker for ffmpeg here (ADR-0052). Routing for drafts and finals. Webhook endpoint plus reconciler. Frame-sampled video QA. ffmpeg shot concatenation and overlay compositing. Gate 2 draft → final flow with budget checks. Higgsfield MCP transport for connected accounts (polling via the reconciler). Supplied clips as plates (ADR-0037). Marketing Studio video presets through MCP are evaluated as an experimental route (ADR-0048). No second video vendor for now (ADR-0047).

Exit criteria:
- 100 consecutive staging jobs with no lost or double-charged jobs (webhook-lost scenarios included).
- Draft p95 ≤ 5 min end to end. Draft cost ≤ US$0.60 per 5 s clip.
- ≥ 60 % of approved drafts lead to a final that passes QA first time.
- Human on-brand rating for finals ≥ 4/5; multi-shot reels rated coherent ≥ 4/5.

## Phase 6 — Feedback loop, more channels, and (optional) productisation

> **Status:** ⬜ Not started

**Proves:** learning compounds across the agency's clients. If productisation is decided (ADR-0032), Athena can also be sold outside the agency (ADR-0017, ADR-0018, ADR-0026).

Scope (⏸ postponed by the owner on 2026-11-08; the responsive web app is used for now): native iPhone app (ADR-0050 stage 2), or earlier if its trigger is met: Expo, React Native Reusables, the shared api-client and tokens, native push and Custom Apps distribution. Performance ingestion through the Meta connections (read scopes) and CSV. Prompt library of PatternCards (new ADR). Further publishers (LinkedIn, TikTok, Google Business Profile; new ADR each). Only if productisation is decided: public `/v1` API with webhooks, external MCP access, a price layer on top of `usage_event` and `Budget`, self-serve onboarding (new ADR), and "Sign in with ChatGPT" if OpenAI has approved Athena. Penetration test. Move heavy workers to a Droplet or GPU host if App Platform limits bite (ADR-0051).

Exit criteria:
- Performance data connected for ≥ 10 client workspaces.
- A library-augmented planner beats the baseline on approval rate in an A/B test.

---

## Cross-phase guardrails

- Each phase starts by re-reading the revisit triggers of the ADRs it touches.
- Each phase ends with an eval report and a cost report committed under `evals/reports/`.
- Any divergence from an ADR found while building needs a new ADR before it merges.
- Nothing is published or sent to a client without a person (ADR-0034, ADR-0042, ADR-0043); no spend-heavy step runs without a budget check (ADR-0044).
