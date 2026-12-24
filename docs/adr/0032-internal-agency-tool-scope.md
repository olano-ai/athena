---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
related: [ADR-0016, ADR-0018, ADR-0019, ADR-0020, ADR-0022, ADR-0024, ADR-0026, ADR-0028]
---

# ADR-0032: Athena is an internal agency tool first; customer billing and self-serve SaaS are deferred

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0080](0080-named-accounts-and-first-run-setup.md) (2026-12-24).** Staff sign in with named accounts; the shared account and the Google allow-list are gone. An admin adds people in Settings, Team with one-time invite links.

> **Amended by [ADR-0044](0044-operations-console-budgets-and-cost-tracking.md) and [ADR-0045](0045-development-stage-authentication.md) (2026-11-07).** Budgets, spend tracking and the operations console are defined in ADR-0044. Staff sign-in during the development stage is one shared account; named Google accounts follow per ADR-0045.

## Context and problem statement

The initial ADRs assumed Athena would be sold to SMEs and small agencies: self-serve sign-up, prepaid credits with Stripe, a public API for agencies, and users connecting their own provider accounts. The product owner has clarified that **Athena is, for now, an internal product of the agency**, used by agency staff to produce content for the agency's clients. Pricing is out of scope for now.

Which parts of the architecture change, and which stay so that productising later remains possible?

## Decision drivers

- Ship value to the agency's own client work sooner by dropping SaaS-only machinery.
- Keep client data separated per client (confidentiality between clients still matters).
- Keep the option to productise later without a rewrite.
- Cost still matters internally: per-client cost tracking and budgets.

## Considered options

1. **Internal tool first: one organisation (the agency), one workspace per client; defer customer billing, self-serve onboarding and the public API; keep tenancy boundaries, metering and budgets.**
2. Keep building the full SaaS from day one.
3. Build a throwaway internal tool with no tenancy or metering.

## Decision outcome

**Chosen option 1.**

### What changes

| Area | Before | Now |
|---|---|---|
| Users | SME owners, agency staff | **agency staff**; **client reviewers** via signed links (ADR-0016) |
| Tenancy (ADR-0019) | many organisations | **one organisation** (the agency); **workspace = client brand**. Staff are assigned to the clients they work on; RLS keeps client data apart |
| Sign-in (ADR-0019) | self-serve, social login, organisations | agency staff only: **Google Workspace sign-in restricted to the agency's domain** through the same identity provider; self-serve sign-up disabled |
| Billing (ADR-0020) | prepaid credits, reservations, Stripe | **no customer billing.** Usage metering stays. **Per-client and per-campaign budgets in USD** replace credits; budget checks replace credit reservations; monthly **cost per client report** for internal margin and client invoicing |
| Connected accounts (ADR-0028) | users connect their own accounts; hybrid billing | the **agency's own** OpenAI and Higgsfield accounts by default; optional **per-client** connected accounts for clients who pay their provider bills directly. Funding-source tracking stays; generation-credit rules don't apply |
| Public API and webhooks (ADR-0018) | public `/v1` for agencies | **internal API only** (web app and AI assistant). The public API and external MCP access are deferred |
| Estimates at gates (ADR-0016) | credits | **USD cost and budget remaining**, visible to staff only (ADR-0033) |
| Cross-client learning (ADR-0026) | cross-tenant, aggregated, opt-out | across the agency's clients: patterns only, never one client's specifics (names, offers, assets) in another client's context |

### What stays

All pipeline ADRs (0001–0017, 0021–0031): artifacts, orchestration, invocation rules, providers, QA, gates, security, compliance, hosting. Workspace isolation, metering and the funding-source field stay, so productising later is additive.

### Provider access requests (Phase 0, confirmed by the product owner)

- Submit OpenAI's "Sign in with ChatGPT" plan-usage interest form. Note that, as an internal business tool, staff connecting personal ChatGPT plans for client work may not fit OpenAI's terms; the agency's API account is the default path.
- Ask Higgsfield in writing about MCP use for per-client accounts. Using the **agency's own** Higgsfield account is ordinary developer access and does not wait on the answer.

### Consequences

- Good, because the Stripe, credits ledger, self-serve onboarding and public API work leaves the critical path.
- Good, because sign-in is simpler and safer (agency domain only).
- Good, because per-client cost reports support the agency's own client billing.
- Bad, because some accepted ADRs now contain deferred sections; readers must check this ADR's table.
- Neutral, productising later requires a new ADR to restore billing, onboarding and the public API, building on the metering and tenancy kept here.

### Confirmation

- No Stripe, credit-ledger or public-API work appears in the roadmap before a productisation ADR.
- Access tests: a staff member not assigned to a client cannot read that client's workspace.

## Pros and cons of the options

### Internal tool first (chosen)

- Good, because the fastest path to real use, with the architecture kept SaaS-ready.

### Full SaaS now

- Bad, because months of billing and onboarding work no internal user needs.

### Throwaway tool

- Bad, because client separation and cost tracking would be missing, and a later rewrite would be needed.

## Revisit triggers

- A decision to sell Athena outside the agency: write the productisation ADR.
- More than one agency or business unit wants to use it: revisit the single-organisation setup.
