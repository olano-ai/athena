---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: []
informed: [content planner]
supersedes: []
related: [ADR-0010, ADR-0020, ADR-0057, ADR-0059]
---

# ADR-0065: Web search keeps Parallel's free server first, and Settings can switch it off for the paid key only

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

ADR-0057 put Parallel's free server first, with the paid key as the fallback. It noted that Parallel describes the free server as being for personal use. The owner restated the scope: for now Athena is for the personal use of the two owners, the two founders, and the paid key is already the fallback. The free server stays first by default. The owner also asked for a control that switches the free server off and uses only the paid key.

## Decision drivers

- The owner's choice: free first by default, and the free server can be switched off.
- Web access should not fail silently.
- Paid calls are metered (ADR-0020).

## Considered options

1. **A third choice in Settings → Web search: "Paid key only". "Free server first" stays the default.**
2. Turn the ATHENA_PARALLEL_FREE_FIRST variable into a three-way variable only, with no console control.

## Decision outcome

**Chosen option 1.**

- Settings → Web search offers three choices:
  - "Free server first (default)";
  - "Paid key first", with the free server as the fallback;
  - "Paid key only", which never uses the free server.
- The choice is stored as `web_search.order` in `app_setting` and audited. A boolean saved before this change still reads as the first or second choice.
- With "Paid key only", `ParallelClient` calls the API with the key and nothing else. A failure is reported, not retried on the free server. Without a key, the error says to add one under Settings, Providers, or to pick another choice. The radio is disabled while no key is set. A call made explicitly for the free server alone (`key=None`) is unaffected.
- ADR-0057's concern about Parallel's personal-use wording is settled by the owner: Athena is for the owners' personal use for now. If that changes (more users, or clients signing in), revisit this.

### Consequences

- Good, because the owners keep the free route by default and can turn it off in one click.
- Bad, because with "Paid key only" a key problem leaves the assistant without the web until it is fixed. That is the point of the choice, and the error says so.

### Confirmation

- Tests:
  - "Paid key only" sends search and page reading to the API only, never the free server, and does not fall back on a 401;
  - with no key it names the fix;
  - an explicit free-only call still works;
  - a boolean saved before this change still reads.
- E2E: Settings saves "Paid key first", then "Paid key only", then goes back to the default.

## Pros and cons of the options

### Option 2: a variable only

- Bad, because switching would need a deploy, and the owner asked for a control in Settings.

## Revisit triggers

- Athena gains users beyond the two owners, or clients sign in (ADR-0045's named accounts). Reconsider the free server's terms then.
- Parallel changes the free server's terms or limits.

## More information

- Amends [ADR-0057](0057-parallel-free-server-first.md). [ADR-0059](0059-free-tiers-first-and-provider-training-allowed.md) makes free tiers first the rule for every provider; this ADR keeps that default for web search and adds the way to switch it off.
