---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0002, ADR-0007, ADR-0008, ADR-0016, ADR-0017, ADR-0019, ADR-0028, ADR-0029, ADR-0032]
---

# ADR-0020: Cost control, usage metering and prepaid credits with reservations

> **Implementation:** ✅ Completed: usage ledger; credits replaced by budgets (0044) (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0044](0044-operations-console-budgets-and-cost-tracking.md) (2026-11-07).** Credits are retired for Athena's own accounting. Spend is tracked in USD from `usage_event`; `Budget` rows per client-month and per campaign replace reservations with budget checks. "Credit reservation" in this and later ADRs reads as "budget check".

> **Amended by [ADR-0028](0028-connected-provider-accounts-and-hybrid-billing.md) (2026-11-07).** Users may connect their own OpenAI and Higgsfield accounts. Generation on a connected account is not charged as generation credits; platform credits still apply, and estimates show each funding source.

> **Amended by [ADR-0029](0029-creative-strategy-content-calendar-and-planning-modes.md) (2026-11-07).** Always-on plans may grant a monthly credit allowance. Estimates are computed from the content calendar.

> **Amended by [ADR-0032](0032-internal-agency-tool-scope.md) (2026-11-07).** No customer billing for now. Credits, reservations and Stripe are deferred. Usage metering stays, with per-client and per-campaign USD budgets and monthly cost-per-client reports.

## Context and problem statement

Every run spends real money with LLM, search, crawling, image and video providers. A video final can cost more than an entire text pipeline. SME customers need predictable prices; we need positive margin on every run and protection from runaway loops or abuse. How do we meter usage, charge customers and stop overspend?

## Decision drivers

- Never spend on a customer's behalf without authorisation (no surprise bills, no negative margin).
- Price stability for customers despite volatile provider prices.
- Accurate per-run/per-step cost attribution (also feeds provenance, ADR-0005).
- Simple billing for SMEs; invoicing for agencies.

## Considered options

1. **Internal usage ledger for every external call; customer-facing prepaid credits; reservations before spend-heavy steps; Stripe for payments.**
2. Post-paid metered billing (charge actual usage at month end).
3. Flat subscription with soft limits.

## Decision outcome

**Chosen option 1.**

### Metering (internal, in USD)

- Every provider call passes through the `ProviderClient` metering hook (ADR-0017) or `athena.llm` (ADR-0006), writing a `usage_event(tenant_id, run_id, step_run_id, provider, model/endpoint, units, unit_type, cost_usd_micros, idempotency_key, at)`. Cost = units × price from a **versioned price table** (`config/prices.yaml`, effective-dated), reconciled monthly with provider invoices.
- Unique `idempotency_key` prevents double counting on retries.

### Credits (customer-facing)

- Customers buy **credits** (packs or monthly plan allowances via Stripe). Credit prices per action are set by us (e.g. "brand setup", "research run", "concept set", "image variant", "video draft per second", "video final per second"), decoupled from provider cost so we can absorb price changes. A `credit_price` table is effective-dated.
- **Ledger** (`credit_ledger`, double-entry style): `grant`, `reserve`, `capture`, `release`, `refund`, `expire`. Balance = sum; never negative.

### Reservations

- Before a spend-heavy phase, the orchestrator **reserves** the estimated credits: research run, Gate 1 approval (images for approved concepts incl. retry budget and derivatives), video draft, video final. Insufficient balance → the run stays in its gate with "top up to continue"; nothing is enqueued.
- Steps **capture** actual usage against the reservation; unused amounts are **released** when the work item completes. A step whose next call would exceed its reservation stops and marks the item `needs_attention` (no silent overspend).
- Platform-side **hard caps** independent of credits: per run (e.g. US$40 provider cost), per tenant per day, per provider per hour — protecting margin from bugs and abuse.
- The Gate 1 estimate (ADR-0016) comes from the same estimator, which is calibrated monthly against actual captures (target: actual ≤ estimate for 90 % of runs).

### Campaign "budget cap" in the brief

The user's campaign goals include a budget cap. We interpret it as the **media budget** (informs channel mix and number of concepts in planning) and separately expose a **generation credit limit per campaign** that defaults to the Gate 1 estimate + 20 %.

### Consequences

- Good, because overspend is structurally impossible beyond a reservation.
- Good, because margins are protected from provider price spikes (adjust credit prices prospectively).
- Good, because customers see costs before committing.
- Bad, because estimate quality matters: over-estimates scare users, under-estimates stall runs.
- Bad, because prepaid credits may require accounting treatment as deferred revenue; credits have expiry rules to define with an accountant (Singapore GST applies to credit sales).

### Confirmation

- Invariant tests: capture never exceeds reservation; ledger sums never negative.
- Daily reconciliation job: `usage_event` totals vs provider dashboards/invoices within 3 %.
- Dashboards: gross margin per run, estimate vs actual, hard-cap hits.

## Pros and cons of the options

### Prepaid credits + reservations (chosen)

- Good, because predictable for both sides and safe.
- Bad, because ledger complexity.

### Post-paid metered

- Good, because no estimates needed.
- Bad, because credit risk and bill shock for SMEs.

### Flat subscription

- Good, because simplest pricing.
- Bad, because heavy users (video) destroy margin; still needs metering internally.

## Revisit triggers

- Agency customers demand post-paid invoicing — add credit limits on account, keep reservations.
- Estimate error p90 > 25 %.
