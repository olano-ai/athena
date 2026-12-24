---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
consulted: [content planner]
related: [ADR-0002, ADR-0016, ADR-0019, ADR-0032, ADR-0033, ADR-0034, ADR-0045]
---

# ADR-0042: Internal review before client review — each gate has an internal stage and an optional client stage

> **Implementation:** ✅ Completed: internal and client stages with roles, a holder per stage on each client, "Waiting for" on the campaign and in the queue, and reminders to the stage's holders, and what the client reviews set per client with a per-campaign override; a signed, expiring, revocable client link per gate, showing only items cleared internally, with comments and per-item decisions recorded as the client stage, a link panel on the gate screen and a Settings switch (`ATHENA_CLIENT_LINKS_ENABLED`, off); named accounts (ADR-0080) are in, so an admin can switch the links on (checked 2026-12-24; kept in step with the [ADR index](README.md#index))

## Context and problem statement

ADR-0016 defines Gate 1 and Gate 2 with per-item decisions, and ADR-0032 adds client reviewers through signed links. Roles are editor and reviewer per client workspace. In agency practice nothing reaches a client before a creative director or account lead has looked at it, and the record of who cleared it internally matters when a client complains. Nothing in the ADRs decided this. How are internal and client approvals sequenced and recorded?

## Decision drivers

- Clients must never see items the team has not cleared.
- One record per decision, with stage and person, for accountability.
- Not every client reviews at every gate; some trust the agency with concepts and only see finals.
- Keep the gate model (durable states, per-item decisions, no running work) unchanged.
- Auto mode (ADR-0034) must not bypass the client.

## Considered options

1. **Two stages per gate.** Each gate has an `internal` stage and an optional `client` stage, in order; `GateDecision.stage` records which; per-workspace setting for which gates have a client stage; new `approver` role clears the internal stage.
2. **One gate plus a "send to client" button** (status quo with a share action).
3. **Separate gates** for internal and client review (four gates).

## Decision outcome

**Chosen option 1**, because it records both approvals on the same item, keeps two gates in the state machine, and lets each client's review depth be configured.

### Stages

- `GateDecision.stage: Literal["internal", "client"]`. An item's gate is complete when the required stages each have a terminal decision (`approve` or `reject`); `edit` and `request_changes` keep it open at the current stage.
- Per-workspace setting `client_review: none | gate_2 | gate_1_and_2` (default `gate_2`: the client sees finals, not concepts). Overridable per campaign.
- Order is fixed: **internal first**. The client link for a gate shows only items that are `approve`d internally; internally rejected items never appear on it. Items the client rejects go back to the internal stage with the client's comment.
- The run leaves `awaiting_gate_1` or `awaiting_gate_2` when every item has completed its required stages (or has been rejected). Approved items still proceed individually (ADR-0016): an item that is internally approved and needs no client stage starts generating at once.

### Roles (amends ADR-0019 and ADR-0032)

| Role | Scope | Can |
|---|---|---|
| **admin** | agency | everything: settings, budgets (ADR-0044), users, connections |
| **approver** | assigned clients | clear the internal stage, plus everything a producer can |
| **producer** | assigned clients | create campaigns, edit artifacts, run and regenerate, decide at the internal stage only if also an approver; otherwise mark "ready for approval" |
| **client reviewer** | one gate of one run (signed link, ADR-0016) | view cleared items, comment, approve or reject |

Each workspace has default assignees per stage; reminders (ADR-0016) go to the stage's assignees. A small team may hold several roles; during the shared-account development stage (ADR-0045) the single account holds admin and approver, and `stage` is still recorded.

### Auto mode (amends ADR-0034)

- Auto mode may auto-clear the **internal** stage only, under its existing guardrails. The client stage is never automatic. If a workspace has `client_review = none`, auto mode behaves as in ADR-0034.

### Consequences

- Good, because a client never sees uncleared work, and the record shows who cleared what and when.
- Good, because the review depth per client is a setting, not a process everyone must follow.
- Bad, because items can wait at two stages; the board must show stage badges and who is holding what.
- Bad, because one more role and setting to explain.
- Neutral, the state machine is unchanged; stages are per-item data.

### Confirmation

- Tests: a client link never returns an item without an internal `approve`; `client_review = none` runs need no client decision; auto decisions never carry `stage = client`.
- Metric: time in internal stage vs client stage per gate; internal rejection rate before client view.

## Pros and cons of the options

### Two stages per gate (chosen)

- Good, because accountable, configurable and state-machine neutral.
- Bad, because more per-item states to display.

### One gate plus "send to client"

- Good, because no model change.
- Bad, because the internal clearance is an unrecorded click, and partial sharing per item is awkward.

### Four separate gates

- Good, because explicit states.
- Bad, because doubles gate states and reminders, and items still proceed individually, so the extra states add little.

## Challenges to the brief

The brief has two gates. This keeps two gates but formalises an internal stage inside each, from the content planner's description of how the agency reviews work before clients see it.

## Revisit triggers

- Internal stage is skipped (same person clears both stages) on more than 80 % of items: collapse to one stage for that workspace by default.
- Clients ask to comment on concepts but not approve them: add a `comment_only` client stage.
