---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
consulted: [content planner]
related: [ADR-0005, ADR-0016, ADR-0018, ADR-0020, ADR-0028, ADR-0029, ADR-0032, ADR-0033, ADR-0034, ADR-0043, ADR-0045]
---

# ADR-0044: Multi-client operations console, USD budgets and internal cost tracking (no credits)

> **Implementation:** ✅ Completed: clients overview with campaigns waiting at a gate, spend with estimate against actual and revision rounds, budgets with the 80 % alert emailed once, CSV report, and a queue view of who is waiting, what is running and what stopped, with try again, cancel and "attention handled", and AI providers whose circuit breaker is open (ADR-0006) (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

ADR-0032 made Athena an internal tool and said budgets in USD replace credit reservations and that a monthly cost-per-client report exists, but left the model and the screens undefined, and later ADRs still speak of credits. The product owner's requirement is operational: the team must run campaigns and monthly content for **many clients at once** and see, in one place, what is scheduled, what is waiting, and what each client and campaign costs against its budget. Pricing and charging are out of scope. What does the console show, and how are budgets and spend modelled?

## Decision drivers

- Two to three people run every client; they need a single cross-client view, not one board per client.
- Spend must be known per client, per campaign and per month, in money, without a billing system.
- Budgets must stop runaway spend before a person notices (ADR-0020's hard caps stay).
- Keep metering (ADR-0020) and funding sources (ADR-0028) as they are; retire the credit vocabulary.
- Everything the console does must go through the internal API (ADR-0018) so the assistant (ADR-0035) can use it too.

## Considered options

1. **An operations console in the web app plus a USD budget model**: `Budget` per client-month and per campaign, checks replacing reservations, alerts, cost reports from `usage_event`; a cross-client dashboard and schedule.
2. **Keep the credit ledger** with an internal shim (1 credit = US$0.01) and build no console; use SQL and spreadsheets.
3. **Per-client boards only**, with costs in a monthly exported spreadsheet.

## Decision outcome

**Chosen option 1**, because the team's work is cross-client by nature and money is the unit they reason in.

### Cost tracking (amends ADR-0020)

- `usage_event` stays the source of truth: every provider call, with `tenant_id`, `workspace_id`, `campaign_id`, `run_id`, `step_run_id`, `provider`, `units`, `unit_type`, `cost_usd_micros` from the effective-dated price table, `funding_source` (ADR-0028) and, for connected accounts, the provider-native units (for example Higgsfield credits) alongside the USD estimate.
- Roll-ups are SQL views: cost per run, per campaign, per client per month, per step kind, per provider, with estimate vs actual (ADR-0016's Quote, ADR-0036). A monthly **cost per client report** (CSV and in-app) supports the agency's own invoicing; it includes staff-visible fields only (ADR-0033).
- The word **credits** is retired for Athena's own accounting. "Spend" (USD) and "budget" (USD) are the terms in the UI, API and docs. Provider-native credits appear only where a connected account is billed in them. Earlier ADRs that say "credit reservation" are read as "budget check" under this ADR.

### Budget model

- `Budget { scope: workspace_month | campaign, workspace_id, campaign_id?, period, amount_usd, soft_alert_pct = 80, hard_stop = true }`. A campaign budget defaults to its Gate 1 estimate plus 20 % (ADR-0020's rule, in USD). A client-month budget is set by an admin; always-on campaigns draw on it.
- **Budget check** before any spend-heavy step (replaces reservations): the orchestrator sums committed spend (actual plus the estimates of in-flight work) and refuses to enqueue work that would exceed the campaign or the client-month budget; the run waits at its current gate with "over budget" shown, exactly as "top up to continue" did. Admins raise the budget or trim the work.
- Soft alert at 80 % to the workspace's assignees and the daily digest (ADR-0034). ADR-0020's platform hard caps per run, per client per day and per provider per hour remain as a safety net independent of budgets.

### Operations console (staff only)

| Area | Shows | Acts |
|---|---|---|
| **Clients** | every workspace: mode, active campaigns, next scheduled run, open gates and stages (ADR-0042), posts due this week, month-to-date spend vs budget, token and connection health | open client, pause always-on, set budget |
| **Schedule** | cross-client calendar: run starts, gate reminders due, ScheduledPosts by state (ADR-0043), "publishing today" | reschedule, bulk schedule with one confirmation |
| **Spend** | per client and per campaign, by step kind and provider, estimate vs actual, funding source split; monthly report export | set and edit budgets |
| **Queue and health** | runs by state, items in `needs_attention`, stuck steps, provider circuit breakers (ADR-0021 signals surfaced) | retry, cancel, mark attention handled |
| **Settings** | per workspace: auto mode (ADR-0034), client review stages (ADR-0042), cadence and locales (ADR-0029, ADR-0041), layout kit (ADR-0040), connections (ADR-0028, ADR-0043) | edit |
| **Users** | staff accounts and roles once named accounts exist (ADR-0045) | invite, assign clients |

- Every view is an internal API endpoint with role views (ADR-0033); the assistant (ADR-0035) answers "what is due this week for Client X" from the same endpoints.

### Consequences

- Good, because the team sees all clients, dates and money in one place, and budgets stop overspend without a ledger.
- Good, because retiring credits removes a whole subsystem (packs, grants, expiry, double entry) from the critical path.
- Bad, because committed-spend estimates for in-flight work must be good enough to avoid both false stops and overshoot; estimate calibration (ADR-0020) stays a monthly task.
- Bad, because the console is a sizeable UI; the first version is tables with filters, not dashboards.
- Neutral, productisation later (ADR-0032) can add a customer-facing price layer on top of the same `usage_event` and `Budget` tables.

### Confirmation

- Tests: no spend-heavy step enqueued when committed spend would exceed a budget; soft alert fired once per threshold crossing; hard caps still apply when no budget is set.
- Monthly reconciliation (ADR-0020): `usage_event` totals vs provider invoices within 3 %.
- Roadmap Phase 3 exit: one client's month planned, approved, costed and scheduled end to end from the console; cost per client report matches the ledger.

## Pros and cons of the options

### Console plus USD budgets (chosen)

- Good, because it matches how the agency works and what it needs to know.
- Bad, because UI effort before any client-facing feature.

### Credit ledger with a shim

- Good, because reuses the designed ledger.
- Bad, because keeps the complexity of a billing system nobody bills with, and spreadsheets outside Athena drift.

### Per-client boards and exported spreadsheets

- Good, because minimal.
- Bad, because the cross-client picture, the one the team needs daily, lives outside the tool.

## Challenges to the brief

The brief and ADR-0020 assumed credits sold to customers. For the internal stage this ADR replaces them with USD budgets and spend, as ADR-0032 announced, and defines the console the team manages clients from.

## Revisit triggers

- Productisation (ADR-0032): add a price layer and customer-visible budgets.
- Budget false stops on more than 10 % of runs: improve in-flight estimates or make campaign budgets soft by default.
