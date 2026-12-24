---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
consulted: [content planner]
related: [ADR-0002, ADR-0015, ADR-0016, ADR-0029, ADR-0031, ADR-0036, ADR-0041]
---

# ADR-0039: Post copy is written before Gate 1 and approved with the concept

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

ADR-0036 made `PostCopy` (caption, hashtags, alt text, link, CTA button per placement) its own artifact produced by `copy.post`, but neither the run state machine (ADR-0002, overview) nor the gate table (ADR-0016) says when the step runs or which gate approves captions. For always-on social the caption *is* the post; a client approving an image without its words approves half the work. Where in the flow does post copy belong?

## Decision drivers

- Reviewers should approve words and pictures together, once.
- Caption edits are free (re-lint only) and must stay free at both gates.
- The step costs cents, so running it before any generation spend is harmless.
- Client reviewers (ADR-0016) need to see the caption to judge a post.

## Considered options

1. **Before Gate 1**: a `writing_posts` state after `humanising`; Gate 1 cards show concept and post copy per placement; both are approved together.
2. **After Gate 2**: write captions once the images are picked.
3. **Inside `plan.concepts`**: one call produces concepts and all placement copy.

## Decision outcome

**Chosen option 1**, because approving copy and concept together saves a review round, costs nothing extra before generation, and gives client reviewers the whole post.

### Flow

- New run state **`writing_posts`** between `humanising` and `awaiting_gate_1`. `copy.post` runs per concept × placement listed in the ContentCalendar slot (and per locale, ADR-0041), followed by lint, humanisation and the claims check (ADR-0015, ADR-0024). The always-on monthly cycle has the same state.
- `awaiting_gate_1` cards show: hook, angle, frames (ADR-0038), copy alternatives, and **a tab per placement** with caption, hashtags, alt text, link and CTA type, with character counts against placement limits.
- Gate 1 actions on captions: `edit` (new PostCopy version, re-lint and claims check only, free), `request_changes` (one T2 rewrite call). Approving a concept approves its PostCopy versions as pinned.
- Gate 2 keeps caption editing available and free (ADR-0031 impact rule: PostCopy edits never touch assets). Captions re-run the claims check if a claim-bearing phrase changes.
- ExportPackage and ScheduledPost (ADR-0043) always take the latest approved PostCopy version.

### Consequences

- Good, because one review covers the whole post, and the client sees it as it will appear.
- Good, because the words are final before images are made, so on-asset text layers and captions agree.
- Bad, because Gate 1 cards carry more content; the UI needs a compact default with placements collapsed.
- Bad, because concepts rejected at Gate 1 wasted a few cents of caption writing; acceptable.
- Neutral, a copy change after Gate 2 (for example a new promo code) is a PostCopy version with a notice, not a regeneration.

### Confirmation

- Transition table test: `humanising → writing_posts → awaiting_gate_1`; no run reaches `awaiting_gate_1` without a PostCopy per approved placement.
- Metric: Gate 2 caption edit rate (expected to fall once captions are approved at Gate 1); client-link approvals that include a caption view ≥ 95 %.

## Pros and cons of the options

### Before Gate 1 (chosen)

- Good, because words and pictures are approved together, early and cheaply.
- Bad, because denser Gate 1 cards.

### After Gate 2

- Good, because captions can reference the final image.
- Bad, because a third review round for words, and client approvals of images alone.

### Inside `plan.concepts`

- Good, because one call.
- Bad, because a very large output schema per concept, worse quality per placement, and a caption edit would re-version the concept (the problem ADR-0036 fixed).

## Challenges to the brief

None. This completes ADR-0036 and amends ADR-0002's run states and ADR-0016's gate table.

## Revisit triggers

- Caption edit rate at Gate 1 above 50 % after two humaniser iterations: write captions after the image exists and feed the image to the caption step.
