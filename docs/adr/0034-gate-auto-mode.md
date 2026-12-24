---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
related: [ADR-0014, ADR-0016, ADR-0024, ADR-0029, ADR-0031, ADR-0032]
---

# ADR-0034: Gate auto mode — per-item approval stays the default, with an optional auto mode inside budgets

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0042](0042-internal-review-stage.md) (2026-11-07).** Auto mode may clear the internal review stage only; the client stage and publishing are never automatic.

## Context and problem statement

Gate 1 approves concepts one by one, and approved concepts start immediately (ADR-0016). The product owner confirmed this, and asked for an **auto mode**. This matters most for always-on monthly plans (ADR-0029) and for clients the team trusts, where reviewing every card is slow. How does auto mode work without losing control of spend and quality?

## Decision drivers

- Keep one-by-one review as the default.
- Save staff time on routine, trusted work.
- Never auto-approve anything risky (claims, regulated categories, blocked QA).
- Spend must stay within budgets (ADR-0032).
- Nothing leaves the agency to a client or a channel without a human.

## Considered options

1. **Optional auto mode per client workspace or per campaign, with a grace period, a budget cap, and hard exclusions; Gate 2 auto mode only pre-selects; exporting and sending to clients stays human.**
2. No auto mode.
3. Fully automatic end to end, including export.

## Decision outcome

**Chosen option 1.**

### Settings (per workspace, overridable per campaign)

| Setting | Effect |
|---|---|
| **Off** (default) | one-by-one review at every gate |
| **Auto Gate 1** | concepts are approved automatically after a **grace period** (default 24 h after "plan ready" is sent) unless someone reviews first; generation then starts |
| **Auto Gate 1 + strategy** (always-on only) | also reuses the current ContentStrategy each month without a strategy pick |
| **Auto pick at Gate 2** | the top QA-scoring variant per concept is pre-selected into a "ready" pack; **staff still confirm export and anything sent to the client** |
| **Auto-regenerate out-of-date items** | out-of-date items (ADR-0031) regenerate automatically within the budget, instead of waiting for a click |

### Guardrails

- **Budget**: auto mode only spends within the campaign and monthly client budget; anything beyond it waits for a person.
- **Never auto-approved**:
  - concepts with claims flagged by the claims check
  - workspaces in regulated categories (ADR-0024)
  - concepts with blocker QA defects (ADR-0014)
  - the first run for a new client
  - any change to the strategy outside always-on reuse
- Auto decisions are recorded as `GateDecision` with `producer = auto:<policy_version>` and can be reviewed later.
- A **daily digest** lists what auto mode approved and spent; anyone can switch it off instantly.

### Consequences

- Good, because always-on months for trusted clients can run with almost no clicks.
- Good, because guardrails keep risky items and overspend in human hands.
- Bad, because a grace period delays generation for teams who wanted auto to be instant; the period is configurable, down to zero.
- Bad, because more settings to explain.

### Confirmation

- Tests: excluded categories never auto-approve; auto spend never exceeds budget; every auto decision has a policy version.
- Metric: share of auto-approved items later rejected at Gate 2. If above 30 %, auto mode is too loose for that client.

## Pros and cons of the options

### Optional auto mode with guardrails (chosen)

- Good, because it saves time where trust exists and keeps control elsewhere.

### No auto mode

- Bad, because always-on months become click-heavy routine.

### Fully automatic including export

- Bad, because unchecked content could reach clients or channels.

## Revisit triggers

- Auto-approved items are rejected at Gate 2 as often as manual ones are: tighten the defaults or add per-pillar rules.
