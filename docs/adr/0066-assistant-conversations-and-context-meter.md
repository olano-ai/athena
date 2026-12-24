---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: []
informed: [content planner]
supersedes: []
related: [ADR-0020, ADR-0035, ADR-0055, ADR-0056]
---

# ADR-0066: The assistant keeps many conversations, and shows the context each answer used

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

ADR-0056 gave each staff member one conversation that follows them across pages, and a bin icon that cleared it. The owner asked for what chat tools usually have: several conversations, their history, starting a new one, renaming and deleting, and a view of how big the context is. Two choices follow. How are conversations kept and chosen? What does "context size" mean when Athena sends a fixed window of recent messages each turn?

## Decision drivers

- The owner's request: threads, history, new, rename, delete, context size.
- The open conversation should still follow the user across pages (ADR-0056).
- Any number shown must be true, not a guess at a vendor's limit (CLAUDE.md rule 10).
- No extra spend: titles must not need a model call.

## Considered options

1. **Many conversations per user, chosen in the panel; the context shown is the prompt the model actually read for the latest answer, as metered, with how many recent messages it still sees.**
2. Many conversations, with context shown against each model's context window from config.
3. Keep one conversation and only add "clear".

## Decision outcome

**Chosen option 1.**

- **Storage.** `assistant_thread` gains `title` and `deleted_at`. A user's conversations are their threads that aren't deleted, most recently used first.
- **API.**
  - `GET /api/assistant/threads` lists them.
  - `POST /api/assistant/threads` starts one, reusing an empty, untitled latest one rather than piling up empty chats.
  - `PATCH /api/assistant/threads/{id}` renames.
  - `DELETE /api/assistant/threads/{id}` deletes: the messages go, and the audit log keeps what was done.
  - `GET /api/assistant/thread?thread_id=` opens one.
  - `POST /api/assistant/chat` takes `thread_id`. Without one, the latest conversation continues, as before.
  - A deleted or someone else's conversation answers 404.
- **Titles.** A user's name for the conversation, else the first typed question (shortened at 60 characters), else "New chat". No model call.
- **The panel.**
  - A Conversations button opens the list, where each conversation can be opened, renamed or deleted (deleting asks first).
  - New chat starts one.
  - The bar under the header shows the open conversation's name (click to rename) and the context meter.
  - The panel remembers the open conversation for the browser session, so another page or a reload reopens it.
- **Context.**
  - Each assistant message stores `input_tokens`: the largest prompt the model read while writing it, from the metered calls (instructions, the page, the last 16 messages and the tool results).
  - The bar shows the latest answer's figure, and once a conversation is longer than 16 messages, how many of them the assistant still sees.
  - Turns with no client on screen now record their cost and tokens on the message too; they were metered before, but the message showed US$0.

### Consequences

- Good, because separate topics stay separate, and old conversations can be found and continued.
- Good, because the context figure is what was actually sent and billed, so it is true for whichever model answered.
- Bad, because there is no "out of N" limit next to the figure. Model context windows are vendor facts we have not checked. The tooltip explains what the number counts.
- Bad, because a long conversation still sends only its last 16 messages. The bar says so, but older messages are not summarised.

### Confirmation

- Tests (backend):
  - a new conversation, then chatting in it, then continuing an earlier one by `thread_id`;
  - the list order and titles, renaming, and deleting with a 404 afterwards;
  - no pile of empty chats;
  - `input_tokens` is the context reported.
- E2E (desktop and iPhone, axe): new chat, the list, opening an earlier conversation and chatting there, renaming from the bar, deleting with confirmation, and the token figure.

## Pros and cons of the options

### Option 2: against each model's window

- Good, because it would show how close a conversation is to the limit.
- Bad, because it needs a context window per model in config, checked against each vendor. That is worth adding when long conversations start to matter.

### Option 3: one conversation

- Bad, because it is what the owner asked to change.

## Revisit triggers

- Conversations regularly run past 16 messages and answers lose track: summarise older messages, or raise the window.
- Model context windows are added to `config/models.yaml`: show the figure against the limit.

## More information

- Amends [ADR-0056](0056-assistant-manual-auto-and-plan-modes.md): "one conversation per staff member" becomes "many conversations; the open one follows you".
