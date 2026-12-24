---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
consulted: []
informed: []
supersedes: []
related: [ADR-0003, ADR-0006, ADR-0011, ADR-0020, ADR-0035, ADR-0053]
---

# ADR-0055: The assistant gets its own model rows, a reasoning level per row, and a Fast or Thorough switch

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

ADR-0035 put the assistant on T1 ("Planning and concepts"), with a T3 fast path that was never built. Staff could not move the chat to another model without also moving campaign planning, and could not trade speed for depth per message. The owner asked for a model picker and a reasoning level in the chat. How much choice belongs in the panel, and how much in Settings, Models (ADR-0053)?

## Decision drivers

- Model choice stays recorded, versioned and reversible, as ADR-0053 requires; nothing in a chat message should bypass it.
- Spend must stay predictable and metered (ADR-0020): a free-text model picker would let any message run on the most expensive model.
- Staff want a quick way to ask a cheap question and a way to ask a hard one.
- OpenAI, Anthropic and Gemini each take a reasoning level, under different names.

## Considered options

1. **Two assistant rows in Settings, Models (Fast and Thorough), each with a model, a fallback and a reasoning level; a Fast or Thorough switch in the panel.**
2. A full model dropdown and reasoning dropdown in the panel, per message.
3. Keep the assistant on T1 and add only a reasoning level.

## Decision outcome

**Chosen option 1.**

- Two new task types, `CHAT` ("Assistant: Thorough") and `CHAT_FAST` ("Assistant: Fast"), sit beside T1 to T3 in Settings, Models and are saved in the same `model_routing_version` rows.
- Every row may carry a **reasoning level**: `low`, `medium` or `high`, or none for the model's own default. `config/models.yaml` lists the levels each model accepts; a row whose model takes none (image models) cannot save one. A fallback that does not take the level runs at its own default. Adapters send it as OpenAI `reasoning.effort`, Anthropic `output_config.effort` and Gemini `thinkingLevel`, with room above the answer's token limit for the thinking, and Gemini's thinking tokens are metered as output.
- The panel shows a **Fast or Thorough** switch. Each message sends `mode`; the gateway routes `assistant.turn` to `CHAT_FAST` or `CHAT` instead of the prompt's tier. Thorough is the default; the switch is remembered per browser.
- Defaults: Thorough is GPT-6.1 Sol at high reasoning, falling back to Claude Sonnet 5.5; Fast is GPT-6 Luna at low, falling back to Claude Haiku 5.5. Staff change them in Settings like any other row.
- The Anthropic adapter no longer forces `tool_choice`: Claude Opus 5.5 and Sonnet 5.5 refuse a forced tool with a 400, which is not a fault the gateway falls back from. It offers the `respond` tool with `auto` and asks for it in the system prompt; the gateway's validation and one repair call cover a reply without it.

### Consequences

- Good, because the chat can run on OpenAI (or the ChatGPT plan) without moving planning, and every choice is still a recorded version.
- Good, because the panel offers one plain choice, and its cost range is set by an admin, not by each message.
- Good, because the Claude models work again for every task type.
- Bad, because there are now seven rows in Settings, Models, and a row's reasoning level is easy to overlook.
- Bad, because the switch does not name the model it uses; staff see that only in Settings.
- Bad, because without a forced tool a Claude reply can come back as plain text, which costs a repair call when it does not validate.

### Confirmation

- Tests: the switch routes to `CHAT_FAST` or `CHAT` with the row's reasoning level; a reasoning level saves and is refused on a model that takes none; each adapter sends the level its own way; Gemini thinking tokens are metered; the Anthropic request uses `tool_choice: auto`.
- E2E: the switch is sent with each message, remembered, and accessible on desktop and iPhone widths; the Settings row saves a level.
- The assistant eval set (ADR-0035) runs against both rows once the harness exists.

## Pros and cons of the options

### Option 2: a full picker in the panel

- Good, because it is the most flexible.
- Bad, because it bypasses ADR-0053's versioned choices and the "not evaluated" label, and any message can run on the costliest model.

### Option 3: T1 plus a reasoning level

- Good, because it adds nothing to Settings.
- Bad, because the chat and campaign planning still cannot use different models, which is what prompted the request.

## Challenges to the brief

This replaces ADR-0035's "T1 with tool use, with a T3 fast path" with the two rows above. The rest of ADR-0035 stands. The `assistant.turn` prompt keeps `tier: T1` in its front-matter for evals; the gateway's `task` argument overrides it for routing.

## Revisit triggers

- The eval harness shows one row consistently worse than the other on the assistant set.
- Staff ask which model answered: show it on each reply (it needs a column on `assistant_message`).
- A provider drops or renames a reasoning level.

## More information

- Vendor facts checked 2026-11-07: Claude API docs (forced `tool_choice` is a 400 on Opus 5.5 and Sonnet 5.5; `output_config.effort` takes low to max); Firebase AI Logic's thinking page (Gemini 4 Argon and 3.8 Flash take low to high, "minimal" is a 400). For GPT-6.1 Sol and GPT-6 Luna only third-party guides were found (low to max); confirm on OpenAI's own model pages.
