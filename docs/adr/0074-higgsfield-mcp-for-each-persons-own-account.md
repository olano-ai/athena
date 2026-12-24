---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: []
informed: [content planner]
supersedes: []
related: [ADR-0020, ADR-0028, ADR-0035, ADR-0047, ADR-0048, ADR-0056]
---

# ADR-0074: Each person connects their own Higgsfield account through MCP, and Athena acts as their agent (amends 0028, 0047)

> **Implementation:** ✅ Completed: connect, sealed tokens with refresh, the person's Higgsfield tools in the assistant, confirmed calls (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

ADR-0028 and ADR-0047 allowed a client's own Higgsfield plan through Higgsfield's MCP server. They kept that connection behind a feature flag until Higgsfield confirmed in writing that a hosted app may act on its customers' accounts. Higgsfield's terms put the responsibility on the account holder for what "an agent" generates through MCP.

The owner sees it differently. Athena is each person's own AI agent, today the two founders'. Anyone who uses it later connects their own Higgsfield account to their own Athena agent, as they would connect it to Claude or ChatGPT. On that reading the terms are already met, and no written confirmation is needed.

Higgsfield's MCP server (`https://mcp.higgsfield.ai/mcp`, checked 2026-11-08) supports standard MCP authorization: protected-resource metadata, an authorization server with dynamic client registration, PKCE and refresh tokens. Every generation through it spends the account's plan credits. How do we turn it on?

## Decision drivers

- Use the owner's and team's own Higgsfield plans (Nano Banana Pro, video, upscaling, background removal) without new agency spend.
- The account holder stays in control: their account, their credits, their confirmation.
- Tokens are secrets (ADR-0028): sealed, never logged, never in a model's context.
- No vendor facts in code (CLAUDE.md rule 10).

## Considered options

1. **Each person connects their own Higgsfield account with OAuth.** The assistant uses that person's tools, and a call that can spend credits runs only after they confirm it.
2. **Keep the feature flag** until Higgsfield confirms in writing (ADR-0028 as written).
3. **One agency Higgsfield plan through MCP** for everyone.

## Decision outcome

**Chosen option 1**, the owner's decision on 2026-11-08.

- **Per person, not per client.** The connection belongs to the signed-in person (`user_connection`). Each person connects their own account; nobody's account is used by someone else.
- **Connecting.** Settings, "Your Higgsfield account", runs standard MCP authorization:
  - Athena reads the server's protected-resource metadata and the named authorization server's metadata.
  - It registers itself as a public client and sends the person to sign in with PKCE (S256).
  - It exchanges the code at `/api/me/higgsfield/callback`.

  The state is single use, expires after 15 minutes and must belong to the signed-in person. Access and refresh tokens are sealed (ADR-0028), and the access token is refreshed when it expires or is refused. Only the server address and the date it was checked live in `config/higgsfield_mcp.yaml`; endpoints are discovered.
- **Using it.** The assistant (ADR-0035) gets:
  - `higgsfield_tools`: the person's tools, as the server lists them.
  - `higgsfield_read`: runs only tools the server marks read-only (`readOnlyHint`), such as the credit balance.
  - `higgsfield_call`: a proposal for anything else. It is on the always-confirm list, so even Auto mode (ADR-0056) waits for Apply, and the card says it spends the person's own credits.
- **Results.** Results come back to the chat as text and links, and also land in the person's Assets at higgsfield.ai. Tool output is untrusted input (ADR-0023).
- **Records.** Each call is recorded as a usage event on the person's own plan with no USD cost, because credits are Higgsfield's unit (ADR-0020), plus an audit event.
- **Amends ADR-0028 and ADR-0047.** The written-confirmation condition and its feature flag are dropped. The `higgsfield_mcp` transport is the person's own plan, not only a client's.
- **Unchanged.** Athena's own Higgsfield runs (catalogue images, all video) stay on the Higgsfield API (ADR-0047).

### Consequences

- Good, because the team can use Higgsfield's full MCP toolset from Athena on their own plans today.
- Good, because nothing spends without the account holder pressing Apply, and their tokens never leave the server.
- Bad, because the generated pictures are not yet Athena assets: they are links in the chat and in the person's Higgsfield Assets, not composited posts.
- Bad, because the tool names and arguments are Higgsfield's and can change; the assistant reads them each time, so a change can confuse a proposal until the model adapts.
- Neutral, if Higgsfield later says hosted agents need its approval, this decision is revisited.

### Confirmation

- `tests/test_higgsfield_mcp.py`, against a fake Higgsfield:
  - discovery, registration and PKCE;
  - a wrong state and a reused sign-in link are refused;
  - tokens are sealed;
  - the assistant cannot run a credit-spending tool without confirmation;
  - an expired token is refreshed once;
  - disconnecting.
- Playwright: connecting in Settings, and Apply on a Higgsfield proposal, at desktop and iPhone widths with axe.

## Pros and cons of the options

### Each person's own account

- Good, because it matches how Higgsfield's own help describes MCP: an agent connected to your account.
- Bad, because every person has to connect, and each needs a paid Higgsfield plan.

### Keep the flag

- Good, because it is the most cautious.
- Bad, because the feature waits indefinitely on a reply.

### One agency plan through MCP

- Good, because there is a single connection.
- Bad, because everyone shares one account and its responsibility, which is what the terms warn about.

## Challenges to the brief

ADR-0028 asked for Higgsfield's written confirmation first. The owner judges Athena to be each person's own agent, which the terms already cover. This ADR records that judgement instead of leaving the code to diverge silently.

## Revisit triggers

- Higgsfield's terms or help start treating hosted agents differently from personal agents.
- Staff want Higgsfield results as Athena assets: import them into the media library or a post (ADR-0069, ADR-0037).
- Campaign production should be able to pay with a person's Higgsfield plan: add it as a funding choice (ADR-0028).
