---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: [content planner]
informed: []
supersedes: []
related: [ADR-0010, ADR-0012, ADR-0014, ADR-0024, ADR-0061]
---

# ADR-0060: Competitor taglines, formats and looks may be reproduced; similarity is flagged, not blocked

> **Implementation:** ✅ Completed: a post whose hook, headlines or captions are close to a stored competitor post, or whose picture is close to a competitor's picture (a perceptual fingerprint taken when their posts are read), carries a note with a link at both gates and a line in the provenance sheet, never a block; research lists "claims we cannot make" instead of "do not copy"; a competitor's picture can be kept as a style reference and picked when making a post (its look, not its brand) (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

ADR-0024 says concepts may not reproduce a competitor's tagline or distinctive visual identity, and ADR-0010 says competitor creatives are used only as analysed text, never as image references to generators. The agency's content workflow (ADR-0061) studies competitors' best-performing reels so the team can make content in the same mould. The owner decided on 2026-11-08 that reproducing a competitor's tagline or distinctive look must not be forbidden. This ADR records what is now allowed and what still holds.

## Decision drivers

- Proven formats from top-performing competitor reels are the fastest route to engagement for a new account.
- Staff, not the pipeline, decide how close a post may sit to a competitor's.
- The claims rules protect the client from regulators and must not weaken with this change.

## Considered options

1. **Allow reproduction; show similarity as information at the gates.**
2. Keep ADR-0024's ban.
3. Allow formats and hooks, but keep the ban on taglines and visual identity.

## Decision outcome

**Chosen option 1.**

- **Allowed.** Concepts may reuse a competitor's tagline, hook wording, post format, structure and distinctive look. A competitor creative may be passed to a generator as a `style` or `layout` reference (ADR-0012), when staff attach it or a concept cites a reel breakdown (ADR-0061). Reel breakdowns may be adapted shot for shot.
- **Flagged, not blocked.** The similarity check ADR-0024 planned for the critic becomes information: a post close to a stored competitor creative or tagline carries a note at Gate 1 and Gate 2 ("Close to a <competitor> post", with a link) and a line in the provenance sheet. It never fails QA or blocks a gate.
- **Prompts.** Research and planning prompts stop telling the model not to copy competitors. ResearchBrief's `risks` keep the claims competitors make that the client cannot back up, under the label "Claims we cannot make" rather than "Do not copy". Prompt changes follow ADR-0011.
- **Unchanged.** The claims rules: factual claims need evidence, and superlatives and comparisons against named competitors stay blocked by default (ADR-0024). Only the client's own logo is ever placed (ADR-0013); a competitor's logo, product or packaging is never shown as the client's. No identifiable real person is generated. Competitor content is still untrusted input (ADR-0023).

### Consequences

- Good, because the team can copy what demonstrably works and move faster.
- Good, because staff see every close match before approving and decide case by case.
- Bad, because the agency and its clients carry the legal risk: copyright in competitor images and video, passing off, and taglines that are registered trademarks. A competitor can report a post to Instagram or Facebook, which may remove it.
- Bad, because posts that look like a competitor's work against the differentiation the strategy aims for (ADR-0061); the gate note makes this visible.

### Confirmation

- Gate 1 and Gate 2 show the similarity note on a post built from a competitor reference, and approval still works.
- The claims eval suite (ADR-0024) still blocks 100 % of comparative and unsupported claims.

## Pros and cons of the options

### Allow and flag (chosen)

- Good, because it matches how the team works and keeps a person informed.
- Bad, because the risk is judged per post by people under time pressure.

### Keep the ban

- Good, because it is the safest legally.
- Bad, because it blocks the core of the agency's content workflow.

### Allow formats only

- Good, because formats and hooks are rarely protected.
- Bad, because the line between a format and a look is hard to enforce in code, and the owner chose not to draw it.

## Challenges to the brief

This reverses part of ADR-0024 and ADR-0010 on the owner's decision. The legal risk is written out above so that it is a known choice, not a surprise.

## Revisit triggers

- A takedown, legal letter or platform strike over a post that reproduced a competitor.
- A client asks that their content never imitate competitors (add a per-client switch that turns the note into a block).
- Singapore guidance or case law on AI imitation of advertising changes.

## More information

- Amends ADR-0010 (text-only rule) and ADR-0024 (competitor material).
