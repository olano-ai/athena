> **Historical reference only.** This is the exported conversation that started the Athena project, kept as background. It is not a source of decisions. Where it differs from the ADRs (for example on the Meta Ad Library API, in-image text, or Temporal vs a Postgres job runner), the [ADRs](../adr/README.md) win. Vendor facts and links in it were not re-verified when it was added.

# Conversation export — Athena: AI image & video generation workflow
Date: 2026-11-05
Participants: the project owner, Claude

---

## [User]

this is the workflow i want to automate and integrate AI:
build a image and video generation workflow that takes as input:

* company website (extract everything)
* company branding style (logos, theme, colors, fonts, etc) - optional could be extracted from the website and social media
* company information: user can add additional information here - optional
* company social media channels - optional, the company might not have social media
* campaign goals

the flow will create a company profile based on the inputs provided by the user...
then it will also study competitors, use dataforseo to do competitor research, web search for recent news, trending topics, and identify new content ideas related to the campaign goals and product or service that will be advertise in the campaign. Identify popular prompts in social media for image generation, video generation...
then the workflow should have a series of skills to generate humanise (not AI slob) and high quality prompt generation...
we want to generate the images either with nano banana or chat gpt image 2.5, and the videos using huggsfield + LLM
many of them for branding, ads, etc
how do you think is the best to create this?

---

## [Claude]

This is a good problem to build, and my main opinion up front: the generation models are the least important part. The leverage is in (1) turning a messy website into a *structured* brand kit, (2) the brief → concept → prompt-spec compiler, and (3) a QA/critique loop that catches off-brand output before a human sees it. If you build it as one long linear chain you'll get a demo; if you build it around durable artifacts with two cheap human gates, you'll get a product.

### Architecture: artifacts, not a chain

Treat every stage as a function that reads and writes typed artifacts stored outside the agent context (Postgres + object storage). Agents are disposable; the artifacts are the product.

```
Inputs ──▶ BrandKit + CompanyProfile ──▶ ResearchBrief ──▶ CampaignPlan
                                                              │  [gate 1: human approves concepts]
                                                              ▼
                                        PromptSpecs ──▶ Assets (+QA reports)
                                                              │  [gate 2: human picks/edits]
                                                              ▼
                                                     Published variants + performance feedback
```

Gate 1 sits *before* you spend generation money. Rejecting a concept costs cents; rejecting 40 rendered videos costs real dollars.

### Stage 1 — Ingest → BrandKit

"Extract everything" from the website produces noise. Extract into a strict schema instead:

- **Crawl**: Firecrawl or Crawl4AI for text; Playwright for full-page screenshots of 5–8 key pages. Screenshots matter more than HTML — a vision model looking at the homepage gets the "visual DNA" (photography style, whitespace, composition, mood) that CSS never tells you.
- **Deterministic extraction** (no LLM needed): logo from `og:image`/favicon/`<img>` with "logo" in path, colors from CSS custom properties + quantizing screenshot palettes, fonts from `@font-face` and Google Fonts `<link>` tags.
- **LLM extraction**: products/services, value props, audience, tone of voice (with 5 quoted examples from their copy), claims they make.
- **Social**: public scraping is brittle and keeps breaking. Ask for handles, pull via official APIs where they exist, Apify actors as fallback, and make it fully optional. Mark it "unverified" when missing.
- **Ask for one more input** that isn't in your list: 3–5 reference ads/images the client likes (theirs or anyone's). That's the strongest style signal you'll get and costs the user 2 minutes.

Output: `BrandKit` (colors, type, logo variants, do/don't list, visual DNA description, tone examples) and `CompanyProfile`. Show both to the user to edit — this is also where "additional company info" lands.

### Stage 2 — Research → ResearchBrief

- **DataForSEO Labs** for competitor domains and the keywords they rank for; SERP API for the ad/organic landscape around the campaign's product keywords; Google Trends endpoint for seasonality.
- **Meta Ad Library** (free API) for competitors' actual running creatives — far more useful than social scraping for an ad workflow. Have a vision model describe the patterns (formats, hooks, visual style) rather than copying them.
- **Web search** for recent news and trending angles, scoped to the campaign goal and locale.
- Every insight carries a source URL. The brief ends with 8–12 candidate *angles* (problem/hook/proof/CTA), not a wall of findings.

On "popular prompts in social media": I'd deprioritize this. Public prompt dumps are generic and model-specific prompt syntax changes monthly. Better: an internal prompt library that stores every PromptSpec with its QA score and (later) engagement data, seeded from the model vendors' own prompting guides. That compounds; scraped prompts don't.

### Stage 3 — Creative strategy → CampaignPlan

Creative Director skill: goal + BrandKit + ResearchBrief → content pillars → N concepts, each with hook, angle, format (static/carousel/short video), channel, aspect ratios, CTA, and on-asset copy. The "humanize" pass belongs *here* — on headlines, captions, and text that will be rendered into images — not on the image prompts themselves. A good image prompt is deliberately descriptive and unlike human prose.

### Stage 4 — PromptSpec compiler (the core skill)

Don't write prompts directly; compile a structured spec, then render per model:

```
PromptSpec { concept_id, subject, setting, composition, lighting,
  style_refs[], brand_constraints (colors, logo placement, typography),
  text_to_render, negative_constraints[], aspect_ratio, model, seed_images[] }
```

Per-model renderers because they behave differently:
- **Nano Banana (Pro / 2.x)** for photorealism and reliable in-image text rendering. Google currently splits it into a fast Flash model and a Pro model built for professional asset production with high-fidelity text.
- **GPT Image 2** for strict instruction-following and brand references — it takes up to 16 reference images in one edit request, so pass logo + palette swatch + the client's reference ads.
- **Video: image-first, always.** Generate the hero keyframe with an image model (brand-locked), then image-to-video on Higgsfield. That's how you keep logo, colors and product consistent across clips. One Higgsfield API key covers 50+ models (Kling, Seedance, Wan, MiniMax, PixVerse, LTX) billed per second from a prepaid balance, and generation is async with polling or webhooks — so model choice becomes a routing rule in the spec (cheap Kling 2.5 for drafts, Kling 3.0/Seedance for finals). Higgsfield also ships an MCP connector, which fits how your agents already consume tools.

### Stage 5 — Production + QA loop

- Job queue with idempotency keys, webhooks, per-campaign cost caps.
- Generate k variants per spec (k=3–4 for images, 2 for video drafts).
- **Automated critic** before any human sees output: vision model scores against the BrandKit (palette match, logo integrity, composition), OCR to catch garbled text and spelling, an aesthetic/"AI-slop" check (plastic skin, six fingers, generic stock look), and a claims check against CompanyProfile. Failures feed a critique back into the PromptSpec for up to 2 retries — this self-correction loop is what moves quality from "fine" to "usable."
- Gate 2: human picks, edits, or asks for variations. Then auto-derive aspect-ratio variants (1:1, 4:5, 9:16, 16:9) via edit calls rather than regenerating.

### Implementation shape

Given you already run persistent agents with MCP toolkits, I'd model this as a small fixed team — Brand Analyst, Researcher, Creative Director, Prompt Engineer, Producer, Critic — but with **explicit handoffs through the artifact store, not free-form agent chat**. Each role is a skill (SKILL.md + tools) so you can version and eval it independently. Orchestration as a state machine with resumable steps (Temporal if you want retries/timers for free; a Postgres state table works too). Build an eval set of ~10 real SME websites early and score BrandKit extraction accuracy and brand-adherence of outputs — that's what will tell you whether a prompt-compiler change helped.

Build order I'd suggest: BrandKit extraction → PromptSpec compiler + critic loop with images only → gate UX → research stage → video. Images-with-QA alone is already sellable; video and research are multipliers on top.

Happy to turn this into a spec/ADR doc, or to build the BrandKit extraction skill first as a working prototype — which would be more useful next?

Sources:
- Higgsfield API – help center: https://higgsfield.ai/creator-hub/help-center/integrations/what-is-the-higgsfield-api
- Meet the Higgsfield API: https://higgsfield.ai/blog/higgsfield-api
- Nano Banana – Gemini API docs: https://ai.google.dev/gemini-api/docs/nanobanana
- GPT Image 2 model page: https://or-api.corpsoft24.ru/openai/gpt-image-2

---

## [User]

which framework will you use to implement the agentic part? how will you connect the agents output? control the prompts and what kind of application/website would you create?

---

## [Claude]

Short version: a thin orchestrator you own, agent loops from an SDK rather than a heavyweight framework, typed artifacts as the only interface between agents, prompts managed as versioned code, and a web app whose core screens are the two approval gates.

### 1. Framework for the agentic part

I'd split "agentic" into two layers and use different tools for each:

**Orchestration (the DAG)** — write this yourself as an explicit state machine: `ingest → brand_kit → research → plan → [gate1] → prompts → generate → qa → [gate2] → publish`. Each step is a plain function with typed input/output, persisted in Postgres, resumable. Add Temporal (or a Postgres-backed job runner like pg-boss) for retries, timers and waiting on webhooks and human gates for days. Graph frameworks like LangGraph give you this too, but you'd spend time fighting their state model for a pipeline that's only ~10 nodes and already well understood. Flow control should be deterministic; only the *inside* of a step should be agentic.

**Agent loops (inside a step)** — Claude Agent SDK with one SKILL.md + a small tool set per role (Brand Analyst, Researcher, Creative Director, Prompt Engineer, Critic). Each invocation is short-lived: it gets artifact IDs, loads what it needs, calls its tools (DataForSEO, Firecrawl, Higgsfield, Gemini/OpenAI image endpoints — all as MCP servers so they're reusable), and must return a validated artifact. No long-running "agent personalities" chatting with each other; the handoff is the artifact.

Why this split: debuggability and cost. When a campaign comes out off-brand you want to look at one step's input artifact, prompt version and output — not replay a 200-turn multi-agent conversation.

If this ships inside Olano, the roles map onto your runtime's agents and MCP toolkits directly, and the state machine becomes the thing that invokes them. The key design decision stays the same: agents are stateless workers over durable artifacts.

### 2. Connecting agent outputs

Every boundary is a Pydantic (or Zod) schema, validated on write. Agents never pass prose to each other.

```python
class Concept(BaseModel):
    id: str
    pillar: str
    hook: str                      # ≤ 12 words
    angle: str
    format: Literal["static","carousel","video_6s","video_15s"]
    channels: list[Channel]
    cta: str
    on_asset_copy: list[str]
    evidence: list[SourceRef]      # ResearchBrief insight ids
    status: Literal["draft","approved","rejected"]
```

Rules that make this work:

- **Context assembly is a function, not a prompt.** Each step has `build_context(step, artifacts) -> ContextPack` that decides which artifacts, which fields, and how much to include. The Prompt Engineer sees the approved Concept, the BrandKit, and the model profile — not the raw website crawl.
- **Provenance on every record**: `produced_by (skill@version, model, prompt_version), inputs (artifact ids), cost, duration`. This is what lets you answer "why did it make this?" and run evals later.
- **Events, not polling**: `artifact.created`, `gate.approved`, `generation.completed` (from Higgsfield/OpenAI webhooks). The orchestrator subscribes; the UI subscribes for live updates.
- **Critique loops are typed too**: the Critic returns `QAReport {score, failures: [{check, severity, suggested_fix}]}` and the Prompt Engineer consumes that, not free text.

### 3. Controlling prompts

Treat prompts as code with three distinct kinds:

1. **Role prompts** (system prompts per skill) — in the repo, versioned, loaded by name+version. Every artifact records which version produced it, so you can diff output quality across versions.
2. **PromptSpecs** (what gets sent to image/video models) — never free text. The Prompt Engineer emits the structured spec from my earlier message; a per-model *renderer* (`render_nano_banana(spec)`, `render_gpt_image(spec)`, `render_higgsfield_kling(spec)`) turns it into the final string and attaches reference images. Model-specific quirks live in the renderer, so swapping models never touches the agent.
3. **Brand constraints** — injected mechanically from the BrandKit into both role prompts and PromptSpecs (palette, logo rules, banned words, tone examples). Agents can't forget them because they never had to remember them.

Then the governance layer: a prompt registry table (`name, version, body, status, eval_score`), a golden set of ~10 companies × a few campaign goals, and an eval job that scores brand adherence, QA pass rate, cost per approved asset. A new prompt version gets promoted only if the eval doesn't regress. Users can edit a PromptSpec in the UI and regenerate, but those edits are stored as a *delta* on the spec — which becomes training signal for the Prompt Engineer skill.

### 4. The application

A web app (Next.js + your API; Postgres; object storage for assets; Clerk/Supabase auth; Stripe or your existing credits for metering). Don't make the primary interface a chat — the two gates are review tasks, and review wants a board, not a thread. Core screens:

- **Campaign setup wizard** — website URL, optional branding uploads, extra info, social handles, goal + channels + budget cap. Then "Analyzing…" with live progress from events.
- **Brand Kit editor** — extracted colors/fonts/logo/tone/visual DNA, all editable, plus "upload reference ads you like." Approving it is a soft gate.
- **Research brief** — angles with sources, competitor creative patterns; mostly read-only.
- **Concept board (gate 1)** — cards per concept: hook, angle, format, estimated cost. Approve / reject / edit / "more like this." Approving triggers generation.
- **Asset gallery (gate 2)** — variants grouped by concept with QA badges (logo ✓, text ✓, palette ⚠). Pick, request variations, crop/ratio variants, download or push to Meta/LinkedIn via connectors.
- **Prompt inspector** (power users/agencies) — the PromptSpec behind any asset, editable, regenerate, see cost.
- **Usage & cost meter** per campaign.
- **Admin/internal**: prompt registry, eval dashboard, job queue.

Expose the same pipeline as an API + webhooks so agencies can embed it, and a chat entry point can sit on top later (your mobile app would be a natural place) — "generate 5 more Instagram variants of concept 3" is a nice chat command once the structured flow exists underneath.

If you want, I can draft the artifact schemas and the state-machine definition as a starting spec, or scaffold the BrandKit extraction step as runnable code first.

---

## [User]

do we really need an agent or can we have each of the workflow steps to be a single LLM invoke?

---

## [Claude]

Mostly no — and I'd default to single calls. The honest test per step: does the next tool call depend on what the previous one returned in a way you can't pre-script? If not, it's a function with an LLM call inside, not an agent.

Going through the pipeline:

**Single call (or deterministic code + one call)**
- **BrandKit extraction** — code crawls, screenshots, pulls colors/fonts/logo. One LLM call with the screenshots + extracted text → BrandKit JSON. Maybe a second call to reconcile user uploads with the extraction. No loop needed.
- **CompanyProfile** — one call over the crawled text + user's extra info.
- **CampaignPlan / concepts** — one call: goal + BrandKit + ResearchBrief → N concepts. Possibly a second "self-review" call that scores and prunes them. Still fixed shape.
- **PromptSpec generation** — one call per concept (or batched). Renderers are pure code.
- **Critic/QA** — one vision call per asset → QAReport. Deterministic checks (OCR, palette distance) run before it in code.
- **Copy humanization, captions, ratio variants** — single calls or edit-API calls.

**Legitimately agentic (small bounded loops)**
- **Research** — this is the one place where step N+1 depends on step N: you don't know which competitors to query until DataForSEO Labs returns them; you don't know which news to fetch until search returns. Even here I'd constrain it: a fixed plan (`find_competitors → keywords → ad_library → news → trends`) where the LLM only chooses *parameters* for the next step, with a hard cap of ~15 tool calls. That's an agent on paper, a scripted loop in practice.
- **Generate → QA → fix retry** — a loop, but a dumb one: `for i in range(3): generate; qa; if pass break; revise spec with qa.failures`. No agent framework required — that's a while loop around two single calls.

So the only reason to reach for the Agent SDK at all is the research step, and you could reasonably write that as a plain tool-calling loop with a step budget. Everything else is "LLM as a typed function," which is cheaper, deterministic to test, and far easier to eval — you can snapshot the input to any step and replay it.

The thing you lose by going call-based is the ability for a step to say "I need more information" mid-task. Handle that explicitly instead: each step can return a `needs: [...]` list (e.g. "logo not found, ask user"), and the orchestrator decides what to do. That's more predictable than letting an agent wander off to find it.

One practical consequence: this makes the orchestrator the real product. Put the effort into the state machine, schemas, context assembly and evals — and treat "agent" as a per-step implementation detail you can upgrade later if a step turns out to need it.

---

## [User]

create a full prompt for me to give to claude claude to create an ADR plan for this project in another session that has access to github repo: https://github.com/cchacons/athena.git

---

## [Claude]

(Attached the repo and attempted a shallow clone — the repository is empty. Produced a first version of the prompt treating Athena as a greenfield project, with a note that the other session needs push access to open a PR and that language preference / Temporal appetite are the questions most likely to come back.)

---

## [User]

the repo is empty, just give me the prompt for the claude code session

---

## [Claude]

````markdown
# Task: Produce the Architecture Decision Record (ADR) plan for **Athena**

You are in the `cchacons/athena` repo, which is empty. Produce the complete set of ADRs that define Athena's architecture plus the minimal scaffolding to hold them. Do NOT implement application code in this session — this is about decisions.

Work on branch `docs/adr-plan`, commit in logical chunks, open a PR against `main` when done.

## 1. What Athena is

An AI-driven **image and video generation workflow for marketing campaigns**, aimed at SMEs and small agencies (initial market Singapore; must work for any English-first market). The user provides:

- Company website URL (required) — extract everything useful
- Branding assets (optional): logos, colours, fonts, theme; if absent, extract from website + social media
- Additional company information (optional free text)
- Social media handles (optional — many SMEs have none)
- Campaign goals (required): product/service, objective, channels, budget cap
- 3–5 reference ads/images the client likes (optional, encouraged)

Athena then:
1. Builds a **CompanyProfile** and a **BrandKit** (colours, typography, logo variants, tone-of-voice with quoted examples, "visual DNA" description, do/don't rules)
2. Runs **research**: competitors via DataForSEO (Labs + SERP + Trends), competitor creatives via Meta Ad Library API, recent news/trending topics via web search → a sourced **ResearchBrief** ending in 8–12 creative angles
3. Produces a **CampaignPlan**: content pillars → N concepts (hook, angle, format, channel, aspect ratios, CTA, on-asset copy). Copy gets a dedicated humanisation pass (no "AI slop")
4. **Gate 1 (human)**: approve/reject/edit concepts BEFORE any generation spend
5. Compiles approved concepts into structured **PromptSpecs**, rendered per target model
6. Generates assets: images via **Google Nano Banana** (Gemini image models) and **OpenAI GPT Image** (latest); video via **Higgsfield API** (one key over Kling/Seedance/Wan/MiniMax/etc.), always **image-first** (brand-locked keyframe → image-to-video)
7. Runs an **automated critic/QA loop** (vision-model brand adherence, OCR text check, palette distance, AI-slop aesthetic check, claims check vs CompanyProfile) with up to 2 self-correcting retries
8. **Gate 2 (human)**: pick/edit variants; aspect-ratio variants via edit calls; export or push to channels
9. Later: performance feedback → internal prompt library that compounds

## 2. Architectural direction already decided
Challenge it if you have strong reasons, but document the challenge inside the ADR rather than silently diverging.

- **Artifacts, not a chain.** Every stage reads/writes typed, versioned artifacts (CompanyProfile, BrandKit, ResearchBrief, CampaignPlan/Concept, PromptSpec, Asset, QAReport) persisted in Postgres + object storage. LLM calls are stateless workers over durable artifacts. Every artifact carries provenance: step, skill/prompt version, model, input artifact IDs, cost, duration.
- **Deterministic orchestration; agentic only inside a step.** Explicit, resumable state machine we own (evaluate Temporal vs Postgres-backed job runner such as pg-boss/Graphile Worker; weigh LangGraph and accept/reject with reasons). Human gates may stay open for days.
- **Single LLM invocations by default.** Steps are "LLM as a typed function" with schema-validated structured output. Only two loops allowed: (a) research — bounded tool-calling loop with a fixed plan and hard cap ~15 tool calls; (b) generate→QA→fix — plain retry loop. Define when a step may graduate to a full agent.
- **Typed boundaries everywhere.** Pydantic or Zod on every artifact; steps never pass prose to each other. Context assembly per step is a function (`build_context(step, artifacts)`), not ad-hoc prompting.
- **Prompts as versioned code**, three kinds: role/system prompts per skill; PromptSpecs (structured, never free text) with per-model renderers (`render_nano_banana`, `render_gpt_image`, `render_higgsfield_<model>`) so model quirks never touch the LLM step; brand constraints injected mechanically from BrandKit. Prompt registry (name, version, body, status, eval score) + golden eval set (~10 real SME websites × a few goals) gates promotion.
- **Tools as MCP servers** (DataForSEO, Firecrawl/Crawl4AI, Meta Ad Library, Gemini image, OpenAI image, Higgsfield) for reuse from other agent runtimes.
- **Product surface**: web app (Next.js + API; Postgres; object storage; auth; usage metering/credits); review-board UX for the two gates, not chat-first; same pipeline exposed as API + webhooks for agencies. Chat entry point later, on top of the structured flow.
- **Build order**: BrandKit extraction → PromptSpec compiler + critic loop (images only) → gate UX → research stage → video.

## 3. Deliverables

### 3.1 Scaffolding
- `README.md` — one paragraph, link to ADR index, how to propose an ADR
- `CLAUDE.md` — repo conventions for future sessions (ADR format, where things live, the decision rules in Section 2)
- `docs/adr/README.md` — ADR index table (number, title, status, date) + lifecycle (Proposed → Accepted → Superseded/Deprecated)
- `docs/adr/template.md` — MADR-style template
- `docs/architecture/overview.md` — context + container view (Mermaid), pipeline state diagram (Mermaid), artifact lineage diagram
- `docs/roadmap.md` — phased build plan derived from the ADRs; what each phase proves and its exit criteria

### 3.2 ADRs — one file each, `docs/adr/NNNN-kebab-title.md`
Write at least these; add others if a real decision is missing. Each must be a *decision*, not a description.

1. Architecture style: artifact-centric pipeline vs agent swarm vs linear chain
2. Orchestration engine: Temporal vs Postgres job runner vs LangGraph vs hand-rolled
3. LLM invocation model: single typed calls by default; criteria for bounded loops; criteria for a full agent
4. Primary language/runtime (Python vs TypeScript, or split) and schema consequences (Pydantic vs Zod)
5. Artifact schema & storage: versioning, immutability, provenance, Postgres + object storage layout
6. LLM provider strategy for text/reasoning steps: model tiers per step, structured-output approach, fallback
7. Image generation providers: Nano Banana vs GPT Image — routing rules (photorealism, text rendering, reference-image fidelity), cost ceilings
8. Video generation: Higgsfield as aggregator; image-first keyframe policy; draft vs final model routing; async/webhook handling
9. Website ingestion & BrandKit extraction: crawler choice, screenshot-based visual DNA, deterministic vs LLM extraction split, missing logo/font handling
10. Research stack: DataForSEO endpoints, Meta Ad Library, web search; bounded-loop design; source attribution
11. Prompt management: PromptSpec schema, per-model renderers, registry, versioning, eval-gated promotion
12. Quality & critic loop: checks, scoring, retry policy, what blocks a gate
13. Human-in-the-loop gates: placement, state semantics, timeouts, partial approvals
14. Evaluation strategy: golden set, metrics (brand adherence, QA pass rate, cost per approved asset), regression gating
15. Tool integration: MCP servers vs direct SDK calls
16. Cost control & metering: per-campaign caps, idempotency keys, credits model
17. Application architecture: Next.js + API, auth, multi-tenancy, review-board UX, public API + webhooks
18. Observability: LLM call tracing, artifact lineage, cost attribution
19. Security & data handling: client brand assets, API keys, generated-content provenance (C2PA where available), content moderation
20. Testing strategy for LLM-dependent steps: snapshot/replay of step inputs, schema contract tests

### 3.3 ADR format (MADR, 1–2 pages max each)
```
# NNNN. Title
Status: Proposed | Date: YYYY-MM-DD | Deciders: the project owner
## Context and problem statement
## Decision drivers
## Considered options (≥2, honest pros/cons each)
## Decision outcome (chosen option + why, 2–4 sentences)
### Consequences (positive / negative / neutral)
### Confirmation (a measurable check that it was the right call)
## Open questions (explicit items I must decide)
## References (links)
```

## 4. Process rules
- **Explore, ask, then write.** Confirm the repo is empty. Ask me at most 5 clarifying questions in one message — only ones that change a decision (language preference, Temporal appetite, multi-tenancy from day 1). If unanswered, pick the option most consistent with Section 2, state the assumption at the top of the relevant ADR, continue.
- **Verify facts with web search before citing**: current Gemini image model IDs (Nano Banana / Pro / 2.x), current OpenAI image model and pricing, Higgsfield API catalog and per-second pricing, DataForSEO endpoint names, Meta Ad Library API access rules, Temporal alternatives. Put sources in each ADR's References. No prices or model names from memory.
- Be opinionated. Every ADR lands on a decision. Disagree with Section 2 inside "Considered options" with evidence, and still decide.
- Tight prose; tables for option comparisons; Mermaid for diagrams.
- Use a task list. Commit after scaffolding, after every ~5 ADRs, and at the end.
- Final message: PR link, a 10-line summary of key decisions, and the consolidated list of open questions for me.
````

---

## [User]

can you export the entire conversation in this session to a text file?

---

## [Claude]

(Produced this file.)

---

## [User]

lets review the ADR-0001 togehter, summarize the most important items and write in a simple human way to understand and what kind of decisions I should take or you wanna check with me

---

## [Claude]

# ADR-0001: how Athena is put together

## The short version

Athena works like a **production line**, not a team of AI agents talking to each other.

Each station does one job, such as reading the website, building the brand kit, writing concepts or generating images. When a station finishes, it puts a **labelled box on a shelf**. Each box is a saved document we call an *artifact*. The next station takes boxes from the shelf, does its job and puts a new box back.

Nothing is passed along by word of mouth. Everything is written down, saved and labelled.

## What's on each box's label

Every box records:
- **What's inside**, in a fixed format: a BrandKit always has the same fields, and so does a Concept.
- **Which version it is.** Boxes are never changed. A change makes a new box (v2, v3).
- **Where it came from:** which station made it, from which other boxes, with which AI model and prompt, how much it cost and how long it took.

## Why we chose this

| Problem | How the shelf solves it |
|---|---|
| A customer approves concepts on Monday and comes back on Friday | The boxes are waiting on the shelf. Nothing is running or costing money in between. |
| The server crashes halfway through | We continue from the last finished box. We never pay twice for the same work. |
| A customer edits concept #3 | That makes Concept #3 v2. Only the work that depends on it is redone. |
| "Why does this image look like this, and what did it cost?" | Read the labels backwards, from the image to the prompt, the concept, the research and the website. |
| We improve a prompt | We re-run just that one station on old boxes and compare the results. |
| Keeping costs predictable | Every station does a known amount of work, so we can quote a price before spending anything. |

## What we said no to

- **A team of AI agents** (an "AI creative director" handing work to an "AI copywriter"). It's impressive in demos, but costs are unpredictable, it's hard to debug and hard to resume. A user's edit also has no obvious place to go.
- **A simple chain**, where step 1 feeds step 2 in memory. It's the easiest to build, but it can't wait days for a human. It also forgets everything if it crashes, and changing step 5 means re-running steps 1 to 4.

## The cost of this choice

- We have to design the format of every box up front, and keep old versions readable when formats change.
- Stations can't talk to each other. If QA wants generation to fix something, we have to design that hand-back on purpose, and we did for the QA loop.

## Decisions I'd like you to make

ADR-0001 sets the shape, but these product choices sit inside it. Each has my recommendation:

1. **When you edit something early, what happens to the work after it?**
   Example: the customer changes a brand colour after images already exist.
   - **(A, recommended)** Mark the later work as *out of date* and let the customer choose what to regenerate, seeing the cost first.
   - **(B)** Regenerate everything automatically. It's simpler for the user but can spend credits without warning.

2. **Is the brand set up once per company, or once per campaign?**
   **Recommended:** the BrandKit and company profile belong to the *brand* and are reused for every campaign, with a "refresh from website" button. The second campaign is then faster and cheaper.

3. **What can customers see on the labels?**
   **Recommended:** show the research sources behind each idea and the cost of each item, which builds trust. Keep internal details such as model names and prompt versions for our team only.

4. **Approving concepts one by one.**
   We designed Gate 1 so the customer approves concept by concept, and approved ones start immediately. The alternative is approving the whole plan at once. **Recommended:** keep it one by one.

5. **No "chat with your AI creative team" at launch.**
   The first version is a review board where you approve, edit and reject cards. A chat box can come later on top. **Is that OK from a sales and positioning point of view?** I think it's the right trade, but it's a market call more than a technical one.

6. **Anything missing from the shelf?**
   Today's boxes are: Brief, Website snapshot, Company profile, BrandKit, Sources, Research brief, Campaign plan, Concepts, Prompt specs, Assets, QA reports, Gate decisions and Export package.
   One gap to consider: **social post captions and hashtags** live inside each Concept right now. Should they be their own box, so they can be edited and exported separately from the image?

Answer in any order, even just "1A, 2 yes, …". I'll write your answers into the ADRs. Answers 1, 2 and 6 refine ADR-0001 and ADR-0005, so I'd write those up as a short new ADR, because the accepted ones shouldn't be edited.
