---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: [content planner]
informed: []
supersedes: []
related: [ADR-0002, ADR-0035, ADR-0056, ADR-0061, ADR-0062, ADR-0066, ADR-0067, ADR-0070, ADR-0072]
---

# ADR-0073: The assistant is a co-pilot that knows every capability, and a companion that suggests the next step

> **Implementation:** ⏸ Postponed: the assistant's prompt carries the capability guide and playbooks (onboarding, the agency's campaign order, what to do when something stops); replies offer up to four choices as buttons; it reads a client's next steps and competitors, adds competitors and starts their read with its steps live in the card; next steps by rule, with the companion card (Yes, help me / Not now / Don't ask again) on client and campaign pages; planning, picking a direction, approving Gate 1 and exporting show the campaign's run live in the card. Postponed by the owner: thumbs up or down with Langfuse (ADR-0021) (checked 2026-11-09; kept in step with the [ADR index](README.md#index))

## Context and problem statement

The assistant (ADR-0035) answers questions and proposes changes, but it waits to be asked and its replies are text. The owner wants it to walk staff through the work: onboarding a client ("give me the website, or shall I search?"), finding and reading competitors, agreeing the brand, audience, feelings and message before a campaign (the agency's planning flow, ADR-0061, ADR-0062), and running every process with its progress visible (ADR-0067). It should also be a companion when staff work by hand: notice what they just did or what just failed, and suggest the next step without getting in the way, learning when to stay quiet. How do we make the assistant guide and suggest without letting an LLM decide what runs (ADR-0002) or nagging people?

## Decision drivers

- Nobody should be stuck not knowing what to do next, whether they use the assistant or the screens.
- Suggestions must be cheap and predictable: no model call just to decide whether to show a hint.
- Every write still goes through the assistant's proposals and the always-confirm list (ADR-0035, ADR-0056).
- People must be able to say "not now" and "don't ask again", and that must stick.

## Considered options

1. **Rule-based next steps from each client's state, shown as companion notifications and as choices in the chat; the assistant's prompt carries a capability guide and playbooks.**
2. An LLM that watches every page view and decides what to suggest.
3. Static help text on each page.

## Decision outcome

**Chosen option 1.**

- **Capability guide and playbooks.** The assistant's system prompt lists what Athena can do (its tools and actions) and three playbooks in plain steps: onboarding a client (links, brand library, competitors and their analysis, the client's own social performance); a campaign (the agency's order: the brief and the occasion, brand, audience, feelings and message, competitors, ways to stand apart, then directions, calendar and posts); and what to do when something stops. It proposes the next step of the playbook after each one finishes.
- **Choices in the chat.** A reply can carry up to four `choices`, each a short label and the message it sends ("Search for competitors", "I'll add them myself"). The chat shows them as buttons; clicking one sends its message, as if typed. Choices never apply anything by themselves: writes are still proposals.
- **Every run is visible.** Every tool or action that starts a run returns its run, and the assistant's card shows its live steps with `RunSteps` (ADR-0067), one click from the page where the result lives.
- **Next steps, by rule.** `GET /api/suggestions?client_id=` computes the open next steps from the client's state, in code: no links yet; brand library not built, or built and waiting for review; no competitors; competitors never read, or read more than 60 days ago; a run that stopped, with its reason; a campaign waiting at a gate. Each has a stable `key`, a sentence, and the message that the assistant should receive if the person says yes. No model call is made.
- **Companion notifications.** The web app shows the top open suggestion for the page's client as a small notification beside the page, after a change or a stopped run, with **Yes, help me** (opens the assistant with the message), **Not now** (hidden for 24 hours) and **Don't ask again** (stored per user and key, `assistant_preference`). At most one at a time, never over a form being typed in.
- **Later.** Thumbs up and down on replies and suggestions, sent to Langfuse with the turn's trace (ADR-0021), once a trace destination is set.

### Consequences

- Good, because the next step is always visible, and the rules are testable and free.
- Good, because the assistant's guidance follows the same order the content planner described, so plans are built on an agreed brand, audience and feeling.
- Bad, because rules only know states we wrote rules for; new processes must add their rule, which the Confirmation checks.
- Bad, because a companion can feel intrusive; the per-user "don't ask again" and the one-at-a-time limit are the guardrails.

### Confirmation

- Unit tests per rule: a new client without links suggests adding them; a stopped competitors run suggests trying again with its reason; a dismissed key is not suggested again for that user.
- Playwright: the notification shows, Yes opens the assistant with the message, Don't ask again sticks after reload; chat choices render as buttons and send their message.
- Review checklist: a pull request adding a process adds its suggestion rule and returns its run to the assistant.

## Pros and cons of the options

### Option 1, rules plus choices plus a guide

- Good, because predictable, cheap and respectful of ADR-0002.
- Bad, because rules need maintaining.

### Option 2, an LLM that watches and decides

- Good, because it might notice things nobody wrote a rule for.
- Bad, because it spends on every page view, is unpredictable, and lets a model choose what happens next, against ADR-0002.

### Option 3, static help text

- Good, because trivial.
- Bad, because it does not know where this client stands.

## Revisit triggers

- People dismiss more than half of a suggestion key: reword or remove it.
- Feedback in Langfuse shows a playbook step people skip: change the playbook.

## Challenges to the brief

None.
