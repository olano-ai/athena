---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0005, ADR-0011, ADR-0014, ADR-0016, ADR-0018, ADR-0019, ADR-0032]
---

# ADR-0026: Performance feedback loop and compounding prompt library (deferred, interfaces reserved now)

> **Implementation:** ✅ Completed: what it decides for now (`asset_external_ref` reserved on every asset, so performance can attach later); its loop and prompt library are a separate ADR in Phase 6 (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0043](0043-scheduling-and-publishing.md) (2026-11-07).** `asset_external_ref` is written by the publishers from Phase 4, so performance ingestion can join on real post ids.

> **Amended by [ADR-0032](0032-internal-agency-tool-scope.md) (2026-11-07).** Learning across the agency's clients shares patterns only, never one client's specifics.

## Context and problem statement

The long-term moat is learning what works: which angles, formats, styles and prompt patterns win approval at the gates and perform in market (CTR, CPA). The brief places this "later". The decision now is how much to build now so that later learning is possible, without building an ML system prematurely.

## Decision drivers

- Data we fail to capture now cannot be recovered later.
- Avoid premature complexity before product–market fit.
- Cross-tenant learning must respect isolation and consent (ADR-0019).

## Considered options

1. **Capture signals now (gate decisions, edits, QA outcomes, export events) in structured form; defer performance ingestion and the library to a later phase with its own ADR.**
2. Build the full feedback loop (ad-platform integrations, attribution, retrieval-augmented prompt library) now.
3. Defer everything.

## Decision outcome

**Chosen option 1.**

### Now (Phases 1–3)

- `GateDecision` captures per-item decision, reason codes, comments, edit diffs (ADR-0016).
- `QAReport` defects and fix outcomes (ADR-0014).
- `ExportPackage` records which assets were exported for which placement.
- Every asset has stable ids and provenance that let us later join performance data back to concept → spec → prompt version → model.
- An `asset_external_ref` table is reserved for mapping our asset ids to ad-platform creative ids.

### Later (Phase 6, separate ADR)

- **Performance ingestion**: pull metrics from Meta/Google ad accounts the customer connects (read-only OAuth), or CSV upload.
- **Prompt library**: curated, versioned `PatternCard`s (angle/format/style/spec fragments with evidence of wins), per workspace first; **cross-tenant only aggregated and de-identified, with opt-out**. Retrieved into `build_context` for planning and compilation as typed fields, never free-form "memories".
- Library changes go through the same eval gating as prompts (ADR-0011).

### Consequences

- Good, because no lost data; low cost now.
- Good, because later learning plugs into existing typed context assembly.
- Bad, because some schema fields may turn out unnecessary.

### Confirmation

- Phase 3 exit criteria include: 100 % of gate actions recorded with reason codes where given; provenance join from an exported asset to its prompt versions works in a SQL query.

## Pros and cons of the options

### Capture now, build later (chosen)

- Good, because cheap insurance.

### Build now

- Bad, because no customers or performance data yet to justify it.

### Defer everything

- Bad, because irrecoverable loss of early signals.

## Revisit triggers

- ≥ 50 active workspaces exporting regularly, or design partners asking for performance insights.
