---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
consulted: [content planner]
related: [ADR-0001, ADR-0002, ADR-0008, ADR-0012, ADR-0013, ADR-0014, ADR-0036, ADR-0037]
---

# ADR-0038: Multi-frame formats — carousels, story sequences and multi-shot reels as one concept, several frames

> **Implementation:** ✅ Completed: carousels and story sequences with set checks, and multi-shot reels: a person picks 2 to 10 finished frames of a post, each shot is a priced, budget-checked, consent-checked clip, and the clips are joined with ffmpeg, cut or cross-fade, silent, into the export package. A stopped shot can be tried again alone, with its price shown first, and the other shots are kept. A campaign post's finished frames can be made into a reel from its card once Gate 1 has approved it (same price, consent and budget checks, and the campaign's own budget), and the reel is exported once with its provenance. The plan suggests a reel by a plain rule (no model call): a post with two or more frames and a video placement gets a note at Gate 1 and a highlighted "Make a reel" at Gate 2. A reel is marked out of date, with the shot named, when one of its frames gets a new finished picture or is removed later; it is kept and never remade on its own. A reel can end on an end card: the last frame's finished picture (words, button and logo composited by the layout kit) held still for 2.5 seconds, free. The planner proposes a reel with its reason (`plan.concepts` 2.0, promoted on 2026-11-10 after the `plan_concepts` suite passed 5 of 5 and the pairwise judge preferred it in every case); the proposal is kept only with enough frames and a video placement, and Gate 1 and Gate 2 show the reason. Captions over moving shots: none, as ADR-0078 decides (the end card carries the words). Audio waits for demand, as this ADR's revisit trigger says (checked 2026-11-10; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0078](0078-reel-words-on-the-end-card.md) (2026-11-09).** No captions over moving shots: the frames carry the words and the end card shows them sharp.

> **Amended by [ADR-0048](0048-higgsfield-studio-presets-and-batches.md) (2026-11-07).** A Higgsfield carousel preset (`social_carousel`, three to ten slides, CLI only) may be evaluated as an alternate generator for a frame set. The frame model and `AssetSet` stay Athena's own.

## Context and problem statement

The pipeline modelled one concept as one image (plus aspect-ratio variants) or one 5–10 s clip. Social channels are dominated by multi-frame formats: Instagram and LinkedIn carousels (3–10 slides), story sequences (several 9:16 frames in order), and reels cut from several shots. These need a narrative across frames (hook, body, proof, call to action) and visual continuity (same palette, same product, same person, same template family). How does Athena plan, generate, check and approve a set of frames as one piece of content?

## Decision drivers

- A carousel is approved and published as one post; reviewers judge the sequence, not a frame.
- Frames must look like siblings: continuity is a quality requirement, not a nicety.
- Generation and QA cost scale with frames; the Gate 1 estimate must show it.
- Keep ADR-0002's fan-out model and ADR-0012's per-frame PromptSpec; avoid a second pipeline.

## Considered options

1. **One concept, several frames.** `Concept.frames` describes each frame; one PromptSpec and one `work_item` per frame; a new `AssetSet` artifact orders the frames; fan-in per concept; a set-level continuity check.
2. **One concept per frame**, linked by a "series" tag.
3. **One generation call for the whole set** (ask the model for a grid or sequence in one image, then slice).

## Decision outcome

**Chosen option 1**, because it keeps frames independently generatable, patchable and QA-able while approving and exporting the set as a unit.

### Concept and frames

- `Concept.format` gains `carousel`, `story_sequence`, `reel_multishot` next to `single_image`, `single_video`.
- `Concept.frames: list[FrameBrief]` (1–10). `FrameBrief` = `index`, `role: hook | body | proof | offer | cta | cover`, `headline`, `body_copy`, `visual_note` (bounded), `media_source` (per frame, ADR-0037), `duration_s` (reels). Single formats have exactly one frame.
- `plan.concepts` produces the frames; `copy.humanise` treats all frame copy as one piece so the voice is consistent and the CTA lands once.

### Generation and continuity

- `spec.compile` emits one PromptSpec per frame per ratio. Frames 2…n receive the **approved plate of frame 1** (or the first ready frame) as a reference with role `continuity`, plus the same `style` block, injected mechanically. Routing (ADR-0027) prefers the reference-capable model for frames after the first.
- Supplied frames (ADR-0037) and generated frames may mix within a set (for example a real product photo as the cover, generated lifestyle frames after it).
- Reels: each shot is a keyframe frame (ADR-0008 image-first); `video.generate` runs per shot; `worker-media` concatenates shots, applies transitions from the template family, and composites text, captions and end card with ffmpeg (ADR-0013).

### Orchestration (amends ADR-0002)

- One `work_item` per frame per ratio, as today. A **set** is complete when all frame work items are `ready` or `needs_attention`; fan-in is the transactional count per `concept_id`. Gate 2 shows the set as a swipeable card; a single frame can be regenerated or replaced without touching the others.

### New artifact `AssetSet`

- `AssetSet { concept_id, format, aspect_ratio, frames: list[{index, asset_id}], continuity_report_id }`, immutable and versioned (ADR-0005). Replacing a frame creates a new `AssetSet` version. Export packages, ScheduledPosts (ADR-0043) and PostCopy (ADR-0036) reference the `AssetSet`, not individual assets. Single-frame concepts also get a one-element `AssetSet`, so downstream code has one shape.

### QA (amends ADR-0014)

- Per-frame checks unchanged.
- New set-level **continuity check** (`qa.continuity`, deterministic plus one V-tier call): palette distance between frames, embedding distance of style, product and person references across frames, template-family consistency, copy continuity (no repeated hook, CTA on the last frame). Outlier frames are flagged with `defect.code = continuity_break` and a `fix_hint` naming the frame; the set is not failed wholesale.
- Reels add shot-to-shot checks (cut jumps, duration sum within the slot).

### Consequences

- Good, because carousels and stories become normal output with the same gates, export and publishing.
- Good, because frames stay independently fixable and the cost per frame is explicit.
- Bad, because continuity across generated frames is hard; the first frame as reference helps but will not guarantee the same person or scene. Supplied media and a strong template family are the realistic path to consistency early on.
- Bad, because more PromptSpecs, assets and QA per concept; the Gate 1 estimate multiplies by frame count, which may push the team to trim frames.
- Neutral, the `AssetSet` indirection adds one artifact kind but simplifies everything downstream.

### Confirmation

- Tests: fan-in completes a set only when every frame work item is terminal; replacing one frame yields a new `AssetSet` version with the other frame ids unchanged.
- Eval slice `carousel_continuity`: human rating of "frames belong together" ≥ 4/5 on ≥ 70 % of golden-set carousels.
- Gate 1 estimate includes frame count × per-frame cost.

## Pros and cons of the options

### One concept, several frames (chosen)

- Good, because one approval unit, per-frame control, one pipeline.
- Bad, because continuity is an added QA dimension.

### One concept per frame

- Good, because no model change.
- Bad, because the narrative is split across concepts, Gate 1 shows ten cards for one post, and nothing enforces order or continuity.

### One call for the whole set

- Good, because the model keeps the frames consistent by construction.
- Bad, because resolution per frame drops, a single defect forces regenerating all frames, and mixing supplied frames is impossible.

## Challenges to the brief

The brief's deliverables are "images and videos". This ADR adds the multi-frame formats that carry most organic social reach. It amends ADR-0001's artifact list (`AssetSet`) and ADR-0036's catalogue.

## Revisit triggers

- Continuity rating below 3.5/5 after two iterations: consider a per-client "visual anchor" (fixed scene or mascot reference) in the brand library, or route all frames of a set to one model with multi-image output.
- Reel demand with native audio or voice-over: new ADR for audio.
