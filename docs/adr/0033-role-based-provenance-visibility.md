---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
related: [ADR-0005, ADR-0010, ADR-0016, ADR-0018, ADR-0021, ADR-0032]
---

# ADR-0033: Provenance visibility by role — sources for everyone, cost for staff, internals for power users

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0044](0044-operations-console-budgets-and-cost-tracking.md) (2026-11-07).** Spend and budget views in the operations console are staff-only, using the `staff` and `advanced` provenance views.

## Context and problem statement

Every artifact carries full provenance (ADR-0005): producing step, prompt name and version, model, inputs, cost, duration. The product owner accepted the recommendation to show research sources and costs and to keep internal details (model names, prompt versions) out of the main view. Since Athena is an internal agency tool (ADR-0032), there are two audiences: **agency staff** and **client reviewers** (signed links, ADR-0016). Who sees what?

## Decision drivers

- Research sources build trust with staff and clients.
- Costs are agency-internal; clients must not see the agency's production cost.
- Staff need a way to debug quality without exposing internals to clients.

## Considered options

1. **Role-based visibility: sources and plain-language QA for everyone; costs and budgets for staff; model and prompt details behind an "Advanced" view for staff and admins; nothing internal for client reviewers.**
2. Show everything to everyone.
3. Show sources only, to everyone.

## Decision outcome

**Chosen option 1.**

| Information | Client reviewer | Staff | Staff "Advanced" view / admin |
|---|---|---|---|
| Research sources behind an angle or claim (title, link, date retrieved) | ✓ | ✓ | ✓ |
| Inputs used (brand library versions, offering, references) | names only | ✓ | ✓ |
| QA results in plain language ("text checked", "on-brand colours") | ✓ | ✓ | ✓ with scores and defect details |
| Who created or edited an item, and when | ✓ | ✓ | ✓ |
| AI-generated label | ✓ | ✓ | ✓ |
| Cost per item, per run, budget remaining, funding source | ✗ | ✓ | ✓ |
| Provider and model names, prompt names and versions, renderer versions, seeds, raw prompts, traces | ✗ | ✗ | ✓ |

- Implemented as **three serialisation views** of provenance in the core API (`client`, `staff`, `advanced`), selected by role (ADR-0019). Raw provenance is never sent to a role that cannot see it, and hiding is never done only in the UI.
- Export packages (ADR-0018) for clients include the client-visible provenance sheet only.
- The AI assistant (ADR-0035) uses the same views as the person it is acting for.

### Consequences

- Good, because clients see why ideas were chosen without seeing costs or internals.
- Good, because staff can debug quality issues themselves through the Advanced view.
- Bad, because three views to maintain and test.

### Confirmation

- API tests per role: forbidden fields are absent from responses, including the assistant's tool results.

## Pros and cons of the options

### Role-based (chosen)

- Good, because it fits the internal-tool reality.

### Everything to everyone

- Bad, because it exposes agency costs and internals to clients.

### Sources only

- Bad, because staff lose cost visibility and debugging detail.

## Revisit triggers

- Productisation (ADR-0032): revisit what paying customers should see.
