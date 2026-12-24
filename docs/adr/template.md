---
status: Proposed            # Proposed | Accepted | Rejected | Deprecated | Superseded by ADR-XXXX
date: YYYY-MM-DD            # date of the last status change
deciders: []                # people who own the decision
consulted: []               # people/teams whose input was sought
informed: []                # people/teams kept up to date
supersedes: []              # e.g. [ADR-0003]
related: []                 # e.g. [ADR-0005, ADR-0011]
---

# ADR-NNNN: <short title stating the decision, e.g. "Use Postgres-backed job runner for orchestration">

> **Implementation:** ⬜ Not started (checked YYYY-MM-DD; kept in step with the [ADR index](README.md#index))

## Context and problem statement

<Two to five sentences: what forces are at play, what problem needs a decision, and why now. Link to the brief, the relevant artifacts or prior ADRs. Phrase the problem as a question if that helps.>

## Decision drivers

- <driver 1, e.g. "human gates must stay open for days without holding compute">
- <driver 2>
- <…>

## Considered options

1. <Option A>
2. <Option B>
3. <Option C>

## Decision outcome

**Chosen option: "<Option X>"**, because <justification tied to the decision drivers>.

<Describe the decision precisely enough that someone could implement or check it: the rules, limits, defaults, interfaces and names that follow from it.>

### Consequences

- Good, because <positive consequence>
- Good, because <…>
- Bad, because <negative consequence we accept>
- Neutral, <…>

### Confirmation

<How we will know the decision is being followed and still holds: tests, lint rules, CI checks, evals, dashboards, review checklist items.>

## Pros and cons of the options

### <Option A>

- Good, because <…>
- Bad, because <…>

### <Option B>

- Good, because <…>
- Bad, because <…>

## Challenges to the brief

<Optional. If this ADR diverges from, refines or questions the architectural direction given in the product brief, say so explicitly here and explain why. Never diverge silently.>

## Revisit triggers

<Concrete, observable conditions under which this decision should be reopened, e.g. "more than 500 concurrent runs", "provider X deprecates endpoint Y".>

## More information

<Links to spikes, benchmarks, vendor docs, related ADRs. Note which facts were verified and when — vendor facts go stale quickly.>
