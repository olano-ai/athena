---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: []
informed: [content planner]
supersedes: []
related: [ADR-0035, ADR-0050, ADR-0067]
---

# ADR-0070: Every error says how to fix it, links to the fix, and offers Ask Athena

> **Implementation:** ✅ Completed: shared error help in every problem box, picture, plan, run, brief, social, competitor and Models errors; a lost logo is fetched again (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

Staff saw errors such as "The brand logo is missing from file storage…" with no button to act on and no way to get help. Some messages explained the cause but not the fix. Some gave a fix that did not work: uploading a new logo did not change the brand kit that production reads. Others were vague, such as "A file this picture needs (the client's photo, a reference picture or the logo) is missing". The assistant (ADR-0035) can read the page and propose fixes, but nothing connected an error to it. How should errors reach staff?

## Decision drivers

- Staff should never be left with an error and no next step.
- One look, one click: the fix is a button, not a description of where to go.
- The assistant already knows the page, so asking it should take one click.
- Errors Athena can fix by itself should not reach staff at all.

## Considered options

1. **A shared error help on every error:** numbered "How to fix it" steps, a button to the place that fixes it, and "Ask Athena". Athena also recovers by itself from the errors it can.
2. Rewrite each error message to include its fix, with no shared component.
3. A help page listing known errors.

## Decision outcome

**Chosen option 1.**

- **Shared help.** `ErrorHelp` (and `ResultBox` with `ok={false}`, which embeds the same `FixSteps`) shows the message, then:
  - **How to fix it:** numbered steps from `apps/web/src/lib/fixes.ts`. The table matches the API's messages, and errors it doesn't know get general steps.
  - **A button that goes to the fix** where one place fixes it: the client's Files, Providers and keys, Spend, the client's connection or the brand library.
  - **Ask Athena:** opens the assistant and sends the error with where it happened, asking what went wrong and how to fix it. Any change the assistant proposes is still confirmed by a person (ADR-0035). The button is hidden where there is no assistant, such as the sign-in page.
- **Pages register their client** with the assistant (`useAssistantPage`), so the steps, the buttons and Ask Athena point at the right client.
- **Recover before reporting.** A brand logo missing from file storage is taken from a newer uploaded logo file, or downloaded again from the address the brand library found it at, and stored again. Only when both fail does the picture stop, with steps that work.
- **Messages name what failed.** "A file this picture needs" is replaced by the specific file where the code knows it.
- **Convention.** New error messages get an entry in `fixes.ts` when the general steps don't fit (CLAUDE.md rule 19).

### Consequences

- Good, because every error now ends in an action: a button, steps, or the assistant.
- Good, because the most common recent failure (files lost before Spaces) heals itself for logos.
- Bad, because `fixes.ts` matches message text: rewording a backend message can silently fall back to the general steps. The end-to-end test covers the most common one.
- Bad, because Ask Athena costs a small model call each time it is pressed.

### Confirmation

- Playwright: a picture that could not be made shows "How to fix it", a link to the client's files, and Ask Athena, which sends the error to the assistant. This runs at desktop and iPhone widths with axe.
- `tests/test_blob_missing.py`: a lost logo is downloaded again; when it cannot be, the message gives working steps.
- Review: a new `text-bad` or `role="alert"` error that does not use `ErrorHelp` or `ResultBox` is sent back.

## Pros and cons of the options

### Shared error help

- Good, because it is consistent everywhere and adds the assistant.
- Bad, because it matches on message text.

### Rewrite each message

- Good, because there is no table to keep in step.
- Bad, because it gives no buttons, no assistant, and long messages.

### A help page

- Good, because it is cheap.
- Bad, because nobody leaves an error to read a help page.

## Revisit triggers

- Backend errors gain stable codes: switch `fixes.ts` from message text to codes.
- Staff press Ask Athena on the same error often: give that error a direct fix or a self-heal.
