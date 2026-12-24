---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0005, ADR-0007, ADR-0008, ADR-0011, ADR-0013, ADR-0014]
---

# ADR-0012: PromptSpec as the only generation contract; pure per-model renderers; mechanical brand injection

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0048](0048-higgsfield-studio-presets-and-batches.md) (2026-11-07).** `PromptSpec.purpose` gains `preset` and `batch`, with a typed `preset` block (family, preset id, product and person references) for Higgsfield Marketing Studio Image presets and Ads Studio batches.

> **Amended by [ADR-0047](0047-generation-providers-revised.md) (2026-11-07).** `render_nano_banana` targets the Gemini API. Higgsfield catalogue models have their own renderers (`render_higgsfield_<model>`), and a transport carries the rendered payload.

> **Amended by [ADR-0037](0037-supplied-media-plates.md) and [ADR-0038](0038-multi-frame-formats.md) (2026-11-07).** For supplied plates only the layout-related fields of a PromptSpec are used, and `references` carries the supplied file with role `plate`. Frames after the first receive a `continuity` reference injected mechanically.

## Context and problem statement

Each approved concept must become concrete generation requests for different models (Nano Banana tiers, GPT Image, several video models via Higgsfield). Each model has quirks: prompt phrasing that works, reference image limits and roles, aspect-ratio and resolution parameters, negative prompting support, edit/mask semantics. If an LLM writes model-specific prompt text, model quirks leak into the LLM step, prompts become untestable, and switching models means re-prompting. How do we separate *what* to generate from *how* to ask a particular model?

## Decision drivers

- Switching or adding a model must not require changing LLM prompts.
- Brand constraints (palette, logo rules, forbidden elements) must be applied every time, identically.
- QA fixes (ADR-0014) must be able to patch specific fields, not rewrite prose.
- Rendered payloads must be snapshot-testable.

## Considered options

1. **Structured `PromptSpec` artifact compiled by an LLM step; brand constraints merged mechanically; pure per-model renderer functions.**
2. LLM writes the final model prompt directly, one call per model.
3. Fixed prompt templates with slot filling, no LLM compilation.

## Decision outcome

**Chosen option 1.**

### PromptSpec (abridged schema)

```python
class PromptSpec(BaseModel):
    kind: Literal["image", "video"]
    purpose: Literal["draft", "final", "keyframe", "edit", "reframe"]
    concept_id: UUID                          # pinned Concept artifact
    aspect_ratio: Literal["1:1","4:5","9:16","16:9","1.91:1"]
    subject: Subject                          # what/who, product refs by id
    scene: Scene                              # setting, props, time of day, location cues
    composition: Composition                  # framing, camera angle, focal length, negative space zones
    lighting: Lighting
    style: Style                              # medium, art direction, references (by id + role)
    references: list[ReferenceImage]          # blob refs with role: product | style | layout | person | keyframe
    text_mode: Literal["composited", "in_image", "none"]   # ADR-0013
    text_layers: list[TextLayer]              # copy + hierarchy; rendered by compositor unless in_image
    safe_zones: list[Zone]                    # where text/logo will be composited; keep clear
    brand: BrandConstraints                   # injected, never LLM-authored (see below)
    avoid: list[str]                          # short negative constraints
    motion: Motion | None                     # video only: camera move, subject action, pacing, duration_s
    seed: int | None
```

- All string fields are short and bounded (`max_length`), so the spec is a set of decisions, not a prose prompt.
- **`spec.compile`** (T2 LLM step) maps `Concept + BrandKit + Brief references` → `PromptSpec`s (one per aspect ratio/purpose). It never sees model names.

### Brand injection (mechanical)

`BrandConstraints` is computed by a deterministic function `brand_constraints(brand_kit, concept)`:
- palette as named hex values with roles and target proportions,
- visual DNA descriptors (from BrandKit, verbatim),
- do/don't rules mapped to `avoid` and style terms,
- logo and text handling (always composited unless the concept requires a physical-world logo, e.g. on a product package from a reference photo),
- reference images registered in BrandKit (product photos, brand imagery) with roles.

The compiler's output schema **has no `brand` field**; the step merges `BrandConstraints` after the LLM call. The LLM cannot omit or alter brand rules.

### Renderers

- One **pure function per target**: `render_nano_banana(spec, model_cfg)`, `render_gpt_image(spec, model_cfg)`, `render_higgsfield_<model>(spec, model_cfg)` → a provider request object (prompt text, reference ordering, parameters).
- Renderers are deterministic: same spec + config → byte-identical payload. They encode model quirks (phrasing order, how to describe reference roles, max references, supported aspect ratios and mapping to nearest supported size + crop, how to express "keep this area empty").
- Each renderer has `RENDERER_VERSION`; provenance records it. Renderer changes are eval-gated like prompts (ADR-0011).
- If a spec cannot be faithfully rendered for a model (e.g. too many references), the renderer raises `Unrenderable(reason)` and the router (ADR-0007) picks the alternate.

### Consequences

- Good, because adding a model is "write a renderer + eval", with no LLM prompt changes.
- Good, because QA fixes become field-level patches (e.g. `composition.negative_space = "top third"`), diffable between attempts.
- Good, because brand rules are guaranteed present in every request.
- Bad, because a structured spec can under-express subtle art direction that free text could carry; mitigated by `style` fields and reference images, monitored via evals.
- Bad, because the PromptSpec schema becomes a central contract whose changes ripple to all renderers.

### Confirmation

- Snapshot tests: fixture specs × every renderer → committed payloads; diffs reviewed in PRs.
- Property test: every renderer output includes all palette entries and all `avoid` items in some form.
- Lint: renderer modules may not import `athena.llm`.

## Pros and cons of the options

### PromptSpec + renderers (chosen)

- Good, because model-agnostic, testable, patchable.
- Bad, because more schema design up front.

### LLM writes final prompts

- Good, because maximally expressive.
- Bad, because quirks and brand rules live in prompts, regressions are invisible, and model switches require prompt rewrites.

### Templates only

- Good, because fully deterministic.
- Bad, because cannot translate varied concepts into good scenes; the creative compilation step genuinely needs an LLM.

## Revisit triggers

- Evals show a consistent quality gap that only free-text art direction closes — consider adding a bounded `art_direction_note` field (≤ 300 chars) rather than abandoning structure.
