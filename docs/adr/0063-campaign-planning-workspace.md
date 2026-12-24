---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: [content planner]
informed: []
supersedes: []
related: [ADR-0002, ADR-0005, ADR-0016, ADR-0029, ADR-0031, ADR-0033, ADR-0035, ADR-0039, ADR-0044, ADR-0049, ADR-0061, ADR-0062]
---

# ADR-0063: The campaign planning workspace: every step visible, reviewable, editable, generated and regenerated

> **Implementation:** ✅ Completed: step cards with every output; the progress panel opens any step's inputs and output, with a link to its card and Regenerate; regenerate a step with instructions; retry from the failed step or a failed picture; edit forms for the alignment, directions, strategy and calendar (move, add, remove posts); versions with compare and restore; rewrite one post's captions; posts and captions keep their Gate 1 editor; "this step only" for the research, the strategy, the calendar and the posts (regenerated posts keep their ids, so their captions stay, marked out of date) (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

A plan runs through many steps: research, competitor analysis, alignment, directions, strategy, calendar, posts, captions, then the gates. Today staff see a progress panel, the strategy pick and Gate 1, but most steps' output is hidden or read-only. A step can only be redone by planning again from the start, and the only way to change a direction, the strategy or the calendar is to wait for Gate 1. The owner asked that a campaign plan be easy to see step by step, and that each step can be reviewed, modified, generated with AI and regenerated.

## Decision drivers

- Staff should see the whole plan as a sequence of steps, with each one's state and output at a glance.
- Any step's output can be corrected by hand or redone by AI, without redoing the steps before it.
- Changing a step must not silently spend money downstream (ADR-0031, ADR-0044).
- Orchestration stays deterministic: people choose what reruns, not an LLM (ADR-0002).
- It must work at iPhone width (ADR-0049, ADR-0050).

## Considered options

1. **A step workspace: one card per step, each with review, edit, generate, regenerate (with instructions), per-item regenerate and versions; reruns are explicit run events.**
2. Keep the current page and add more gates.
3. Let the AI assistant (ADR-0035) handle changes through chat only.

## Decision outcome

**Chosen option 1.**

### Layout

- **Desktop:** a sticky step rail on the left lists every step in order. Each step shows its state: not started, running (with live progress), ready for review, confirmed, out of date, or stopped. The selected step's card fills the right. **iPhone:** the same steps as a vertical list of collapsible cards.
- **Steps:** Research · Competitors · Alignment · Directions (strategy pick) · Strategy · Calendar · Posts · Captions · Gate 1 · Making pictures · Frames together · Gate 2 · Export. Optional steps that were not run (research, competitors) show **Generate**.
- Each card shows the step's output in a readable form: research angles with sources, the competitor landscape and reel breakdowns, the alignment, the directions, the strategy fields, the calendar as a month view, posts and captions. It also shows who or what made each version, when, with which model and prompt, and at what cost (by role, ADR-0033).

### Actions on every step

| Action | What it does |
|---|---|
| **Review** | Open the full output. |
| **Edit** | Change the output by hand in a form made for it: add, remove or rewrite angles, direction text, strategy fields, calendar slots (move, add, remove), concepts and captions. Saving makes a new version authored by the person (ADR-0005). |
| **Generate** | Run a step that has not run (for example research or competitors, added after the plan started). |
| **Regenerate** | Run the step again, optionally with instructions ("warmer", "more about the morning queue", "fewer promotional posts"). The instructions go into the step's prompt as the team's notes. Staff choose **this step only** or **this step and everything after it**. |
| **Regenerate one** | Redo one item inside a step: one direction, one slot's theme, one post, one caption. |
| **Versions** | List earlier versions, compare two side by side, and restore one (restoring is a new version that copies the old). |
| **Confirm** | On steps that are gates (alignment, strategy pick, Gate 1, Gate 2): as today. |

### Rules

- **A regenerate starts a new run at that step.** The current run's outputs from the steps before it are copied into the new run (same bodies, the originals recorded as inputs), the team's instructions are saved as a `StepNotes` artifact that the step adds to its prompt, and the new run enters the state machine at that step with an explicit `rerun_<step>` event (ADR-0002). It then goes forward on its own to the next stop. The old run is cancelled if it can still move, and kept with its history and spend. A new run, rather than moving the old one back, is what lets a **failed** plan, whose state is final, be retried from the step that failed instead of planning again from the start. While a step is running the buttons wait; once Gate 1 is approved and pictures exist, planning again is the way back.
- **Downstream is marked, not redone.** After an edit, or a "this step only" regenerate when that arrives, every later step that read the old version is marked **out of date** (ADR-0031). It keeps its output until someone regenerates it. "This step and everything after it" runs forward and stops at each gate as usual.
- **Cost before spend.** Every Regenerate and Generate shows an estimate first (ADR-0044); steps before Gate 1 are LLM-only and cheap, but the estimate is still shown. Nothing paid reruns without a person pressing the button (ADR-0031). Auto mode (ADR-0034) does not regenerate.
- **The assistant uses the same actions.** The AI assistant (ADR-0035) can propose an edit or a regenerate on any step; the person confirms it as for every other write.
- **Progress** comes from the step progress already reported by each step (step run `progress`), so a running card shows what it has written so far.

### Consequences

- Good, because the plan is visible as a whole, and any step can be fixed without starting over.
- Good, because a person always decides what reruns and sees what it costs.
- Bad, because each artifact type needs its own edit form and its own regenerate-one path; this is the bulk of the work.
- Bad, because out-of-date marking across many steps can confuse; the rail must make "out of date" obvious and offer "regenerate everything after this".
- Neutral, the review board's gates (ADR-0016) keep their behaviour; they become cards in the same rail.

### Confirmation

- Playwright tests at desktop and iPhone widths: each step can be opened, edited, regenerated with instructions and restored from a version, with axe checks.
- A test that a rerun cannot start while a step is running, and that editing the strategy marks the calendar, posts and captions out of date without running them.
- Ledger audit: no regenerate spend without a person's action.

## Pros and cons of the options

### Step workspace (chosen)

- Good, because it matches how the team thinks about a plan: a sequence of steps they can each check and change.
- Bad, because it is a large piece of UI.

### More gates on the current page

- Good, because less to build.
- Bad, because stopping at every step slows every plan, and still gives no way to redo one step.

### Assistant only

- Good, because chat is flexible.
- Bad, because changes are invisible until asked about, and the team asked to see the steps.

## Revisit triggers

- Staff regenerate the same step more than three times per plan on average: the step's prompt or inputs need work.
- Out-of-date confusion shows up in pilot feedback.
- The state machine's rerun transitions conflict with a new step (for example video, Phase 5).

## More information

- Builds on the progress panel and per-step progress reporting merged with the error-reporting work on 2026-11-08.
- Amends ADR-0016 (the review board becomes a step workspace), ADR-0029 (the planning flow can rerun any step) and ADR-0031 (out-of-date marking extends to plan steps).
