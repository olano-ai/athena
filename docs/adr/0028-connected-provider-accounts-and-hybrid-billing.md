---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
related: [ADR-0017, ADR-0019, ADR-0020, ADR-0023, ADR-0027, ADR-0032]
---

# ADR-0028: Connected provider accounts (OpenAI, Higgsfield) with hybrid billing

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0053](0053-provider-credentials-and-model-choice-in-the-console.md) (2026-11-07).** In development, agency keys may be entered in the console, encrypted under an App Platform master key instead of Cloud KMS, and the ChatGPT plan connects through Codex login now.

> **Amended by [ADR-0047](0047-generation-providers-revised.md) (2026-11-07).** Higgsfield's documentation states that MCP and CLI use falls under its Developer Terms, with the account holder responsible for what an agent generates, and that every generation spends plan credits. Client-connected accounts may also include a Google AI Studio key for Nano Banana Pro, like the OpenAI key. Agency-managed Higgsfield generation uses the API, not MCP.

> **Amended by [ADR-0074](0074-higgsfield-mcp-for-each-persons-own-account.md) (2026-11-08).** The condition of Higgsfield's written confirmation and its feature flag are dropped: Athena acts as each person's own agent, so each person connects their own Higgsfield account through MCP in Settings and the assistant uses it, with every credit-spending call confirmed.

> **Amended by [ADR-0032](0032-internal-agency-tool-scope.md) (2026-11-07).** The agency's own OpenAI and Higgsfield accounts are the default. Optional per-client connected accounts are for clients who pay their own provider bills. Generation-credit rules don't apply while there is no customer billing.

## Context and problem statement

ADR-0020 has Athena pay every provider and resell usage as credits. The product owner wants users to be able to **connect their own OpenAI account** ("OpenAI membership") and their own **Higgsfield account**, so that image and video generation can run on the user's own allowance. Agencies often already pay for these tools, and some SMEs prefer to pay providers directly.

There are two ways to connect OpenAI:

- **OpenAI API key.** Works today. Usage is billed to the user's OpenAI developer (Platform) account. A ChatGPT Plus/Pro membership does **not** include API usage.
- **"Sign in with ChatGPT" plan usage.** Announced at OpenAI DevDay (29 Sep 2026). A Plus/Pro user grants an app permission to spend their ChatGPT plan allowance on eligible Responses API calls, with a weekly cap per app. It is a limited partner trial: hosted, paid apps must apply. One third-party guide says image generation is excluded from plan usage. That is not confirmed in OpenAI's docs.

Higgsfield connects through its hosted MCP server with OAuth. A paid Higgsfield plan is required, and generations spend that plan's credits.

How do connected accounts work, who pays for what, and how do we stay safe and predictable?

## Decision drivers

- SMEs must be able to start with **nothing extra**: no OpenAI or Higgsfield account required.
- Users who connect an account must not be charged twice for the same generation.
- Never spend a user's provider allowance, or Athena's money, without them seeing it first (ADR-0016, ADR-0020).
- Connected credentials are high-value secrets (ADR-0023).
- Provider terms for third-party use must be respected.

## Considered options

1. **Hybrid: Athena-managed accounts and credits by default; users may connect their own OpenAI (API key now, ChatGPT plan later) and Higgsfield accounts; generation on a connected account is not charged as generation credits.**
2. Users' own accounts only (Athena never pays for generation).
3. Athena-managed accounts only (status quo, ADR-0020).

## Decision outcome

**Chosen option 1.**

### Connections

| Connection | How | Available | Funds |
|---|---|---|---|
| **OpenAI API key** | User pastes a project-scoped API key; we validate it with a cheap call on save | Phase 3 | GPT Image calls (and later, optionally, OpenAI text steps) |
| **Sign in with ChatGPT** (plan usage) | OAuth with the plan-usage scope; weekly cap shown and set by the user in ChatGPT | When OpenAI approves Athena as a partner **and** confirms which calls are covered | Only calls OpenAI confirms are eligible. If image generation is not eligible, the connection is offered for text steps or not offered at all. |
| **Higgsfield** | OAuth via Higgsfield MCP | Phase 3 for images and utilities, Phase 5 for video; after written confirmation from Higgsfield that a hosted app may act on customers' accounts | Higgsfield image, video and utility calls (ADR-0027) |

- Connections are made by an organisation **owner or admin** (ADR-0019). They are stored at **organisation level** with an optional **per-workspace override**, so an agency can use each client's own account for that client's workspace.
- The connection settings page shows status, last used and usage this month for each connection, plus **Disconnect**. Disconnecting deletes our stored credentials immediately and revokes tokens where the provider allows it.

### Funding rules (who pays)

- Each generation call resolves a **funding source**: `connected:<provider>` if the workspace or organisation has a working connection for the routed provider and the user has enabled it, otherwise `athena`.
- **Connected generation is not charged as generation credits.** Athena still charges credits for its own work on every run: research, LLM steps, QA checks, compositing, storage. These are shown as **platform credits**. The price list in ADR-0020 gains a per-asset platform fee for connected generation, so margin does not depend on generation resale.
- **No silent switching.** If a connected account fails (quota exhausted, ChatGPT weekly cap hit, revoked token), the work item goes to `needs_attention` with a clear message: "Your OpenAI quota ran out — top up, or continue with Athena credits (est. X credits)". We never fall back from a user's account to Athena-paid generation, or the other way, without an explicit choice. A per-workspace setting "if my account fails, use Athena credits automatically" may be enabled by an admin.
- Routing (ADR-0027) receives the set of usable providers and funding sources for the run.

### Estimates and caps

- The **Gate 1 estimate** (ADR-0016) is split into: platform credits, Athena-paid generation credits, and estimated usage on each connected account (OpenAI in USD; Higgsfield in Higgsfield credits), **including the QA retry budget** (ADR-0014). The user approves all three.
- For connected accounts we cannot reserve the provider's balance. Instead we enforce our own **per-run cap on connected spend**, defaulting to estimate + 20 %, editable by the user. A step that would exceed it stops and asks.
- Usage on connected accounts is still metered in `usage_event` (ADR-0020) with `funding_source`, so users see what Athena spent on their behalf, and provenance records it.

### Security (amends ADR-0023)

- Credentials (API keys, OAuth refresh tokens) are stored **envelope-encrypted** with a per-tenant data key from Cloud KMS, in a dedicated `provider_connection` table with RLS (ADR-0019). Decryption happens only inside the provider client at call time.
- Credentials are never logged, never placed in LLM context, never returned by the API (only a masked suffix), and never exposed through Athena's external MCP servers (ADR-0017).
- OAuth uses the minimum scopes. API keys are validated on save, and failures are not retried in a loop.
- Data sent with a connected account is processed under **the user's own agreement with that provider**. The connection screen says so. Our subprocessor list notes it.

### Provider terms

- **OpenAI:** submit the "Sign in with ChatGPT" plan-usage partner interest form in Phase 0. Follow OpenAI's branding and consent requirements. Ship the API-key connection without waiting.
- **Higgsfield:** get written confirmation that a hosted SaaS acting for its customers' accounts through MCP is allowed under the developer terms. Until then, the Higgsfield connection stays behind a feature flag for internal and design-partner testing only.

### Consequences

- Good, because SMEs can start with nothing extra, while agencies and power users can bring accounts they already pay for.
- Good, because generation price risk shifts to the provider account for connected users, and Athena's margin rests on platform credits.
- Good, because the funding source is explicit in every estimate, ledger entry and provenance record.
- Bad, because more states to explain (three funding columns in estimates) and more failure modes (expired keys, exhausted quotas, weekly caps) that pause runs.
- Bad, because a store of customers' provider credentials is a high-value target; it raises our security bar.
- Bad, because the ChatGPT-membership connection depends on OpenAI's approval and may never cover image generation. The API-key connection is the dependable path.
- Neutral, platform-credit pricing must be designed so connected users still find Athena worth paying for.

### Confirmation

- Tests: funding resolution for every combination of connections and settings; no Athena-paid generation for a run whose user disabled the fallback; capture on connected funding never touches generation credits.
- Security tests: credentials never appear in logs, traces, API responses or LLM prompts (canary key in CI).
- Product metric: share of runs with connected funding; connected-account failure rate and how often users then choose Athena credits.

## Pros and cons of the options

### Hybrid (chosen)

- Good, because it serves both SMEs (zero setup) and agencies (bring their own).
- Bad, because the most complex billing model of the three.

### Users' own accounts only

- Good, because Athena never carries generation cost.
- Bad, because every SME would need paid OpenAI and Higgsfield accounts before seeing any value, which is heavy onboarding friction for our core market.

### Athena-managed only

- Good, because simplest.
- Bad, because it doesn't meet the product owner's request, and agencies would pay twice for tools they already have.

## Revisit triggers

- OpenAI approves Athena and confirms which calls plan usage covers: enable or drop the ChatGPT connection accordingly.
- Higgsfield's answer on hosted use of customer accounts.
- More than 50 % of runs use connected funding: revisit platform-credit pricing.
- Connected-account failures pause more than 10 % of runs: improve pre-flight checks (e.g. a balance check before Gate 1 where providers expose one).

## More information

- Facts checked 2026-11-07 via secondary sources (OpenAI and Higgsfield pages could not be fetched from this environment): "Sign in with ChatGPT" plan usage launched at DevDay on 29 Sep 2026 as a limited partner trial, draws on the same allowance as ChatGPT and Codex, and supports per-app weekly caps. ChatGPT subscriptions do not include API usage. Higgsfield MCP requires a paid plan, and its "unlimited" generations do not apply to MCP use.
