---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
related: [ADR-0001, ADR-0005, ADR-0013, ADR-0016, ADR-0020, ADR-0028, ADR-0030, ADR-0032, ADR-0034]
---

# ADR-0031: Change propagation — mark downstream work out of date, preview cost, regenerate selected or all

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0063](0063-campaign-planning-workspace.md) (2026-11-08).** Out-of-date marking and selective regeneration extend to every plan step: editing or regenerating a step marks later steps out of date, and staff can regenerate one step, one item, or a step and everything after it.

> **Amended by [ADR-0040](0040-layout-kits.md) (2026-11-07).** A layout kit change re-lays out composited assets for free and never regenerates plates.

## Context and problem statement

Customers change things after work exists: a brand colour, a product photo, a concept's headline, the strategy. Because artifacts are immutable and linked by lineage (ADR-0001, ADR-0005), we can tell exactly which later artifacts were built from the old version. What should happen to them?

## Decision drivers

- Never spend budget, or a connected account's allowance, without a person seeing the cost first (ADR-0020, ADR-0028, ADR-0032).
- One click for customers who simply want everything updated.
- Approved and exported work must never be silently replaced.
- Avoid over-reacting: not every change invalidates everything downstream.

## Considered options

1. **Mark affected work out of date; show what is affected and what regenerating would cost; let the customer regenerate selected items or everything with one "Regenerate all" button.** Free, deterministic updates are applied automatically.
2. Regenerate everything automatically.
3. Do nothing; changes apply only to new work.

## Decision outcome

**Chosen option 1**, the product owner's choice, plus a **"Regenerate all"** button.

- **Impact analysis.** On a new version of an upstream artifact, the orchestrator walks lineage edges and applies **field-level impact rules** (in `config/impact_rules.yaml`), for example:

| Change | Becomes out of date | Not affected |
|---|---|---|
| BrandKit palette / visual DNA | PromptSpecs, plates, assets | Concepts, copy |
| BrandKit tone of voice | on-asset copy, PostCopy | images |
| Logo file, font, on-asset text edit | **nothing**: composited layers re-render automatically at no generation cost (ADR-0013) | plates |
| OfferingKit photos or must-show details | PromptSpecs and assets featuring that offering | others |
| Strategy or calendar | concepts in affected slots and everything below them | other slots |
| Concept (hook, angle, format) | its PromptSpecs, assets, PostCopy | other concepts |

- **Free, deterministic updates** (re-layout, re-composite, copy re-lint) are applied automatically as new versions, with a notice. Anything with generation cost is only **marked**.
- **Review panel.** Out-of-date items get a badge. A panel lists them grouped by cause, with per-item and total estimates (split by funding source, ADR-0028). Actions:
  - **Regenerate selected**
  - **Regenerate all**: one button, shows the total, one confirmation, checks the budget once, then queues everything
  - **Keep as is**: dismiss the badge, recorded with reason
- **Nothing is overwritten.** Regeneration creates new versions; previous versions stay available and exported packages stay as they were.
- **Always-on** (ADR-0029): library changes apply to future months automatically. Past and current months are only marked, never regenerated without a click.
- Regenerated items pass QA (ADR-0014) and reappear at Gate 2 for selection, unless auto mode (ADR-0034) covers them.

### Consequences

- Good, because customers stay in control of spend, and the one-button path stays simple.
- Good, because free updates (logos, fonts, text) feel instant.
- Bad, because impact rules must be maintained as artifacts evolve; a wrong rule either over-flags (annoying) or under-flags (stale work goes out).
- Neutral, a staleness index on lineage edges is needed for fast impact queries.

### Confirmation

- Tests per impact rule with fixture lineages; property test: no paid regeneration without a confirmation record.
- Product metric: share of out-of-date items resolved within 7 days; how often "Regenerate all" is used versus selective regeneration.

## Pros and cons of the options

### Mark + preview + regenerate selected/all (chosen)

- Good, because it is safe on spend and still one click away from "update everything".

### Automatic regeneration

- Bad, because it can spend budget or a connected account's allowance without warning, and may replace work the customer liked.

### Do nothing

- Bad, because silently inconsistent campaigns (old colours next to new ones).

## Revisit triggers

- Most customers always press "Regenerate all": offer an "auto-regenerate within a budget" setting under auto mode (ADR-0034).
