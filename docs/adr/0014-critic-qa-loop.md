---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0003, ADR-0006, ADR-0007, ADR-0008, ADR-0012, ADR-0013, ADR-0024]
---

# ADR-0014: Automated critic/QA loop — layered checks, actionable defects, two self-correcting retries

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0037](0037-supplied-media-plates.md) and [ADR-0038](0038-multi-frame-formats.md) (2026-11-07).** Supplied plates skip the AI-look, anatomy, pseudo-logo and product-drift checks and treat palette distance as advisory. A set-level continuity check (`qa.continuity`) flags outlier frames.

## Context and problem statement

Generated images frequently fail in ways that are obvious to a marketer: off-palette colours, garbled text, anatomical errors, plastic "AI look", the product shape altered, claims that the business cannot support. Showing those to users at Gate 2 wastes their time and erodes trust. We need an automated QA step that decides pass/fail, explains failures in a machine-actionable way, and drives a bounded fix loop.

## Decision drivers

- Catch defects before users see them, at a cost well below one regeneration.
- Defects must be actionable by the fix step (ADR-0012 field patches), not vague prose.
- Avoid self-grading bias (ADR-0006).
- Bounded: at most 2 fix attempts (ADR-0003).
- Calibrated: thresholds must match human judgement, not the critic's taste.

## Considered options

1. **Layered critic: deterministic checks first (cheap, objective), then a vision-LLM rubric, then a claims check; structured `QAReport` with typed defects; fix step patches the PromptSpec or chooses an edit call; max 2 retries.**
2. Single vision-LLM "is this good?" score with free-text feedback.
3. No automated QA; rely on Gate 2.

## Decision outcome

**Chosen option 1.**

### Checks (in order; stop early on hard fails to save cost)

| # | Check | Method | Type |
|---|---|---|---|
| 1 | **Technical** | resolution, aspect ratio, file integrity, provider safety flags | deterministic, hard |
| 2 | **Palette distance** | dominant colours (k-means, CIELAB) of plate vs BrandKit palette; score = area-weighted min CIEDE2000; also "forbidden colour" proportion | deterministic, soft threshold |
| 3 | **Text accuracy** (only `in_image` text) | OCR (PaddleOCR or provider OCR) vs intended copy; normalised edit distance must be 0 for headline/CTA | deterministic, hard |
| 4 | **Reference fidelity** (product refs) | embedding similarity + keypoint/shape comparison of product region vs reference photo | deterministic, soft |
| 5 | **Composition safety** | safe zones empty enough for composited layers (edge/saliency density) | deterministic, soft |
| 6 | **Vision rubric** | V-tier model (different family from generator) scores: brand adherence vs visual DNA + reference screenshots; concept fidelity; **AI-slop aesthetic** (waxy skin, malformed hands/eyes, melted objects, nonsense micro-text, over-smoothing, generic stock look, uncanny symmetry); pseudo-logos; integration of composited layers (after compositing) | LLM, scored 1–5 per criterion with evidence |
| 7 | **Claims check** | on-asset copy + caption claims vs CompanyProfile facts whitelist and ad-compliance rules (ADR-0024) | T1 LLM entailment + rules, hard |

Thresholds live in `config/qa.yaml` (versioned). Initial: palette score ≤ ΔE 12 (soft), vision criteria ≥ 3/5 each and mean ≥ 3.6, claims: zero unsupported claims.

### QAReport

`QAReport` artifact per asset attempt: per-check score, pass/fail, and a list of **typed defects**:

```python
class Defect(BaseModel):
    code: Literal["off_palette", "text_mismatch", "anatomy", "product_drift", "ai_look",
                  "pseudo_logo", "cluttered_safe_zone", "off_concept", "unsupported_claim", "safety"]
    severity: Literal["minor", "major", "blocker"]
    region: BBox | None
    evidence: str            # short, specific
    fix_hint: FixHint        # typed suggestion: spec_patch | inpaint_region | switch_provider | rewrite_copy | escalate
```

### Fix loop

- `qa.fix` maps defects to actions: deterministic mapping first (e.g. `off_palette` → strengthen palette terms + add palette reference swatch; `cluttered_safe_zone` → composition patch; `anatomy` in a small region → inpaint edit call), a T2 LLM patcher only for `off_concept`/`ai_look`. `unsupported_claim` → copy rewrite through the humaniser + claims check (ADR-0015), never an image retry.
- **Max 2 fix attempts** per asset. Attempt 2 may switch provider (ADR-0007). After that: the best-scoring attempt goes to Gate 2 marked **`needs_attention`** with its defects visible. Blocker defects (safety, unsupported claims) are never shown as candidates.
- Every attempt is a new `Asset` version linked to the previous attempt and its `QAReport`, so the history is inspectable.

### Calibration

- Phase 2 builds a labelled set: ≥ 300 generated assets rated pass/fail by humans (team + design partners), with defect labels.
- Target: critic pass/fail agreement with human majority ≥ 80 %, false-pass rate on blockers ≤ 2 %. Thresholds are tuned on this set and re-checked whenever the V-tier model or rubric changes (ADR-0011).
- Gate 2 user actions (rejections with reasons) feed back as new labels (ADR-0026).

### Consequences

- Good, because cheap deterministic checks catch many defects before any LLM spend.
- Good, because typed defects make fixes targeted and measurable (fix success rate per defect code).
- Good, because users see fewer, better candidates and know when something needs their eye.
- Bad, because vision rubrics are subjective and drift; calibration is ongoing work.
- Bad, because QA adds latency (~10–30 s per image) and cost (~US$0.01–0.03 per image).

### Confirmation

- Dashboards: pass rate at attempt 0/1/2, fix success by defect code, `needs_attention` rate, critic-human agreement on Gate 2 decisions.
- Unit tests for deterministic checks with fixture images; rubric prompt under eval suite `qa_critic`.

## Pros and cons of the options

### Layered critic (chosen)

- Good, because objective where possible, subjective only where necessary, and actionable.
- Bad, because more components.

### Single LLM score

- Good, because simple.
- Bad, because poor at exact checks (OCR, colour), feedback not actionable, and noisy.

### No automated QA

- Bad, because users would triage garbage; also no data to improve routing and prompts.

## Revisit triggers

- Critic agreement < 70 % after two calibration rounds.
- QA cost > 25 % of generation cost per asset.
