---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: [content planner]
informed: []
supersedes: []
related: [ADR-0002, ADR-0035, ADR-0049, ADR-0050, ADR-0063]
---

# ADR-0067: Show what is running: every process is visible, step by step, one click from its page

> **Implementation:** ✅ Completed: live steps where each run starts and where it lives, through `RunSteps` and the plan panel: the campaign from research through picture-making, frame checks and export (page and assistant card), the brand library build, competitor reads, and posts with each picture's own steps (page and assistant card); failed pictures say why and offer Try again; dropped connections recover quietly (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

The owner tried the brand library build from the assistant on a phone. The card said "Applied" and the client page said "Building…", with nothing to show what was happening, how far it had got or whether it had stopped. On the phone, a dropped connection showed only "Load failed". The owner asked that this become how Athena works: people see what is running and its status, can follow the process, and can move around through clickable cards. What does every screen owe the user about work in progress?

## Decision drivers

- The owner's instruction: visual feedback and information, intuitive, simple and clear to move around, with clickable cards and assets.
- Athena runs long, paid, multi-step work (ADR-0002): people need to see it to trust it.
- Most use is on a phone (ADR-0050), where pages are paused and connections drop.

## Considered options

1. **A standing rule: every run shows its steps, status, timing and cost wherever it was started and where its result lives, with one click between them; failures say why and what to do.**
2. Spinners and a final result only, with detail kept in the operations console.

## Decision outcome

**Chosen option 1.** Every screen and the assistant follow these rules:

- **Steps, not spinners.** Anything that takes more than a moment shows its steps as a list:
  - for each step: done, running now, waiting for you, stopped, or still to come;
  - what the step is doing now (its own note), and what it did when finished;
  - how long it took, and what it cost.
  - Steps report progress through the run's step progress (`Tally`), so this comes from the work itself, not from a guess on the screen.
- **Where it started and where it lives.** Work started from the assistant shows the same steps, live, in the assistant's card, with a link to its page. The page shows the full view.
- **Clickable everything.** Steps, cards, posts, pictures and files open what they stand for, or take you to it.
- **Failures are explained.** A stopped step says why in plain words, and offers what to do next: try again, use another photo, or a link to fix a setting. It never shows a raw provider error or an endless spinner.
- **Connections drop.** A request cut off by the phone is not an error to show: the app checks whether the server is there and quietly reloads. The assistant waits for an answer the server is still writing.
- **Reusable parts.** `RunSteps` (`apps/web/src/components/run-steps.tsx`) shows any run's steps, with a compact form for cards. The plan panel and its compact form do the same for campaigns.

CLAUDE.md rule 18 states this for every change.

### Consequences

- Good, because people can follow paid work and trust it, and see at once where something stopped.
- Good, because one component serves every run, so each new run gets the same experience by default.
- Bad, because each long step must report its progress, which is a little more code in every step.
- Bad, because live views poll every few seconds while work runs. That is acceptable at this scale; a server push (SSE) can replace it if the load grows.

### Confirmation

- Review: a change that adds or changes a long-running action shows its steps where it started and where its result lives, with a link between them, and an e2e test proves it.
- Tests:
  - the brand build returns its steps with notes and items;
  - the brand page and the assistant's card show the steps live, with a link to the library;
  - a dropped chat request recovers its answer without an error or the "updating" banner;
  - a failed picture says why and offers Try again.

## Pros and cons of the options

### Option 2: spinners and results

- Good, because it is less work per feature.
- Bad, because it is what the owner rejected: people cannot tell running from stuck.

## Revisit triggers

- Polling load from live views becomes noticeable: move to server-sent events.
- A run type cannot report meaningful steps: record why, and show the nearest honest progress.

## More information

- The first runs covered: the campaign plan (ADR-0063), the brand library build (ADR-0030), the assistant's cards (ADR-0035), failed pictures (ADR-0054).
