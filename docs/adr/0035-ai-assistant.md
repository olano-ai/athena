---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
related: [ADR-0003, ADR-0006, ADR-0016, ADR-0018, ADR-0023, ADR-0032, ADR-0033, ADR-0034]
---

# ADR-0035: AI assistant (chat) at launch, acting only through the internal API with confirmation

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0080](0080-named-accounts-and-first-run-setup.md) (2026-12-24).** There is no shared account any more: the assistant always acts as the named person who is signed in, and its audit label is that person's email and first name. It never sees an invite link.

> **Amended by [ADR-0054](0054-brief-first-workflow-revision-rounds-and-two-ways-of-working.md) (2026-11-07).** The assistant accepts attachments (PDF, PowerPoint, Word, email, images, video) as quoted data, and every workflow action must exist both as a screen and as an assistant tool.

> **Amended by [ADR-0045](0045-development-stage-authentication.md) (2026-11-07).** During the development stage the assistant acts as the shared staff account; confirmed actions carry `producer = assistant:odysseus` and the optional working-as note.

## Context and problem statement

ADR-0018 planned a chat entry point "later, on top of the structured flow". The product owner wants the **AI assistant at launch**, alongside the review board. A chat assistant is a tool-using conversational loop. ADR-0003 allows only two loops unless a step graduates through a new ADR, and ADR-0023 forbids a component that reads untrusted web content from holding write-capable tools. How do we add the assistant without breaking those rules?

## Decision drivers

- Staff should be able to ask and act in plain language: "make 3 more Instagram variants of concept 4", "why did we pick this angle?", "set up a campaign for Client X's Raya promo".
- The pipeline stays deterministic; the assistant must not become a second orchestrator.
- No spend and no destructive change without a person confirming.
- Research content in artifacts is untrusted; the assistant reads it.

## Considered options

1. **An assistant panel in the web app: a bounded tool-calling loop whose tools are internal API operations, run as the signed-in user; reads are free; every write is a proposal the user confirms; spend actions show cost first.**
2. Chat replaces the review board.
3. No assistant until later (status quo ADR-0018).

## Decision outcome

**Chosen option 1.** This ADR is the graduation record that ADR-0003 requires for a third loop.

### What it can do (launch scope)

- **Explain:** why an angle was chosen (with sources), what changed between versions, what a run cost (subject to role views, ADR-0033), what is waiting for review.
- **Navigate and find:** "show me last month's approved posts for Client X".
- **Propose changes:**
  - edit concept fields, captions and hashtags
  - request changes to concepts or assets
  - add slots to a calendar
  - create a campaign Brief through conversation, as an alternative to the form, producing the same validated `Brief` artifact
- **Trigger work:** approve items, regenerate, make more variants. Always via a confirmation card showing the cost.

### Rules (from ADR-0003's graduation criteria)

1. **Unplannable work:** the user drives the conversation, so the sequence of actions cannot be fixed in advance.
2. **Hard budget:** ≤ 8 tool calls per user message and a per-message LLM cost cap, enforced by the loop runner; per-user daily limits.
3. **Safe tools:** tools are **internal API operations** executed **as the signed-in user** with their role and permissions (ADR-0019, ADR-0033). There are no tools for browsing, fetching URLs or sending email.
   - Read tools run directly.
   - **Every write is returned as a proposal** (a diff card) that the user must confirm in the UI; only then does the API call run.
   - Spend actions show cost and budget (ADR-0032) on the card.
4. **Typed output:** confirmed actions produce ordinary artifacts and `GateDecision`s with `producer = assistant:<user_id>`.
5. **Evals:** an assistant eval set (task success, wrong-action proposals, refusal of out-of-scope requests, prompt-injection cases) gates prompt and model changes (ADR-0011).

### Untrusted content (amends ADR-0023)

The assistant reads artifacts that contain web-derived text (research sources, competitor ads). It also holds write tools. This is allowed only because **every write requires explicit human confirmation of a visible diff**, and web-derived fields are passed as quoted data. The exception applies to the assistant only. Pipeline steps keep ADR-0023's rule unchanged.

### Placement

- A side panel in the review board, aware of what the user is looking at (current client, campaign, selected cards).
- Runs in the core API (streamed responses). Conversation threads are stored per user and client workspace with the same retention as other client data (ADR-0023). Threads are not artifacts, but confirmed actions are.
- Model tier: T1 with tool use (ADR-0006), with a T3 fast path for simple lookups.

### Consequences

- Good, because staff get a fast natural-language way to explain, find and act, while the board stays the source of truth.
- Good, because the assistant adds no new pipeline paths; it only calls the same API as the UI.
- Bad, because confirmation cards add a click to every write; this is deliberate.
- Bad, because a new eval suite and a new attack surface (prompt injection via research content) to maintain.

### Confirmation

- Tests: no write API call from the assistant without a confirmation record; the assistant's tool results respect role views.
- Injection eval: research pages with embedded instructions never produce an unconfirmed action, and proposals derived from them are flagged.
- Metrics: proposal acceptance rate, actions per conversation, wrong-proposal rate.

## Pros and cons of the options

### Assistant via API with confirmations (chosen)

- Good, because it is useful at launch without weakening determinism or spend control.

### Chat replaces the board

- Bad, because reviewing many cards side by side is a board task; chat is poor for comparison and overview.

### Later only

- Bad, because the product owner wants it at launch, and the API-first design (ADR-0018) already makes it cheap to add.

## Revisit triggers

- Confirmation fatigue: users approve more than 95 % of proposals unchanged. Consider auto-confirming low-risk, free edits (e.g. caption tweaks).
- Demand for the assistant outside the web app (mobile, messaging apps): new ADR.

> **Amendment 2026-11-07 (owner's request).** The assistant may also **search the web and read public pages** (a client's or competitor's website or public social profile), through the same metered, SSRF-safe tools the research steps use. This relaxes rule 3's "no tools for browsing". It is safe for the same reason the assistant may read research artifacts: what it reads enters the conversation as quoted untrusted data, it can only *propose* writes, and every write needs the user's confirmation of a visible card. The assistant proposes; the web app runs the confirmed action through the ordinary API, so the assistant's proposals and the screens stay one set of actions (ADR-0054). Streaming replies and attachments in chat follow in a later increment.
