---
status: Accepted
date: 2026-11-13
deciders: [cchacons]
consulted: []
informed: [content planner]
supersedes: []
related: [ADR-0010, ADR-0019, ADR-0028, ADR-0032, ADR-0035, ADR-0056, ADR-0073]
---

# ADR-0079: The assistant reaches the whole API: any read as the signed-in person, any change as a proposal, secrets typed on the card

> **Implementation:** ✅ Completed: `api_read`, `api_describe` and `api_call` over a catalogue built from the app's OpenAPI, secret fields typed on the card, Auto mode only for harmless changes, DataForSEO tools, and a test that fails when an endpoint is neither reachable nor excluded with a reason (checked 2026-11-13; kept in step with the [ADR index](README.md#index))

## Context and problem statement

The owner wants everything Athena can do to be doable from the chat: configure, run and read every tool. On 2026-11-13 the assistant had 18 named read tools and 27 named actions, against about 170 staff endpoints. It could not reach most settings (providers and keys, models, web search, webhooks, API keys, client review links), operations, reels, presets, layout kits, funding, the team, Meta publishing, plan versions or DataForSEO. Each new feature needed a hand-written tool and a hand-written case in the panel, so the chat fell further behind with every release.

## Decision drivers

- Everything in the chat, and it stays that way as features ship, without remembering to add a tool.
- The same rules as the screens: the person's role and assigned clients (ADR-0019, ADR-0032); every write a proposal (ADR-0035).
- A key, token or password never passes through a model (ADR-0028, CLAUDE.md rule 11).
- Auto mode never applies anything that spends, deletes, approves, publishes or changes settings by itself (ADR-0056).

## Considered options

1. **Generic access to the API.** One read tool and one action over a catalogue generated from the app's OpenAPI, with a test that keeps the catalogue complete.
2. **A named tool and action for every endpoint.** About 120 more hand-written pieces in the loop and the panel.
3. **Leave settings and operations to the screens.** The assistant links to them.

## Decision outcome

**Chosen option 1.**

- **The list.** `api_access.catalogue()` lists every endpoint from the app's OpenAPI, except a short `EXCLUDED` list with reasons:
  - signing in and out;
  - the assistant itself;
  - the client's review page and the public API;
  - provider callbacks, the health check and file bytes.

  One line per endpoint (method, path, summary) reaches the model inside the tool descriptions.
- **Reading.** `api_read(path)` sends a GET in-process with the person's own session cookie, so roles and client assignments apply exactly as on the screens. The JSON is scrubbed of secret-looking fields, truncated, and quoted as untrusted data. Files (CSV exports, logos) are linked, not read. `api_describe(method, path)` returns an endpoint's parameters and body shape.
- **Changing.** `api_call(method, path, body)` is a proposal. The server checks it against the catalogue before the card is shown; a wrong path or a guessed secret goes back to the model to fix. The panel sends it through `packages/api-client` (`api.call`).
- **Secrets.** Request fields that carry a secret are listed in `SECRET_INPUTS`, today a provider key's `value` and a Meta Page `token`. They must hold `<ask the person>`. The card shows a password box, sends what the person types straight to the API, and keeps nothing. A response that returns a secret once (a new API key, a webhook signing secret) is shown on that card only. It is never recorded, and never in the note the assistant reads next.
- **Auto mode.** An `api_call` applies by itself only on the `AUTO_OK` list: dismissing a suggestion, marking attention handled, marking feedback read, the web-search order. Everything else waits for Apply.
- **DataForSEO.** `search_demand`, `google_results` and `google_trends` are read tools. Each passes the agency's monthly cap and is metered to the agency at the cost DataForSEO states (ADR-0010).
- **Named tools and actions stay** for the common work, with live steps (ADR-0067) and tailored cards. The generic path covers the rest.
- **Kept honest.** `tests/test_assistant_api_access.py` fails when:
  - an endpoint is neither in the catalogue nor excluded with a reason;
  - a request field that looks like a secret is not in `SECRET_INPUTS`.

### Consequences

- Good, because a new endpoint is reachable from the chat the day it ships.
- Good, because permissions are the API's own: the assistant cannot do what the person could not.
- Good, because keys are configured from the chat without ever entering a prompt.
- Bad, because the catalogue adds about 4,000 tokens to each turn's system prompt, a small cost per message.
- Bad, because generic cards say less than tailored ones: they show the summary and the change, but no live steps for long work. Work that needs live steps keeps a named action.
- Bad, because the model must pick the right endpoint and body. `api_describe` and the server check help, but a wrong but valid call is possible. The person sees it on the card before Apply.

### Confirmation

- `tests/test_assistant_api_access.py` covers:
  - reads as the person, with the API list in the prompt;
  - permissions kept (a bad session is refused);
  - excluded and unknown paths refused, and files linked rather than read;
  - api_call checked, with a guessed secret rejected and the placeholder kept;
  - Auto mode applying only harmless calls;
  - body shapes from `api_describe`, and secrets scrubbed from responses;
  - the coverage and secret-field guards;
  - DataForSEO tools metered, or saying how to set them up.
- Playwright: a proposed change that needs a key shows a password box, keeps Apply disabled until it is filled, sends the key straight to the API, and keeps it out of everything the assistant reads.

## Pros and cons of the options

### Generic access

- Good, because complete by construction, and cheap to keep that way.
- Bad, because a larger prompt, and more judgement left to the model.

### A named tool per endpoint

- Good, because each card can be tailored.
- Bad, because about 120 more pieces, and the chat falls behind whenever one is forgotten.

### Screens only

- Good, because nothing new to build.
- Bad, because it is not what the owner asked for.

## Revisit triggers

- The prompt's size or cost becomes a problem: send the catalogue only on request (an `api_list` tool) instead of every turn.
- A wrong-but-valid `api_call` causes harm: add more paths to the always-confirm treatment, or a dry run.
- A new endpoint returns a secret in a field name the scrubber does not know: add it to `SECRET_OUTPUTS` and the guard.
