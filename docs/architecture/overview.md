# Athena architecture overview

This page is the map. The decisions behind it are in the [ADRs](../adr/README.md); each section links to the ones that matter.

**In one paragraph:** Athena is an **artifact-centric pipeline** (ADR-0001). A deterministic, Postgres-backed state machine (ADR-0002) runs stateless steps. Each step reads typed, immutable, provenance-tracked artifacts and writes new ones (ADR-0005). Most steps are a single typed LLM call or plain code (ADR-0003). Only three loops exist: bounded research (ADR-0010), generate→QA→fix (ADR-0014) and the AI assistant (ADR-0035). Athena is an internal agency tool: staff produce content for clients, and clients review through signed links (ADR-0032), after an internal review stage has cleared the work (ADR-0042). Long-lived brand knowledge sits in a per-client brand library (ADR-0030), including the client's own photos and clips (ADR-0037) and what the client's competitors post and how it performs (ADR-0061) and a layout kit of designer-authored templates (ADR-0040). Human checkpoints sit in a planning workspace where every step can be reviewed, edited and regenerated (ADR-0016, ADR-0029, ADR-0063): an optional brand library check, an alignment on brand, audience, emotion and message (ADR-0062), a strategy pick, Gate 1 and Gate 2, with an optional auto mode (ADR-0034). Post copy is written before Gate 1 and approved with the concept (ADR-0039). An AI assistant works alongside the board through the same API (ADR-0035). Athena supports one-off campaigns and always-on monthly content calendars (ADR-0029), single images and videos as well as carousels, story sequences and multi-shot reels (ADR-0038), in English first and in Chinese, Malay and Tamil where a placement asks for it (ADR-0041). Gate 1 comes before any generation spend; Gate 2 comes before export, publishing and video finals. Plates come from the client's supplied media or from generation through structured PromptSpecs and per-model renderers (ADR-0012); images from OpenAI and Google Gemini (Nano Banana Pro) directly and from Higgsfield's API catalogue, video from Higgsfield's API (ADR-0047); Higgsfield's Marketing Studio and Ads Studio are a bounded preset route, never the brand or planning system (ADR-0048). Generation runs on the agency's provider accounts, or on a client's own connected accounts (ADR-0028). Text and logos are composited, not generated (ADR-0013). Approved posts become `ScheduledPost`s and are published through phased adapters, always by a person (ADR-0043). Staff run all clients from an operations console with USD budgets and spend tracking (ADR-0044), sign in with one shared account during the development stage (ADR-0045), and the whole system runs on DigitalOcean App Platform in Singapore (ADR-0051).

## 1. System context

```mermaid
flowchart LR
    agency["Agency staff, browser and phone<br/>(board + console + AI assistant)<br/>named accounts, Google optional (ADR-0080)"]
    client["Client reviewer<br/>(signed link, mobile first,<br/>after internal review)"]
    byo["Per-client connected accounts (optional)<br/>OpenAI key · Google AI Studio key · Higgsfield (MCP OAuth)<br/>ADR-0028"]

    athena(["<b>Athena</b><br/>campaign and always-on<br/>content workflow"])

    subgraph llm["LLM providers"]
        anthropic["Anthropic"]
        google_llm["Google Gemini"]
        openai_llm["OpenAI"]
    end
    subgraph gen["Generation providers (ADR-0047)"]
        gptimg["OpenAI GPT Image<br/>(direct)"]
        gemini["Google Gemini<br/>Nano Banana Pro (direct)"]
        higgs["Higgsfield API<br/>image catalogue · Marketing Studio Image ·<br/>Ads Studio · all video"]
        higgsmcp["Higgsfield MCP<br/>each person's own account (ADR-0074)"]
    end
    subgraph data["Data providers"]
        d4s["DataForSEO<br/>Labs · SERP · Trends · Business Data"]
        adlib["Ad libraries<br/>Meta · Google Ads Transparency"]
        search["Web / news search"]
        firecrawl["Firecrawl (fallback crawler)"]
        sites["Client & competitor websites"]
    end
    subgraph publish["Publishing targets (ADR-0043)"]
        metagraph["Meta Graph API<br/>Facebook Pages · Instagram"]
        schedulers["Scheduler imports<br/>Business Suite · Buffer · Later"]
    end
    subgraph platform["Platform services"]
        email["Email (reminders, digests)"]
        grafana["Grafana Cloud (traces)"]
    end

    agency -->|briefs, uploads, reviews, chat, budgets| athena
    client -->|approve / comment| athena
    athena --> llm
    athena --> gen
    byo -.->|funds generation when connected| gen
    athena --> data
    athena -->|a person presses Publish| publish
    athena --> platform
```

**Diagram summary:** Agency staff and client reviewers use Athena, which calls LLM, generation, and data providers, publishes only when a person presses Publish, and uses email and Grafana as platform services. Per-client connected accounts can fund generation when connected.

## 2. Containers

```mermaid
flowchart TB
    user["Browser or phone"] -->|HTTPS| router

    subgraph do["DigitalOcean, Singapore (ADR-0051)"]
        subgraph app["App Platform app · athena-dev, later athena-prod"]
            router["<b>App Platform router</b><br/>managed TLS and routes"]
            web["<b>web</b><br/>Next.js + shadcn/ui review board +<br/>operations console (ADR-0044, ADR-0049)<br/>(TypeScript, ADR-0018)"]
            api["<b>api</b><br/>FastAPI core API<br/>domain logic, auth + sessions (ADR-0045),<br/>SSE, AI assistant (ADR-0035)<br/>(Python, ADR-0004/0018)"]
            subgraph workers["Pipeline workers (Procrastinate, ADR-0002)"]
                wdef["<b>worker-default</b><br/>LLM steps, research loop,<br/>orchestrator transitions, publishers"]
                wbrowser["<b>worker-browser</b><br/>Crawl4AI crawler,<br/>HTML/CSS compositor (layout kits)"]
                wmedia["<b>worker-media</b><br/>media prepare, cut-out, upscale,<br/>image analysis, OCR, ffmpeg, QA checks"]
            end
            mcp["<b>MCP servers</b><br/>athena-seo · -web · -adlib<br/>-image · -video (ADR-0017)"]
            egress["<b>egress-proxy</b><br/>internal-only service,<br/>SSRF filter (ADR-0023)"]
            migrate["<b>migrate</b><br/>pre-deploy job (Alembic)"]
            proto["<b>prototype</b><br/>static site until web ships"]
        end
        pg[("<b>Managed PostgreSQL</b><br/>artifacts · provenance · run state<br/>queue · usage · budgets · sessions")]
        spaces[("<b>Spaces</b><br/>content-addressed blobs<br/>per tenant (ADR-0005)")]
    end
    gh["GitHub repository<br/>tests in GitHub Actions"] -->|deploy on push, app spec in infra/do| app
    secrets["App Platform SECRET variables<br/>(encrypted, never in the repo)"] -.-> app

    router --> web
    router --> api
    router --> proto
    web -->|generated TS client| api
    api --> pg
    api --> spaces
    wdef --> pg
    wbrowser --> pg
    wmedia --> pg
    wdef --> spaces
    wbrowser --> spaces
    wmedia --> spaces
    wbrowser --> egress --> internet["Websites / Firecrawl"]
    wdef -->|in-process libs| providers["LLM · image · video · data providers · Meta Graph"]
    wdef -->|MCP client, research loop only| mcp
    mcp --> providers
    api -.->|OTel| grafana["Grafana Cloud (ADR-0021)"]
    providers -.->|video webhooks| api
```

**Diagram summary:** A browser or phone reaches the App Platform router over HTTPS, which routes to the web app, the API, or the prototype site, and the web app uses the API through a generated TypeScript client. The API and the default, browser, and media workers use managed PostgreSQL and Spaces, crawling leaves through the egress proxy, provider and MCP calls run from the default worker, and GitHub deploys the app with secrets held outside the repository.

Key rules visible in the diagram:

- Only `api` and the workers touch Postgres; `web` is a client of the API (ADR-0018) and reaches it only through the shared `packages/api-client`, which a future iPhone app reuses (ADR-0049, ADR-0050).
- Deterministic steps call provider libraries in-process; only LLM-driven tool use (the research loop) and external runtimes go through MCP (ADR-0017).
- All crawling egress passes through the SSRF-filtering proxy (ADR-0023).
- Everything runs as components of one App Platform app per environment, defined by the spec in `infra/do/`. Docker Compose is used only for local development (ADR-0051).
- The diagram shows the production layout. During development the layout is leaner, about $25 a month (ADR-0052): the web app is a free static site, and one 1 GiB `backend` container runs the API, all workers and the egress proxy, with an App Platform dev database. Heavy media tools are added when a phase needs them.

## 3. Pipeline state machine

Two levels: a **run** (campaign level) and **work items** (one per approved concept frame per ratio). See ADR-0002.

### Run states

```mermaid
stateDiagram-v2
    [*] --> ingesting: Brief submitted
    ingesting --> extracting_brand: CrawlSnapshot ready
    extracting_brand --> brandkit_check: BrandKit + CompanyProfile ready
    brandkit_check --> researching: confirmed / auto-pass
    researching --> analysing_competitors: ResearchBrief ready, competitors asked for
    researching --> aligning: ResearchBrief ready
    analysing_competitors --> aligning: CompetitorLandscape ready
    aligning --> awaiting_alignment: StrategyAlignment drafted
    awaiting_alignment --> directing: alignment confirmed / edited
    directing --> awaiting_strategy_pick: 3 CreativeDirections ready
    awaiting_strategy_pick --> strategising: direction picked / blended / edited
    strategising --> calendaring: Campaign- or ContentStrategy ready
    calendaring --> planning: ContentCalendar ready
    planning --> humanising: Concepts (with frames) fill calendar slots
    humanising --> writing_posts: copy linted, rewritten, claims checked
    writing_posts --> awaiting_gate_1: PostCopy per placement and locale ready

    awaiting_gate_1 --> producing: ≥1 concept approved (internal, then client if required) & within budget
    awaiting_gate_1 --> planning: request changes (replacement concepts)
    producing --> assembling: all approved work items ready or needs_attention
    assembling --> awaiting_gate_2: one AssetSet per post, ratio and language, with the set checks
    awaiting_gate_2 --> producing: edits / more variants / aspect ratios / video final
    awaiting_gate_2 --> exporting: export or scheduling requested
    exporting --> completed: ExportPackage ready / ScheduledPosts ready
    completed --> awaiting_gate_2: reopen for more exports

    ingesting --> failed
    extracting_brand --> failed
    researching --> aligning: research degraded (bounds hit / no data)
    awaiting_strategy_pick --> archived: idle 30 days
    awaiting_gate_1 --> archived: idle 30 days
    awaiting_gate_2 --> archived: idle 30 days
    archived --> awaiting_gate_1: resumed
    archived --> awaiting_gate_2: resumed
    failed --> [*]
    completed --> [*]
```

**Diagram summary:** A run starts by ingesting a brief and extracting the brand, then moves through research, competitor analysis, alignment, direction, strategy, calendaring, planning, humanising, and writing posts to Gate 1. Approved concepts go to producing and assembling, Gate 2 can send work back for edits or on to exporting and completion, early failures end as failed, and idle gate waits can be archived and resumed.

`brandkit_check` and `awaiting_alignment` are soft gates (ADR-0016, ADR-0062). Staff can regenerate a planning step while the plan waits at a gate or after it failed: a new run starts at that step on a `rerun_<step>` event from `created`, with the earlier steps' outputs copied in, and runs forward to the next stop (ADR-0063). `awaiting_strategy_pick` is the strategy pick (ADR-0029). `writing_posts` writes captions per placement and locale (ADR-0039, ADR-0041). Each gate has an `internal` stage and, if the workspace asks for it, a `client` stage (ADR-0042). Any state can move to `cancelled` (omitted for clarity). Every transition into `producing` passes a budget check (ADR-0044).

**Planning from a brief (built 2026-11-07).** Until research arrives (Phase 4), a briefed campaign enters this machine from `created` on `plan` into `aligning` (`strategy.align`, then the `awaiting_alignment` soft gate, ADR-0062) and then `directing`, using the client's confirmed brand library; the brief version is pinned in a `PlanRequest` artifact. Directions are one T1 call per creative lens plus one pick call; the calendar's slots come from code (dates, channels, cadence and the Singapore moments in `config/moments/sg.yaml`) with one T2 call for themes; captions are linted against `config/lint/en.yaml` with at most one rewrite.

**Planning modes (ADR-0029).** A `campaign` runs once over its dates. An `always_on` campaign starts a new run every month, 10 days before the month begins. It enters at `researching` with a light refresh and skips the strategy pick unless the quarterly refresh or the user asks for a new direction (`researching → calendaring`).

### Work item states (per concept frame per ratio, images)

```mermaid
stateDiagram-v2
    [*] --> compiling: concept approved at Gate 1
    [*] --> waiting: a later carousel frame with a generated plate
    waiting --> compiling: frame 1 settled, its plate is the continuity reference (ADR-0038)
    compiling --> generating: generated plate — PromptSpecs ready, routed (ADR-0047/0012)
    compiling --> preparing: supplied plate — client photo or clip (ADR-0037)
    preparing --> qa: cropped, reframed, composited (no generation spend)
    generating --> qa: plate generated + layers composited
    qa --> ready: QAReport pass
    qa --> fixing: QAReport fail & attempts < 2 (generated plates only)
    fixing --> generating: spec patch / edit call / provider switch
    qa --> needs_attention: fail & attempts = 2, or supplied plate fails
    qa --> blocked: safety
    ready --> deriving: aspect-ratio variants requested
    deriving --> qa
    ready --> [*]
    needs_attention --> [*]
    blocked --> [*]
```

**Diagram summary:** An asset work item compiles its prompt and constraints, then either prepares a supplied plate or generates one before QA. A QA pass moves it to ready, a failure on a generated plate can go through fixing and regeneration while attempts remain, and repeated failure or a supplied plate failure moves it to needs attention, while a safety failure blocks it and ready assets can derive aspect ratio variants through QA again.

A multi-frame concept (carousel, story sequence, reel) has one work item per frame; its `AssetSet` is complete when every frame is terminal, and `qa.continuity` checks the frames together (ADR-0038). Generated frames after the first wait in `waiting` until frame 1 settles, then take its plate as a `continuity` reference and its style, light and mood. `qa` runs the deterministic checks first and the vision critic (a V-tier model from another family than the generator) only when they pass. Posts made outside a campaign use the `post_set` run: `producing` → `assembling` (`set.assemble` writes one `AssetSet` per ratio with the set checks) → `review` → `approved`. An unsupported claim is a copy defect and is fixed through the copy path, not by failing the asset (ADR-0014).

### Video work item (image-first, ADR-0008)

```mermaid
stateDiagram-v2
    [*] --> keyframe: approved image asset chosen (one per shot for reels)
    keyframe --> draft_submitted: draft model job submitted
    draft_submitted --> draft_qa: webhook or reconciler
    draft_qa --> awaiting_gate_2: pass (or retry once)
    awaiting_gate_2 --> final_submitted: user approves draft (within budget)
    final_submitted --> final_qa: webhook or reconciler
    final_qa --> overlay: pass
    final_qa --> needs_attention: fail
    overlay --> ready: shots concatenated, text / logo / end card composited (ffmpeg)
    ready --> [*]
```

**Diagram summary:** A video work item starts from an approved image asset as a keyframe, submits a draft model job, and moves through draft QA to awaiting Gate 2 approval. After approval it submits the final job, passes final QA, adds overlays and concatenation, and reaches ready, while a final QA failure moves it to needs attention.

### Scheduled post (ADR-0043)

```mermaid
stateDiagram-v2
    [*] --> planned: calendar slot exists
    planned --> ready: Gate 2 approved, PostCopy pinned
    ready --> scheduled: a person presses Schedule / Publish (any adapter)
    scheduled --> published: adapter confirms, or staff tick for file adapters
    scheduled --> failed: adapter error / token expired
    failed --> scheduled: retry
    ready --> needs_republish: asset or caption changed after scheduling
    needs_republish --> scheduled: a person confirms
    scheduled --> cancelled
    published --> [*]
```

**Diagram summary:** A scheduled post starts as planned when a calendar slot exists, becomes ready after Gate 2 approval with its copy pinned, and is scheduled when a person presses Schedule or Publish. It then moves to published when the adapter confirms, or to failed on an adapter error or expired token, from where it can be retried, while changes after scheduling move it to needs republish and a scheduled post can be cancelled.

### Brand library build (ADR-0009, ADR-0030)

Once per client, and again on "Refresh from the website". Machine `brand_library` in `athena/orchestration/definitions.py`; steps in `athena/steps/brand_library.py`. Confirming writes new versions of the BrandKit, CompanyProfile and OfferingKits and moves the client's `brand_library` pointers.

```mermaid
stateDiagram-v2
    [*] --> crawling: staff press Build (budget checked)
    crawling --> measuring: CrawlSnapshot (Firecrawl, or the basic crawler)
    measuring --> analysing_social: BrandMeasurements (no LLM)
    analysing_social --> interpreting: SocialProfiles (public pages via Firecrawl, V-tier reads the posts)
    interpreting --> awaiting_review: BrandKit, CompanyProfile, OfferingKits drafted
    awaiting_review --> confirmed: staff confirm, with edits
    crawling --> failed
    measuring --> failed
    analysing_social --> failed
    interpreting --> failed
    awaiting_review --> cancelled: a new build replaces it
    confirmed --> [*]
```

**Diagram summary:** A brand library build moves from crawling to measuring, analysing social profiles, interpreting the results, and awaiting review before staff confirm it. Any of the crawling, measuring, analysing, or interpreting steps can fail, an awaiting review build can be cancelled when a new build replaces it, and confirmed is the end state.

## 4. Artifact lineage

Every arrow is an `artifact_input` edge. Every node carries provenance (ADR-0005). Human-produced versions (edits, decisions) are artifacts too.

```mermaid
flowchart TD
    subgraph library["Brand library (per client, long-lived — ADR-0030)"]
        libkit["BrandKit · CompanyProfile"]
        offering["OfferingKit × n<br/><i>products / services, photos</i>"]
        media["Media library<br/><i>venue, people, lifestyle photos & clips<br/>with rights attestations (ADR-0037)</i>"]
        layout["LayoutKit<br/><i>template families (ADR-0040)</i>"]
        libmore["Audience · CompetitorSet · ClaimsRegister ·<br/>ReferenceBoard · ChannelProfile (locales) · ContentStrategy"]
    end
    brief["Brief<br/><i>goals, dates, offering + audience refs</i>"]
    crawl["CrawlSnapshot<br/><i>HTML, markdown, screenshots, computed styles</i>"]
    profile["CompanyProfile<br/><i>facts with evidence</i>"]
    kit["BrandKit<br/><i>palette, fonts, logos, tone + quotes,<br/>visual DNA, do/don't</i>"]
    sources["Source × n<br/><i>DataForSEO, ad libraries, news, web</i>"]
    research["ResearchBrief<br/><i>cited claims, 8–12 angles</i>"]
    cposts["CompetitorPosts · PostAnalysis × n<br/><i>metrics with source, ER and its basis (ADR-0061)</i>"]
    reels["ReelBreakdown × k<br/><i>hook, shots, text, voiceover, scenes, CTA, style</i>"]
    landscape["CompetitorLandscape<br/><i>what works, white space, ways to stand apart</i>"]
    align["StrategyAlignment<br/><i>brand, audience, emotion, message (ADR-0062)</i>"]
    directions["CreativeDirections<br/><i>3 big ideas, tone, visual direction</i>"]
    gs["GateDecision (strategy pick)"]
    strategy["CampaignStrategy / ContentStrategy<br/><i>audience, key message, channels, KPIs</i>"]
    moments["MomentsCalendar<br/><i>reference data per market</i>"]
    calendar["ContentCalendar<br/><i>dated slots per channel</i>"]
    plan["CampaignPlan<br/><i>pillars, channel mix</i>"]
    concept["Concept × N<br/><i>hook, angle, format, frames, channel,<br/>ratios, CTA, media source, template family,<br/>locales, humanised copy</i>"]
    postcopy["PostCopy × placement × locale<br/><i>caption, hashtags, alt text, UTM</i>"]
    g1["GateDecision (Gate 1)<br/><i>stage: internal | client</i>"]
    spec["PromptSpec × frame × ratio<br/><i>+ BrandConstraints (mechanical),<br/>continuity ref for frames 2…n</i>"]
    asset["Asset (attempt k)<br/><i>plate (generated | uploaded | derived)<br/>+ layer manifest + final raster</i>"]
    assetset["AssetSet<br/><i>ordered frames per ratio (ADR-0038)</i>"]
    qa["QAReport<br/><i>scores, typed defects, continuity</i>"]
    g2["GateDecision (Gate 2)<br/><i>stage: internal | client</i>"]
    quote["Quote<br/><i>estimate approved at a gate</i>"]
    video["Asset (video)<br/><i>keyframes → draft → final</i>"]
    export["ExportPackage<br/><i>asset sets × ratios, copy sheet,<br/>provenance sheet, calendar CSV/ICS</i>"]
    sched["ScheduledPost × slot × channel<br/><i>state, publisher, external ref (ADR-0043)</i>"]

    brief --> crawl
    brief --> profile
    crawl --> profile
    crawl --> kit
    brief --> kit
    profile --> sources
    kit --> sources
    sources --> research
    profile --> research
    libmore -. competitor handles .-> cposts
    cposts --> reels
    cposts --> landscape
    reels --> landscape
    research --> align
    landscape --> align
    align --> directions
    landscape --> directions
    reels -. adapt / shot list .-> concept
    research --> directions
    kit --> directions
    directions --> gs
    gs --> strategy
    research --> strategy
    strategy --> calendar
    moments --> calendar
    calendar --> plan
    strategy --> plan
    plan --> concept
    calendar --> concept
    research --> concept
    concept --> postcopy
    concept --> g1
    postcopy --> g1
    g1 --> spec
    concept --> spec
    kit --> spec
    spec --> asset
    media -. supplied plate .-> asset
    layout -. template family .-> asset
    asset --> assetset
    asset --> qa
    assetset --> qa
    qa -->|fix: patched spec| spec
    assetset --> g2
    qa --> g2
    g2 --> video
    assetset --> video
    g2 --> export
    assetset --> export
    video --> export
    postcopy --> export
    g2 --> sched
    assetset --> sched
    postcopy --> sched
    quote --> g1
    kit -. versions saved to .-> libkit
    profile -. versions saved to .-> libkit
    libkit -. pinned by run .-> plan
    offering -. product refs .-> spec
    libmore -. pinned by run .-> strategy
```

**Diagram summary:** Every artifact records where it came from, so a finished post can be traced back through its inputs, steps, and approvals.

Not shown: when a library or run artifact gets a new version, downstream work is marked out of date and can be regenerated selectively or all at once (ADR-0031); layout kit, logo, font and copy changes re-layout for free. Budgets (ADR-0044) are not artifacts; they are rows the orchestrator checks before `producing`.

## 5. Step catalogue

| Step | Kind | Reads | Writes | ADR |
|---|---|---|---|---|
| `ingest.crawl` | code (Crawl4AI / Firecrawl) | Brief | CrawlSnapshot | 0009 |
| `offering.extract` | code (JSON-LD, store feeds) + T2 single call | CrawlSnapshot, uploads | OfferingKit × n (brand library) | 0030 |
| `brand.measure` | code | CrawlSnapshot, uploads | measured candidates (part of BrandKit build) | 0009 |
| `brand.interpret` | T2 vision, single call + validators | CrawlSnapshot, candidates, Brief | CompanyProfile, BrandKit | 0009 |
| `research.collect` | code, fixed plan | CompanyProfile, BrandKit, Brief | Source × n | 0010 |
| `research.explore` | **bounded loop** ≤ 15 tool calls | Sources, coverage checklist | Source × k | 0010 |
| `research.synthesize` | T1 single call + citation validation | Sources, CompanyProfile | ResearchBrief | 0010 |
| `social.collect` | code: `SocialSource` adapter (`playwright_public`, `meta_business_discovery`, `manual`) + ER by code | CompetitorSet handles | CompetitorPosts | 0061 |
| `social.post_analysis` | V single call per post (video, audio, caption), free tier first | CompetitorPosts | PostAnalysis × n | 0061, 0059 |
| `social.reel_breakdown` | V single call per top reel | CompetitorPosts, PostAnalysis | ReelBreakdown × k | 0061 |
| `social.landscape` | T1 single call + citation check | PostAnalysis, ReelBreakdown, ER | CompetitorLandscape | 0061 |
| `strategy.align` | T1 single call, then the `awaiting_alignment` soft gate | Brief, brand library, ResearchBrief, CompetitorLandscape | StrategyAlignment | 0062 |
| `strategy.directions` | fixed set of T1 calls (one per creative lens) + one pick call | Brief, CompanyProfile, BrandKit, ResearchBrief, StrategyAlignment, CompetitorLandscape | CreativeDirections | 0029 |
| `strategy.brief` | T1 single call | strategy-pick GateDecision, ResearchBrief | CampaignStrategy / ContentStrategy | 0029 |
| `calendar.plan` | code + one T2 call | strategy, MomentsCalendar, dates, cadence | ContentCalendar | 0029 |
| `plan.concepts` | T1 single call per batch of slots | ContentCalendar, strategy, BrandKit, ResearchBrief, media library, LayoutKit, previous months' concepts | CampaignPlan, Concept × slots (with frames, media source, template family) | 0003, 0029, 0037, 0038, 0040 |
| `copy.humanise` | lint → T2 → lint + claims check | Concept, BrandKit, CompanyProfile | Concept (new version) | 0015 |
| `copy.post` | T2 single call → lint, humanise, claims check | Concept, ChannelProfile, ClaimsRegister | PostCopy × placement | 0036, 0039 |
| `copy.localise` | T1 single call per locale + T2 back-check + claims check | humanised copy, PostCopy, glossary, ClaimsRegister | PostCopy and text layers per locale | 0041 |
| `spec.compile` | T2 single call + mechanical brand, product and continuity merge | Concept, BrandKit, OfferingKit, first-frame Asset | PromptSpec × frame × ratio | 0012, 0038 |
| `media.prepare` | code (crop, reframe, open-source cut-out and upscale in `worker-media`) | supplied photo or clip, PromptSpec layout fields | Asset (plate, `uploaded`) | 0037 |
| `image.generate` | code: route → render → provider (funding: Athena or connected account) | PromptSpec | Asset (plate, `generated`) | 0047, 0048, 0028, 0012 |
| `layout.composite` | code (HTML/CSS template family → raster, per locale) | Asset plate, Concept copy, BrandKit, LayoutKit | Asset (final) | 0013, 0040, 0041 |
| `qa.critic` | code checks + V-tier rubric + T1 claims (reduced set for supplied plates) | Asset, PromptSpec, BrandKit, CompanyProfile | QAReport | 0014, 0037 |
| `qa.continuity` | code + one V-tier call per set | AssetSet frames | QAReport (set level) | 0038 |
| `qa.fix` | **retry loop** ≤ 2 (generated plates) | QAReport, PromptSpec | PromptSpec (patched) | 0014 |
| `variant.derive` | edit-call reframe/outpaint (Gemini or OpenAI) + re-layout | approved Asset | Asset × ratios | 0047, 0013 |
| `video.submit`, `video.store` | async job via the Higgsfield API: submit, then the per-minute reconciler moves a finished clip to `video.store` (a webhook can be added later); MCP for connected accounts; per shot for reels | keyframe Asset(s), Motion spec | Asset (video) | 0008, 0047, 0038 |
| `export.package` | code | GateDecision, AssetSets, PostCopy, ContentCalendar | ExportPackage | 0018, 0029 |
| `publish.schedule` | code via `Publisher` adapter, after a person confirms | ScheduledPost, AssetSet, PostCopy, channel connection | ScheduledPost (new state), `asset_external_ref` | 0043 |

Outside the pipeline: the **AI assistant** (ADR-0035) reads artifacts and proposes actions through the internal API; every write it proposes is confirmed by the user before it runs. The **operations console** (ADR-0044) reads the same API for the cross-client view of schedules, gates, spend and budgets.
