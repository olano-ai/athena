---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: [content planner]
informed: []
supersedes: []
related: [ADR-0016, ADR-0029, ADR-0030, ADR-0034, ADR-0061, ADR-0063]
---

# ADR-0062: Align on brand, audience, emotion and message before the creative directions

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

Today a plan goes from the confirmed brief straight to creative directions (ADR-0029). The brand library and the brief hold the brand and the audience, but no step makes the team agree, for this campaign, on what the viewer should feel and take away. The content planner's point: a content strategy starts by aligning on the branding, the target audience and the emotion and message to convey, and only then looks for ideas. Without that, the directions guess at it differently each time.

## Decision drivers

- Directions, captions and pictures should all serve one agreed feeling and message.
- The agreement must be quick: Athena drafts it, staff correct it.
- It must use the competitor landscape when there is one (ADR-0061), so the message is chosen to stand apart.

## Considered options

1. **A short alignment step: Athena drafts a `StrategyAlignment`, staff confirm or edit it at a soft gate, and every later step reads it.**
2. Add emotion and message fields to the brief only.
3. Leave it to the creative directions.

## Decision outcome

**Chosen option 1.**

- **`strategy.align` → `StrategyAlignment`**, one T1 call over the brief, the brand library, research and the competitor landscape:
  - **Brand:** positioning in one sentence, and the brand traits that matter for this campaign.
  - **Audience:** who, what they care about, and where they scroll.
  - **Emotion:** the one or two feelings the viewer should have (for example warmth, curiosity, FOMO, pride), and the feelings to avoid.
  - **Message:** what the viewer should think and do afterwards.
  - **Stand apart:** from the landscape's white space (ADR-0061), when there is one.
- **A soft gate, `awaiting_alignment`**, like the brand library check (ADR-0016). Staff confirm or edit; Athena keeps the edit as a new version. Auto mode (ADR-0034) may confirm it. Always-on months reuse the confirmed alignment unless staff reopen it (ADR-0029).
- **Everything after it reads it.** Each creative direction states its `emotion` and `message` and how it fits the alignment. The strategy carries them; captions and concepts are checked against the emotions to avoid. The brief's intake asks "What should people feel?" when the brief is silent.
- **Run states:** `… → researching → analysing_competitors (when asked) → aligning → awaiting_alignment → directing → …`. Both research steps are optional; alignment is not.

### Consequences

- Good, because the team agrees on the feeling and the message once, in a minute, before any ideas are written.
- Good, because directions become easier to compare: each says which feeling it goes for.
- Bad, because one more step and one more stop before the directions; auto mode or a quick confirm keeps it short.
- Neutral, existing plans without an alignment keep working; their directions simply have no alignment to cite.

### Confirmation

- A plan cannot reach `directing` without a confirmed `StrategyAlignment`.
- The directions eval (ADR-0011) checks that each direction names an emotion from the alignment.

## Pros and cons of the options

### Alignment step with a soft gate (chosen)

- Good, because it is explicit, versioned and reused.
- Bad, because it adds a stop.

### Brief fields only

- Good, because no new step.
- Bad, because the brief is the client's words; the agency's interpretation and the competitor angle are missing.

### Leave it to the directions

- Good, because nothing to build.
- Bad, because each direction guesses on its own, which is the problem.

## Revisit triggers

- Staff confirm the draft unchanged in more than 90 % of plans: consider making it auto-confirm by default.
- Staff routinely skip it or rewrite it entirely: the prompt or the inputs are wrong.

## More information

- Amends ADR-0029 (the planning flow gains an alignment step before the directions).
