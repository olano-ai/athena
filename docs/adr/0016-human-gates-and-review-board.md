---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0001, ADR-0002, ADR-0005, ADR-0013, ADR-0014, ADR-0018, ADR-0020, ADR-0029, ADR-0033, ADR-0034]
---

# ADR-0016: Human gates as durable states with a review-board UX; per-item decisions

> **Implementation:** ✅ Completed: gates, per-item decisions, the review board, reject reasons, keyboard triage, reminder emails after 2 and 7 days (Resend, from the sender set in `ATHENA_EMAIL_FROM`) and archiving after 30 days idle, with Resume (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0062](0062-strategy-alignment-before-directions.md) and [ADR-0063](0063-campaign-planning-workspace.md) (2026-11-08).** A soft alignment gate comes before the directions, and the review board becomes a step workspace where every plan step can be reviewed, edited, generated and regenerated.

> **Amended by [ADR-0054](0054-brief-first-workflow-revision-rounds-and-two-ways-of-working.md) (2026-11-07).** Client decisions can also be recorded from email, documents or meetings (`channel` on `GateDecision`); client change requests are grouped into counted revision rounds with a per-client allowance.

> **Amended by [ADR-0049](0049-web-ui-stack.md) (2026-11-07).** The review board is built with shadcn/ui. Gate triage and the client review link work at iPhone width; the client review link is designed mobile first.

> **Amended by [ADR-0039](0039-post-copy-before-gate-1.md) and [ADR-0042](0042-internal-review-stage.md) (2026-11-07).** Gate 1 shows post copy per placement and approves it with the concept. Each gate has an `internal` stage and an optional `client` stage, recorded on the `GateDecision`; clients only ever see internally approved items.

> **Amended by [ADR-0029](0029-creative-strategy-content-calendar-and-planning-modes.md) (2026-11-07).** A **strategy pick** gate sits between the BrandKit check and Gate 1. Gate 1 shows the content calendar alongside concepts. Always-on campaigns run a monthly cycle with their own Gate 1 and Gate 2.

> **Amended by [ADR-0034](0034-gate-auto-mode.md) and [ADR-0033](0033-role-based-provenance-visibility.md) (2026-11-07).** Optional auto mode with guardrails. Estimates and costs are visible to agency staff only; client reviewers see sources and plain-language QA.

## Context and problem statement

Two human gates are central to the product: **Gate 1** (approve/reject/edit concepts before any generation spend) and **Gate 2** (pick/edit variants, derive aspect ratios, export). Gates may stay open for days, may involve several people (agency staff and their client), and must not block other concepts. We need to define gate semantics (granularity, edits, partial approval, timeouts), how decisions are recorded, and the UX model.

## Decision drivers

- No generation spend before Gate 1 approval; users see the estimated cost before approving.
- Decisions are per concept/asset, not all-or-nothing.
- Gates can stay open indefinitely without holding compute (ADR-0002).
- Agencies need an external client-approval step without giving clients full accounts.
- Edits must flow downstream as new artifact versions (ADR-0001, ADR-0005).

## Considered options

1. **Gates as orchestrator states; per-item `GateDecision` artifacts; review-board UX (cards, side-by-side, inline edit); optional lightweight BrandKit check.**
2. Chat-first review ("tell me what to change").
3. Run-level approve/reject only.

## Decision outcome

**Chosen option 1.**

### Gate model

- A gate is a run state (`awaiting_gate_1`, `awaiting_gate_2`) with **no running work**. The run advances when `GateDecision` artifacts are submitted.
- **Per-item decisions**: each `Concept` (Gate 1) or `Asset` (Gate 2) gets `approve | reject | edit | request_changes`, with optional comment. Approved items proceed immediately and independently; the user does not have to decide everything at once.
- **Edit** creates a new `Concept`/`Asset` version with `producer = human:<user_id>`. Concept copy edits re-run lint + claims check (ADR-0015) but not the rewrite. Asset text edits re-render composited layers only (ADR-0013).
- **Request changes** (free-text feedback) creates a bounded regeneration task for that item: at Gate 1 a replacement concept via `plan.revise` (single call); at Gate 2 an edit call or a fresh spec patch. Max 3 change requests per item before suggesting a manual edit.
- **Reject** with optional reason codes (off-brand, wrong message, quality, not relevant) feeds the feedback store (ADR-0026).
- **Cost pre-authorisation** at Gate 1: the board shows estimated credits per concept and total (images, optional video drafts); approving reserves credits (ADR-0020).

### Gates in sequence

| Gate | Blocks | Items | Actions |
|---|---|---|---|
| **BrandKit check** (soft) | planning (only if the user opted to review) | BrandKit fields, CompanyProfile facts | confirm / edit / upload missing logo or fonts / answer 3–5 questions. Auto-passes after the user clicks "continue" or immediately if they chose "don't ask me". |
| **Gate 1** | generation | Concepts (hook, angle, format, channel, aspect ratios, CTA, copy alternatives) | approve / edit / reject / request changes; pick headline alternative |
| **Gate 2** | export, video finals | Assets (variants per concept, video drafts) with QA flags | pick / edit text / request change / reject; derive aspect ratios; approve video draft for final render; export |

### Waiting, reminders, expiry

- Gates never time out into an automatic decision. Email reminders at 2 and 7 days; runs idle for 30 days are **archived** (reservations released, artifacts kept, resumable).
- Each gate has an assignee set; agencies can add an **external reviewer link** (signed, expiring, scoped to one gate of one run, comment + approve/reject only, no export, no credit actions). External decisions are recorded with the reviewer's email.

### UX principles (review board, not chat)

- Concepts and assets are **cards** in a board grouped by content pillar; comparison view for variants; QA defects shown as badges with region highlights; inline editing for copy; keyboard shortcuts for fast triage.
- Every card shows provenance on demand (sources for the angle, model used, cost).
- A chat side panel may be added later as a way to *issue structured actions* (ADR-0018); it does not replace the board.

### Consequences

- Good, because approvals are fine-grained, auditable and cheap to hold open.
- Good, because the cost estimate before spend is a trust and margin feature.
- Good, because external client approval is a strong agency selling point.
- Bad, because per-item flows create many partial states (some concepts generating, some awaiting decisions); the UI must make this legible.
- Bad, because an extra (soft) BrandKit step adds a click to onboarding; mitigated by "don't ask me".

### Confirmation

- Orchestrator invariant: no `image.generate` `step_run` exists for a concept without an `approve` or `edit` `GateDecision` pinned to that concept version (DB-level check in tests).
- Product metrics: time-to-decision per gate, Gate 1 approval rate, Gate 2 pick rate, external reviewer usage.

## Pros and cons of the options

### Durable per-item gates + review board (chosen)

- Good, because matches how marketers review work (side-by-side, mark-up, approve).
- Bad, because a richer UI to build than chat.

### Chat-first review

- Good, because fast to build on an LLM.
- Bad, because ambiguous instructions, poor overview of 10+ items, hard to audit, and each turn costs tokens.

### Run-level approve only

- Good, because simplest.
- Bad, because one bad concept blocks or wastes spend on all others.

## Challenges to the brief

The brief defines two gates. This ADR adds an optional, skippable **BrandKit check** before planning. Reason: BrandKit errors (wrong colours, missing logo) compound into every concept and asset; a 30-second confirmation is the cheapest place to catch them. It is not a hard gate and can be disabled per user.

## Revisit triggers

- More than 50 % of users skip Gate 1 review in practice ("approve all") — consider auto-approval with spend caps for trusted users.
- BrandKit check edit rate < 5 % — make it opt-in only.
