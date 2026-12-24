---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0003, ADR-0009, ADR-0011, ADR-0014, ADR-0024]
---

# ADR-0015: Copy humanisation — lint → brand-anchored rewrite → re-check, never changing claims

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0048](0048-higgsfield-studio-presets-and-batches.md) (2026-11-07).** Ads Studio angle and copy output is an eval benchmark for the humanisation metrics. It is not used in production copy.

> **Amended by [ADR-0041](0041-multilingual-copy.md) (2026-11-07).** Lint packs are per locale; the humanisation rewrite runs only for locales with a reviewed pack. Copy in other languages is adapted from the source copy by `copy.localise` with claims carried by id.

## Context and problem statement

Headlines, captions, CTAs and on-asset text written by LLMs tend toward recognisable "AI slop": stock openers ("In today's fast-paced world"), inflated verbs ("elevate", "unlock", "revolutionise"), tricolons, rhetorical questions, em-dash chains, emoji spam, generic benefit lists. SME owners and their customers notice, and it undermines the product. The brief requires a dedicated humanisation pass. We need to define what it is, where it runs and how we measure it.

## Decision drivers

- Copy must sound like *this* brand, not like a generic marketer or a generic LLM.
- Humanisation must never introduce or alter factual claims.
- Measurable: we need a metric better than "feels human".
- Locale: Singapore English (British spelling, local references) by default; any English-first market by config.

## Considered options

1. **Three-stage pass: deterministic lint → brand-anchored rewrite (T2, single call) → re-lint + claims check; applied at concept time (pre-Gate 1) and on every user-requested copy change.**
2. Write copy with a strong "sound human" system prompt only.
3. Use third-party "AI-detector"/"humaniser" services.

## Decision outcome

**Chosen option 1.** The `copy.humanise` step runs after `plan.concepts` and before Gate 1, so users approve concepts with final-quality copy.

### Stage 1 — lint (deterministic)

`athena.copylint` with versioned rule packs:
- **Banned/flagged phrases** (stock openers, inflated verbs, clichés) — list maintained in `config/copylint/*.yaml`, per locale.
- **Structural tells**: tricolon density, em-dash count, rhetorical-question openers, exclamation density, emoji count by channel, sentence-length uniformity (low variance), title-case abuse, "not just X, but Y" patterns.
- **Channel constraints**: character limits per placement (e.g. Meta primary text, headline; Google RSA headlines 30 chars, descriptions 90), CTA vocabulary allowed by platform.
- **Locale**: spelling variant (en-SG/en-GB vs en-US), currency/date formats, local terms. Light Singlish only if the BrandKit tone explicitly includes it.
- Output: list of hits with spans and rule ids.

### Stage 2 — brand-anchored rewrite (T2 single call)

- Context (`build_context`): the copy + lint hits + **BrandKit tone descriptors and verbatim quoted examples** (ADR-0009) + audience + channel limits + the **claims list** the copy is allowed to make.
- Output schema: rewritten copy per field + for each field a `claims_used` list referencing CompanyProfile fact ids.
- Instruction is to fix lint hits and match the brand's own register, *not* to add facts, numbers, offers or superlatives.
- Several alternatives per headline (3) are produced so Gate 1 can offer choice without extra calls.

### Stage 3 — re-check

- Re-run lint: any remaining **hard** rule hits → one repair call; then accept with flags.
- **Claims check** (ADR-0024): every claim in the rewritten copy must map to a whitelisted CompanyProfile fact; new numbers/superlatives not in the source copy are rejected.
- Score recorded: `lint_hits_before/after`, `brand_voice_score` (LLM judge pairwise vs original in evals only, not in production).

### Measurement

- Eval suite `copy_humanise` (ADR-0011): pairwise human preference vs un-humanised copy (target ≥ 70 % preference), lint hit reduction (target ≥ 90 % of hard hits removed), zero new unsupported claims.
- We **do not use AI-text detectors** as a metric or a product feature: they are unreliable and optimising against them degrades writing.

### Consequences

- Good, because the most recognisable tells are removed deterministically and measurably.
- Good, because the brand's own words anchor the voice, which generalises across verticals.
- Good, because claims are protected by construction.
- Bad, because lint lists need ongoing curation as model writing habits shift; lists are versioned and evaluated like prompts.
- Bad, because one extra T2 call per concept (~US$0.01–0.03).

### Confirmation

- Golden-set eval thresholds above in CI for changes to the humaniser prompt or lint packs.
- Production metric: Gate 1 copy edit rate (lower is better) and edit distance of user edits.

## Pros and cons of the options

### Lint → rewrite → re-check (chosen)

- Good, because deterministic where possible, measurable, claim-safe.
- Bad, because rule maintenance.

### Prompt-only

- Good, because zero extra steps.
- Bad, because models drift back to their defaults, and there is no measurement.

### Third-party humanisers/detectors

- Bad, because opaque, sends client copy to another processor, and optimises for a detector rather than readers.

## Revisit triggers

- Gate 1 copy edit rate stays > 40 % of concepts after two iterations of the humaniser.
