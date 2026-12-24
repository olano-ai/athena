---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0002, ADR-0003, ADR-0005, ADR-0029, ADR-0030, ADR-0031, ADR-0036]
---

# ADR-0001: Artifact-centric pipeline architecture (not an agent swarm or linear chain)

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0037](0037-supplied-media-plates.md), [ADR-0038](0038-multi-frame-formats.md) and [ADR-0043](0043-scheduling-and-publishing.md) (2026-11-07).** `Asset.plate_source` distinguishes generated, uploaded and derived plates. `AssetSet` groups the frames of a carousel, story sequence or multi-shot reel. `ScheduledPost` is built, not reserved.

> **Amended by [ADR-0029](0029-creative-strategy-content-calendar-and-planning-modes.md) (2026-11-07).** New artifacts: `CreativeDirections`, `CampaignStrategy` / `ContentStrategy`, `ContentCalendar`, and the `MomentsCalendar` reference data. Concepts are pinned to calendar slots.

> **Amended by [ADR-0030](0030-brand-library-and-offering-kits.md) and [ADR-0036](0036-post-copy-and-artifact-catalogue-additions.md) (2026-11-07).** Brand knowledge lives in a long-lived, workspace-level brand library (including OfferingKits). PostCopy and Quote are new run artifacts. [ADR-0031](0031-change-propagation-and-regeneration.md) defines what happens downstream when an artifact changes.

## Context and problem statement

Athena turns a website URL, optional brand assets, optional references and campaign goals into approved images and videos. The work spans many stages (ingestion, brand extraction, research, planning, copy, prompt compilation, generation, QA, two human gates, export) with very different cost profiles: text steps cost cents, video steps cost dollars. Humans intervene twice, possibly days apart, and will edit intermediate outputs. We must decide the overall shape of the system: how stages relate, where state lives, and how work flows between them.

## Decision drivers

- **Resumability.** A run must survive crashes, deploys and multi-day human gates without redoing paid work.
- **Editability.** Users edit concepts and assets; downstream work must re-run from the edited version, not from scratch.
- **Auditability and cost attribution.** For every asset we must be able to answer "what produced this, from what, with which prompt and model, at what cost?"
- **Iterability.** We will change prompts and models weekly. We need to re-run one stage on frozen inputs and compare.
- **Predictable cost.** Generation spend must be bounded and pre-authorised; open-ended agent behaviour is a cost risk for low-margin SME pricing.
- **Small team.** The architecture must be debuggable by two or three engineers.

## Considered options

1. **Artifact-centric pipeline** — stages are stateless workers that read typed, versioned, persisted artifacts and write new ones; an explicit orchestrator decides what runs next.
2. **Agent swarm** — a planner/supervisor agent delegates to specialist agents (brand, research, copy, art director) that converse and hand off via messages.
3. **Linear chain** — a single in-process chain (LangChain/LCEL-style or plain functions) passing outputs in memory from stage to stage.

## Decision outcome

**Chosen option: "Artifact-centric pipeline"**, because it is the only option that makes resumption, human edits, cost attribution and per-stage iteration first-class rather than bolted on.

The decision in concrete terms:

- **Artifacts are the system's nouns.** The canonical set is: `Brief` (user inputs), `CrawlSnapshot`, `CompanyProfile`, `BrandKit`, `Source`, `ResearchBrief`, `CampaignPlan`, `Concept`, `PromptSpec`, `Asset`, `QAReport`, `GateDecision`, `ExportPackage`. Each has a Pydantic schema (ADR-0004) and is stored immutably with provenance (ADR-0005).
- **Steps are the verbs.** A step is a function `(input artifacts, config) → output artifact(s)`. Steps hold no state between invocations and never call each other. They are idempotent with respect to their inputs: re-running a step with the same input artifact versions and the same prompt/model version is safe and may be served from cache.
- **The orchestrator is the only thing that sequences steps** (ADR-0002). It reads run state and artifact availability and enqueues the next step. No step and no LLM decides what runs next.
- **Context is assembled, not accumulated.** Each step's LLM context is produced by `build_context(step, artifacts)` from the artifacts it declares as inputs — not from a growing conversation history.
- **Human actions produce artifacts too.** A gate decision is a `GateDecision` artifact; a user's edit to a concept is a new `Concept` version with `producer = human:<user_id>`. Downstream steps treat them exactly like machine-produced artifacts.
- **Invalidation follows lineage.** When an input artifact gets a new version, the orchestrator can mark downstream artifacts as stale and re-run only the affected steps.

### Consequences

- Good, because any stage can be re-run in isolation on frozen inputs — the basis of the eval harness (ADR-0011) and of cheap "regenerate just this" UX.
- Good, because cost, latency and quality are attributable per step, per prompt version and per model.
- Good, because human gates are trivial: the run simply has no next step until a `GateDecision` exists.
- Good, because artifacts double as the product's data model — the review board renders `Concept`s and `Asset`s directly.
- Bad, because we must design and maintain schemas for every artifact, and schema evolution (ADR-0005) is real work.
- Bad, because stages cannot "chat" to resolve ambiguity; any cross-stage feedback must be modelled explicitly (e.g. `QAReport.defects` feeding the fix step).
- Neutral, more rows and blobs stored than a chain would keep; storage is cheap relative to generation cost.

### Confirmation

- Code review rule: a step module may import schemas and `context/`, never another step.
- CI check: every step registers its declared input and output artifact kinds; the orchestrator refuses to run a step whose inputs are not declared.
- Every persisted artifact row has non-null provenance (DB constraint).

## Pros and cons of the options

### Artifact-centric pipeline

- Good, because state is durable and inspectable at every boundary.
- Good, because it composes cleanly with a deterministic orchestrator and with human-in-the-loop.
- Bad, because it is more upfront design than a chain.

### Agent swarm

- Good, because it is quick to demo and flexible for unforeseen tasks.
- Bad, because control flow is emergent: cost and latency are unbounded and hard to predict, which is unacceptable when a single video costs dollars.
- Bad, because inter-agent prose hand-offs lose information and are hard to validate, test or replay.
- Bad, because failures are hard to localise ("which agent misunderstood whom?") and runs are hard to resume mid-conversation.
- Bad, because human edits do not have a natural place to land.

### Linear chain

- Good, because it is the simplest thing to build for a single happy path.
- Bad, because in-memory state cannot survive a multi-day human gate or a crash.
- Bad, because re-running a middle stage means re-running everything before it.
- Bad, because it tends to grow implicit coupling (each stage's prompt quietly depends on the previous stage's prose).

## Challenges to the brief

None — this ADR adopts the brief's direction. One refinement: the brief lists `CampaignPlan/Concept` as one artifact; we model `Concept` as its own artifact (referenced by `CampaignPlan`) because gates approve and edit concepts individually, and each concept has its own downstream lineage.

## Revisit triggers

- A product need for genuinely open-ended, multi-turn creative collaboration that cannot be expressed as steps plus edits (the planned chat entry point should sit *on top of* artifacts — see ADR-0018 — and does not by itself trigger this).

## More information

- Invocation rules inside steps: ADR-0003. Orchestration engine: ADR-0002. Storage and provenance: ADR-0005.
