---
status: Accepted
date: 2026-11-09
deciders: [cchacons]
consulted: []
informed: [content planner]
supersedes: []
related: [ADR-0008, ADR-0013, ADR-0038]
---

# ADR-0078: A reel's words come from its frames and its end card, not captions over moving shots (amends 0038)

> **Implementation:** ✅ Completed: the end card is built (#115) and no captions are drawn over moving shots; nothing else to build (checked 2026-11-09; kept in step with the [ADR index](README.md#index))

## Context and problem statement

ADR-0038 says `worker-media` composites "text, captions and end card" onto a reel with ffmpeg. As built, each shot is a clip Higgsfield makes from a post's finished frame (ADR-0008, image first), and a finished frame already carries its words, button and logo, composited by the layout kit (ADR-0013). Captions drawn over those moving shots would repeat words already in the picture, often in a second position and style. The end card (a finished frame held still) already ends the reel with the words sharp. Proposed under the owner's standing instruction to follow the recommended option, and accepted by the owner on 2026-11-09.

## Decision drivers

- No word appears twice on screen.
- Words stay composited, never generated (ADR-0013), and sharp at least once in the reel.
- No change to how shots are made unless a client needs it.

## Considered options

1. No captions over moving shots; the frames carry the words and the end card shows them sharp.
2. Captions over moving shots as well, on top of the frames' own words.
3. Animate the plate without words and composite the frame's words over each clip.

## Decision outcome

**Chosen option 1**, because the frames already carry the words, and option 3 changes how every shot is made for a gain no client has asked for yet.

- A reel's shots are animated from finished frames, as now. No captions are drawn over them.
- A person can end the reel on the last frame held still (the end card, `end_card_seconds`, ADR-0038), where the words, button and logo are sharp.
- Spoken-word subtitles belong with audio, which ADR-0038 leaves for a later ADR when reels need sound.

### Consequences

- Good, because nothing repeats on screen and nothing new needs building.
- Bad, because words inside a moving shot can soften or warp while the clip plays; the end card is the remedy.
- Neutral, option 3 stays open if clients ask for words that stay perfectly still over motion.

### Confirmation

- `athena/reels.py` draws no text; the only still in a reel is the end card (`still_clip`), a finished frame.

## Pros and cons of the options

### Option 1 (chosen)

- Good, because it matches what is built and repeats nothing.
- Bad, because words move with the shot.

### Option 2

- Bad, because every word would appear twice.

### Option 3

- Good, because words would stay perfectly still over motion.
- Bad, because shots would come from plates, not finished frames, changing the price checks, the consent checks and the out-of-date marking for every reel.

## Challenges to the brief

None.

## Revisit triggers

- A client asks for words that stay still over moving shots: take option 3.
- Reels get audio: spoken-word subtitles come with that ADR.

## More information

- ADR-0038 (multi-frame formats), ADR-0013 (text composited, not generated).
