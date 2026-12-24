---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0003, ADR-0005, ADR-0006, ADR-0012, ADR-0025, ADR-0026]
---

# ADR-0011: Prompts as versioned code, prompt registry and eval-gated promotion

> **Implementation:** ✅ Completed: registry, CI version check and eval harness; golden set of ten `brand_interpret` sites and five `brief_extract` cases, measured on demand (ADR-0076); a pairwise LLM judge against a baseline run, position-randomised, from another model family, with a human spot-check of a tenth and agreement tracked; `python -m athena.prompts.promote` clears a candidate only when an eval report shows that version was measured and every case passed (and, for a replacing version, a non-inferior pairwise judgement), writes `status: active` with `eval_run`, `eval_score` and `promoted_on` into its front-matter, and the deploy sync stores them in `prompt_version`. No prompt has been promoted yet: that waits on paid runs, which run on demand (ADR-0076) (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0076](0076-evals-run-on-demand.md) (2026-11-08).** Paid eval suites run on demand only (`--spend`, or the manual `evals` workflow), never in CI or nightly. A prompt change's pull request names the on-demand run that measured it.

## Context and problem statement

Athena's quality lives largely in prompts: system/role prompts per skill, the PromptSpec compiler, renderers and critic rubrics. Prompts will change constantly. We need to decide where prompts live, how they are versioned and referenced from provenance, and what evidence is required before a new version reaches users.

## Decision drivers

- Reproducibility: provenance must point at the exact prompt text that produced an artifact.
- Safety of change: a "better" prompt for one brand often regresses others.
- Reviewability: prompt changes should be code-reviewed like code.
- Evals must be cheap enough to run on every prompt PR.
- Websites change; evals must run against frozen inputs.

## Considered options

1. **Prompts as files in the repo (source of truth), synced to a DB registry at deploy; golden eval set with frozen snapshots; promotion gated by eval results in CI.**
2. Prompts in a hosted prompt-management product, edited in its UI.
3. Prompts as Python string constants, no registry.

## Decision outcome

**Chosen option 1.**

### Three kinds of prompts

| Kind | Where | Versioned as |
|---|---|---|
| **Role/system prompts** per skill (brand interpret, planner, copywriter, humaniser, compiler, critic rubrics, research synthesis) | `prompts/<skill>/<name>.md` with YAML front-matter | `name@MAJOR.MINOR` in front-matter |
| **PromptSpecs** (structured, per asset) | artifacts (ADR-0012) | artifact versions |
| **Renderers** (PromptSpec → provider payload) | `athena/renderers/*.py` | `RENDERER_VERSION` constant per renderer |

Brand constraints are not prompts: they are injected mechanically from the BrandKit (ADR-0012).

### Prompt file format

```markdown
---
name: plan.concepts
version: 3.1
status: active          # draft | candidate | active | retired
tier: T1                # ADR-0006
output_schema: ConceptSetV2
inputs: [CompanyProfile, BrandKit, ResearchBrief, Brief]
eval_suite: plan_concepts
owner: cchacons
---
<system prompt body with {{ placeholders }} filled by build_context>
```

- **Registry** table `prompt_version(name, version, body_sha256, body, status, eval_run_id, eval_score, promoted_at, promoted_by)` is populated from the repo at deploy; production reads the registry, never the filesystem. Provenance stores `name@version` and the body hash.
- Exactly one `active` version per name per environment. A `candidate` may be served to a configurable % of internal/test tenants for shadow comparison.

### Golden eval set

- **~10 real SME websites × 3 campaign goals = ~30 cases**, chosen to span verticals (F&B, beauty/wellness, B2B services, e-commerce retail, education/tuition, property/home services, fitness, clinics), site builders (Wix, Shopify, WordPress, custom) and data richness (with/without socials, with/without competitors' ads).
- Each case freezes its inputs: `CrawlSnapshot`, research `Source`s and uploaded assets, so evals are reproducible after the live sites change. Re-snapshot quarterly as a new eval set version.
- Hand-labelled references where objective (BrandKit colours/fonts/logo, CompanyProfile facts) and rubrics where subjective.
- Permission: sites are either public pages of design partners who consented, or public sites used only internally for evaluation; never shown in marketing.

### Graders per step

1. **Schema + semantic validators** (pass/fail) — always.
2. **Deterministic metrics** (palette ΔE, verbatim quote rate, citation validity, lint hits, OCR accuracy).
3. **LLM judge** with written rubrics, **pairwise against the active version**, position-randomised, judge from a different model family than the generator where possible.
4. **Human spot-check** of 10 % of pairwise judgements each promotion, to keep the judge calibrated (agreement tracked).

### Promotion rule

A prompt (or model config, ADR-0006, or renderer) version is promoted to `active` only if, on its eval suite:
- validator pass rate is ≥ the active version's,
- no deterministic metric regresses beyond its tolerance (set per metric),
- pairwise win rate vs active ≥ 50 % (non-inferior) — ≥ 55 % if the change increases cost,
- cost per case does not rise by > 15 % without explicit sign-off.

CI runs the step's eval suite on PRs that touch `prompts/`, `renderers/`, `config/models.yaml` or routing configs, and posts the report to the PR. Promotion is a merge plus registry status change, recorded with the eval run id.

### Consequences

- Good, because every prompt change is reviewed, measured and traceable from any artifact.
- Good, because frozen snapshots make "did this get better?" answerable.
- Bad, because eval runs cost money (estimate US$5–30 per full-suite run); suites are per-step to keep PR runs small, with a nightly full run.
- Bad, because LLM judges drift; human spot-checks are a recurring chore.

### Confirmation

- CI fails if a prompt file changes without a version bump.
- CI fails if a PR changes a prompt/model/renderer without an attached eval report.
- Startup check: every step's configured prompt name has exactly one `active` version.

## Pros and cons of the options

### Repo files + registry + CI evals (chosen)

- Good, because prompts get code review, diffs and the same deploy path as code.
- Bad, because non-engineers editing prompts need a Git workflow (acceptable for our team size).

### Hosted prompt management

- Good, because friendly UI and built-in versioning.
- Bad, because the source of truth leaves the repo, prompt and code changes can't be reviewed atomically, and adds a vendor processing our prompts and eval data. May still be used for *viewing traces* (ADR-0021).

### String constants

- Bad, because no registry, weak provenance and no promotion workflow.

## Revisit triggers

- Non-engineering prompt authors join and Git becomes the bottleneck — add an internal editor that writes PRs.
- Eval cost > 10 % of LLM spend.
