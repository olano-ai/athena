---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0003, ADR-0004, ADR-0011, ADR-0014, ADR-0020, ADR-0023]
---

# ADR-0006: LLM provider strategy — step-level model tiers, native structured output, eval-verified fallback

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0059](0059-free-tiers-first-and-provider-training-allowed.md) (2026-11-08).** Providers may train on what we send them, and free tiers come first where one exists, with paid models as fallbacks. A client workspace can forbid training for its own calls.

> **Amended by [ADR-0053](0053-provider-credentials-and-model-choice-in-the-console.md) (2026-11-07).** In development, model routing is chosen per task type in the console from a priced catalogue.

> **Amended by [ADR-0047](0047-generation-providers-revised.md) (2026-11-07).** Google is also an image-generation vendor (Nano Banana Pro through the Gemini API). The critic rule extends: Nano Banana images are judged by a V-tier model that is not from Google.

## Context and problem statement

Text and vision-reasoning steps (extraction, research synthesis, planning, copy, humanisation, PromptSpec compilation, critic) need LLMs. Which providers and models, how is the model for each step chosen, how do we get reliable structured output, and what happens when a provider fails?

## Decision drivers

- Quality per dollar differs by task; one model for everything overpays or underperforms.
- Structured output must validate against Pydantic schemas (ADR-0004) with minimal repair.
- Provider outages and rate limits must not stall runs for hours.
- The critic must not grade its own family's work (self-preference bias).
- Model churn is fast; model IDs and prices change monthly.
- Customer data must not be used for provider training (ADR-0023).

## Considered options

1. **Step-level tier assignment across ≥ 2 providers, chosen by evals, behind a thin internal `llm` gateway; native structured output; fallback only to eval-verified alternates.**
2. **Single provider for all text steps.**
3. **External routing service** (e.g. OpenRouter / a hosted LLM gateway) choosing models dynamically.

## Decision outcome

**Chosen option 1.**

### Tiers

| Tier | Used by | Characteristics |
|---|---|---|
| **T1 — reasoning** | research synthesis, campaign planning/concepts, claims check, critic adjudication | highest-quality reasoning, long context, vision |
| **T2 — workhorse** | BrandKit judgement fields, PromptSpec compilation, copy drafting, humanisation rewrite, QA fix patches | strong instruction following and structured output at moderate cost |
| **T3 — fast** | classification, dedup, lint-adjacent scoring, research loop tool-selection turns | low latency, low cost |
| **V — vision critic** | brand adherence, AI-slop and concept-fidelity rubrics on generated assets | vision; **must be a different model family from the image generator being judged** |

- **Each step declares a tier, not a model.** `config/models.yaml` maps `(step, tier) → primary {provider, model_id, params}` and an ordered list of `fallbacks`. Model IDs live only there.
- **Initial assignment** (to be confirmed by the Phase 0 eval baseline): Anthropic Claude models as primary for T1/T2 (strong long-form writing and instruction following matter most for copy and planning), a Google Gemini Flash-class model as primary for T3 and bulk screenshot understanding (cost and multimodal throughput), OpenAI as a cross-provider fallback for T1/T2. For **V**, the critic uses a Claude vision model for Gemini- and OpenAI-generated images by default, satisfying the different-family rule.
- **Changing a step's model is a config change gated by evals** exactly like a prompt change (ADR-0011): run the golden set, compare, promote.

### Structured output

- Use each provider's **native schema-constrained output** (JSON Schema / strict tool-input schemas) with the Pydantic-exported schema.
- Validate with Pydantic, then semantic validators (e.g. "every quote appears verbatim in the crawl", ADR-0009). On failure: **one repair call** (ADR-0003).
- Schemas are designed for LLM-friendliness: shallow nesting, explicit enums, `max_length` on strings, no optional-heavy unions.

### Gateway

- A thin internal module `athena.llm` (our code, ~500 lines) wraps official provider SDKs: request shaping per provider, structured output, retries with jittered backoff on 429/5xx, prompt-caching hints, metering hook (ADR-0020), tracing (ADR-0021).
- We do **not** adopt a heavy framework (LangChain, LlamaIndex). A light adapter library (e.g. LiteLLM) may be used *inside* the gateway if it saves time, but nothing outside `athena.llm` imports a provider SDK or adapter directly.

### Fallback policy

- Fallback triggers only on **provider faults**: timeouts, 5xx, 429 after retry budget, or provider-declared outage. It never triggers on validation failure (that is a prompt/schema problem, not a provider problem).
- Only models that passed the step's eval threshold may be listed as fallbacks. Provenance records the model actually used.
- A circuit breaker per `(provider, model)` opens after repeated faults and routes to fallback for a cool-down period.

### Data handling

- Use API endpoints/terms where inputs are not used for training; enable zero-data-retention options where offered for the account tier. Record this per provider in `docs/` when contracts are signed (ADR-0023).

### Consequences

- Good, because each step pays for the capability it needs; cost is tunable per step.
- Good, because a provider outage degrades to a verified alternate instead of stalling gates.
- Good, because model upgrades are routine, measured config changes.
- Bad, because prompts may need per-provider variants for the fallback to meet thresholds; we keep these to a minimum and evaluate both.
- Bad, because two or three provider contracts, keys, quotas and billing relationships to manage.

### Confirmation

- CI check: no import of provider SDKs outside `athena/llm/` and `athena/tools/` (image/video providers).
- Eval report per step lists primary and each fallback's score; a fallback below threshold fails CI for `models.yaml`.
- Critic config validator rejects a V-tier model whose family matches the generator under review.

## Pros and cons of the options

### Tiered multi-provider (chosen)

- Good, because best quality per dollar and resilience.
- Bad, because more configuration and eval surface.

### Single provider

- Good, because simplest contracts and prompts.
- Bad, because single point of failure; critic self-grading bias; we already depend on Google and OpenAI for images, so "single provider" would not reduce vendor count anyway.

### External routing service

- Good, because one key and dynamic routing.
- Bad, because another processor of customer data, less control over structured-output features and caching, and routing decisions outside our eval loop.

## Revisit triggers

- A single model family dominates every tier in evals by a wide margin at lower cost.
- Data-residency requirements force a specific provider/region.
- Provider structured-output guarantees make the repair call redundant.

## More information

Specific model IDs are deliberately absent from this ADR. They are chosen by the Phase 0 eval baseline and kept in `config/models.yaml`.
