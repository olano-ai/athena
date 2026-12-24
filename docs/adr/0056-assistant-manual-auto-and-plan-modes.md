---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: []
informed: [content planner]
supersedes: []
related: [ADR-0003, ADR-0034, ADR-0035, ADR-0042, ADR-0043, ADR-0054, ADR-0055]
---

# ADR-0056: The assistant has Manual, Auto and Plan modes, and one conversation that follows you

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0066](0066-assistant-conversations-and-context-meter.md) (2026-11-08).** Each staff member has many conversations: the open one still follows them across pages, and they can start, open, rename and delete conversations. The panel shows the context the latest answer used.

## Context and problem statement

ADR-0035 made every assistant write a proposal the user confirms. The owner asked for a choice in the panel: confirm every change (as now), let the assistant act and carry on, or only plan. Two related problems showed up in use: the panel closed after a confirmed change opened another page, and each client had its own conversation, so moving pages lost the thread. How much may the assistant do on its own, and where do the limits sit?

## Decision drivers

- The owner and one colleague run the tool; asking for Apply on every small step slows multi-step requests ("add Gentle Monster and fill in its links").
- Nothing reaches a client or is published without a person (ADR-0042, ADR-0043); deleting and approving stay deliberate.
- Writes still go through the same API as the screens (ADR-0054's parity rule) and stay auditable.
- No unbounded agent loops (ADR-0003).

## Considered options

1. **Three modes in the panel. Manual: every change waits for Apply. Auto: changes apply at once and the assistant carries on, except a fixed always-confirm list. Plan: read-only, the answer is a numbered plan.**
2. Keep confirm-everything (ADR-0035 as is).
3. Auto with no exceptions.

## Decision outcome

**Chosen option 1.**

- **Manual** (the default) is ADR-0035 unchanged.
- **Auto**: a proposal applies as soon as it arrives, through the same API calls as the Apply button. The panel then sends a short "carry on" message (marked `automatic`, shown as a small note) with the result, such as the new client's id, so the assistant can take the next step. **At most 5 automatic carry-ons per message the user sends.** The server marks which proposals may auto-apply (`auto_apply`). The panel never decides that itself, and only the reply that just arrived is ever auto-applied, never history.
- **Always confirm, in every mode** (`ALWAYS_CONFIRM` in `schemas/assistant.py`): `delete_campaign`, `approve_posts`, `approve_gate1`, `pick_direction`, `decide_post`, `record_client_feedback`, `export_campaign`, `mark_post`, `reopen_post`, `set_budget`. The card says "Auto mode always asks before this".
- **Plan**: the model is told to change nothing. If it still proposes, the server turns the proposal into a written "Planned step" and nothing can be applied.
- **Outcomes are recorded** (`PUT /api/assistant/messages/{id}/outcome`): applied, cancelled or failed, whether automatic, a note, and an in-app link. The card shows them after a reload, and each one is in `audit_event`.
- **The panel stays where you are.** Applying never navigates. The card links onwards ("Open Gentle Monster"), and the panel stays open across page loads in the same tab.
- **One conversation per staff member**, following them across pages. The page on screen still goes with each message as context, and still decides whose budget a turn is checked against.

### Consequences

- Good, because multi-step requests finish without a click per step, while deletes, approvals, client decisions, exports and budgets still need a person.
- Good, because Plan gives a costed checklist before anything happens.
- Bad, because in Auto a wrong guess (a misspelt client name, a wrong link) is applied before anyone reads it. The audit trail and the outcome note show it, and most of these changes are editable afterwards.
- Bad, because Auto spends without a click: building a brand library, planning, making pictures. Spending is metered and tracked (ADR-0044); there is no extra cap here.
- Bad, because older per-client conversations are no longer shown: the most recently used one carries on.

### Confirmation

- Tests: Manual proposals do not auto-apply; Auto proposals do, except every always-confirm action; Plan turns proposals into text; outcomes persist and links must stay inside Athena; carry-on messages are stored as automatic; one thread across client pages.
- E2E: Apply stays in the panel and links onwards; the panel stays open on the next page; Auto applies and carries on once; a delete still waits; Plan is sent as plan.

## Pros and cons of the options

### Option 2: confirm everything

- Good, because a person sees every change first.
- Bad, because a five-step request needs five clicks, which is what the owner asked to avoid.

### Option 3: Auto with no exceptions

- Good, because it is the simplest.
- Bad, because it would let the assistant delete, approve for clients or change budgets unseen, against ADR-0042 and ADR-0043.

## Challenges to the brief

This supersedes ADR-0035's rule that every assistant write is confirmed, and its one thread per client, but only for Auto mode and only outside the always-confirm list. CLAUDE.md rule 13 is updated to point here. Rule 15 (nothing published or sent to a client without a person) is unchanged.

## Revisit triggers

- An auto-applied change has to be undone more than occasionally: move that action to the always-confirm list.
- Named accounts arrive (ADR-0045): consider who may use Auto.
- Spend from Auto-mode turns becomes material: add a per-turn ceiling.
