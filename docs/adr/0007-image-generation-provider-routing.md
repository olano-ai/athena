---
status: Superseded by ADR-0027
date: 2026-11-07
deciders: [cchacons]
related: [ADR-0012, ADR-0013, ADR-0014, ADR-0017, ADR-0020, ADR-0024]
---

# ADR-0007: Image generation — rule-based routing between Nano Banana and GPT Image with cost ceilings

> **Implementation:** ➖ Superseded (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0047](0047-generation-providers-revised.md) (2026-11-07).** The direct Google route for Nano Banana Pro returns, and the routing table is restated there. The cost ceilings below still apply, now as USD budgets (ADR-0044).

> **Superseded by [ADR-0027](0027-generation-providers-openai-and-higgsfield.md) (2026-11-07).** Image providers are now OpenAI (direct) and Higgsfield, with Nano Banana reached through Higgsfield. The cost ceilings below still apply to Athena-managed generation.

## Context and problem statement

Athena generates still images (and video keyframes, ADR-0008) with two provider families: **Google Nano Banana** (Gemini image models — a Pro tier and a faster/cheaper Flash tier) and **OpenAI GPT Image** (latest generation). They differ in reference-image handling, photorealism, in-image text rendering, editing behaviour, latency and price. We need routing rules per use case and hard cost ceilings.

## Decision drivers

- **Reference fidelity**: product photos, logos (for placement guidance) and client-liked references must be honoured.
- **Brand lock**: palette and visual DNA adherence (measured by the critic, ADR-0014).
- **Text**: on-asset text is composited by default (ADR-0013), which reduces dependence on in-model text rendering.
- **Cost**: SME pricing needs a predictable per-concept cost, including retries and aspect-ratio variants.
- **Resilience**: either provider can be degraded or change pricing.

## Considered options

1. **Deterministic rule table routing per use case, both providers available, with per-image/per-concept/per-run ceilings; rules tuned by eval.**
2. **Single provider** for everything.
3. **Generate with both, let the critic pick** (best-of-both on every image).
4. **LLM decides the model** per PromptSpec.

## Decision outcome

**Chosen option 1.** Routing is a pure function `route(prompt_spec, purpose, budget) → (provider, model_tier, params, reason)`; the `reason` is stored in provenance.

### Initial routing table (to be validated in Phase 2 evals)

| Use case (from `PromptSpec.purpose` + features) | Primary | Alternate | Why |
|---|---|---|---|
| **Exploration / drafts** (pre-QA thumbnails, keyframe drafts) | Nano Banana Flash tier | GPT Image low/medium quality | cheapest and fastest; good enough to judge composition |
| **Reference-heavy composition** (product photo + style refs + brand elements; ≥ 2 reference images) | Nano Banana Pro tier | GPT Image (edit with refs) | multi-reference composition and identity/product consistency are the Pro tier's strongest area |
| **Product-in-scene edits** (place supplied product photo into a scene, preserve label/shape) | Nano Banana Pro tier | GPT Image edit | reference fidelity first |
| **Photorealistic lifestyle / people** | Nano Banana Pro tier | GPT Image high | both strong; decided per eval slice, default Pro |
| **Integrated in-image text** (PromptSpec explicitly sets `text_mode = in_image`, ADR-0013) | GPT Image high | Nano Banana Pro | strong instruction adherence on typography-in-scene; OCR-checked either way |
| **Illustration / graphic / flat-design styles** | GPT Image | Nano Banana Pro | stylistic range and prompt adherence; eval-decided |
| **Aspect-ratio re-framing / outpainting of an approved plate** | same provider that produced the plate | other provider | consistency with the approved image |
| **QA fix retries** (ADR-0014) | same provider, adjusted spec | switch provider on 2nd retry if defect class is model-specific (e.g. anatomy) | targeted correction first, diversity second |

Routing rules live in `config/image_routing.yaml` (versioned). Model IDs are config, never code.

### Cost ceilings (initial values; config, reviewed monthly against provider pricing)

| Ceiling | Initial value | Enforcement |
|---|---|---|
| Per draft image | US$0.06 | router refuses param combos (resolution/quality) above it |
| Per final image | US$0.30 | same |
| Per concept, images only, incl. ≤ 2 QA retries and up to 4 aspect-ratio derivatives | US$2.50 | credit reservation (ADR-0020); exceeding → `needs_attention` |
| Per run, images | user-visible estimate shown at Gate 1; hard cap = reserved credits | orchestrator stops enqueueing when reservation exhausted |

The router picks the cheapest configuration that satisfies the use case's quality floor; it never upgrades to a pricier tier to "try harder" without the QA loop's explicit request.

### Variants

- Default **N = 2 variants per concept per primary aspect ratio** at draft tier, QA-filtered, then the best one(s) re-rendered at final tier. Users can request more at Gate 2 (charged).
- Aspect-ratio derivatives (1:1, 4:5, 9:16, 16:9, 1.91:1) are produced from the **approved** plate by re-framing/outpainting edit calls, with text and logo layers re-laid out deterministically (ADR-0013).

### Consequences

- Good, because routing is explainable, testable and cheap to change.
- Good, because both providers are exercised in production, so failover is real, not theoretical.
- Good, because per-concept cost is predictable enough to quote at Gate 1.
- Bad, because the table encodes judgements that will drift as models change; evals must re-validate it each time a provider ships a new model.
- Bad, because two renderers per spec (ADR-0012) to maintain.

### Confirmation

- Router unit tests: every `purpose` × feature combination resolves; ceilings are never exceeded by any route.
- Eval slice per use case row (golden set, ADR-0011) reporting QA pass rate and human preference per provider; routing changes require an eval report in the PR.
- Metering dashboard: actual vs estimated cost per concept; alert when p90 exceeds the ceiling.

## Pros and cons of the options

### Rule table routing (chosen)

- Good, because deterministic, explainable, budget-aware.
- Bad, because needs periodic re-tuning.

### Single provider

- Good, because one renderer, one contract.
- Bad, because we lose the other model's strengths and our only fallback.

### Best-of-both on every image

- Good, because highest expected quality.
- Bad, because roughly doubles image spend for every concept; reserve this for Gate 2 "give me more options" requests.

### LLM chooses model

- Bad, because the choice is a stable function of spec features; an LLM adds cost, variance and no information.

## Revisit triggers

- A new model generation from either provider (re-run eval slices).
- One provider wins every slice by a clear margin, or pricing changes by > 30 %.
- A third provider (e.g. an open-weights model via an aggregator) beats both on a slice at lower cost.

## More information

- Vendor facts (checked 2026-11-05 via secondary sources, to be verified against official docs before implementation): Google lists Gemini 3 Pro Image ("Nano Banana Pro") and Gemini 3.1 Flash Image ("Nano Banana 2") as generally available via the Gemini API; OpenAI's GPT Image line has had several releases. Exact IDs and prices go in config.
