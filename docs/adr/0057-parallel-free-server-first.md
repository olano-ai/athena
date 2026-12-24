---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: []
informed: [content planner]
supersedes: []
related: [ADR-0010, ADR-0020, ADR-0023, ADR-0053, ADR-0056]
---

# ADR-0057: Web search and page reading use Parallel's free server first, with the paid key as the fallback

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0065](0065-web-search-paid-key-only-option.md) (2026-11-08).** Settings → Web search gains a third choice, "Paid key only", which never uses the free server; "Free server first" stays the default. The owner settled the personal-use concern below: for now Athena is for the personal use of its two owners.

## Context and problem statement

ADR-0010 (as amended) called the Parallel API with a key, and ADR-0053 used Parallel's keyless server only when no key was set. In use, the assistant reported "the web search tool returned an error": a keyed call failed and nothing fell back. The keyless reply parser also failed on long replies. The owner asked for the free server by default and the paid key as the fallback. Which order do we use, and what does it cost?

## Decision drivers

- The owner's choice: free first.
- Web access should not fail because one route fails.
- Every paid call is metered (ADR-0020); web content stays untrusted (ADR-0023).

## Considered options

1. **Free server first (`web_search`, `web_fetch`), paid API (`/v1/search`, `/v1/extract`) only when the free one fails; admins can flip the order in Settings.**
2. Paid first, free as the fallback.
3. Free only.

## Decision outcome

**Chosen option 1.**

- `ParallelClient.search` and `ParallelClient.extract` try `https://mcp.parallel.ai/mcp` first, then the API with the key. An error names the reason for each route. `ParallelClient.paid` records which calls used the key, and research meters only those (US$0.001 a search, checked 2026-11-08).
- **Settings → Web search** (admins) chooses "Free server first" or "Paid key first". The choice is stored in `app_setting`, audited, and can go back to the default, which is `ATHENA_PARALLEL_FREE_FIRST` (true unless App Platform sets it). With "Paid key first", the paid API goes first and the free server is its fallback.
- The assistant's `read_page` uses Parallel's page reading first (it renders JavaScript pages and social profiles, and the request leaves from Parallel), then our own `athena.tools.fetch`, then Firecrawl for thin pages.
- The free server's streamed replies are parsed per the SSE format: data lines joined, split on real newlines only. The old parser broke on long replies, and on U+2028 inside page text.

### Consequences

- Good, because a bad, revoked or empty key no longer leaves the assistant without the web, and most calls cost nothing.
- Bad, and to note: **Parallel describes the free server as "for personal agents, hobby projects, and exploration" and points "production use cases" to an API key** (Parallel docs and pricing page, checked 2026-11-08). Athena is an internal tool used for client work. The paid Developer plan includes $5 a month of free usage ("up to 5,000 free requests per month"), which likely covers this volume at no cost. If Parallel objects, or the free tier's limits bite (HTTP 429), choose "Paid key first" in Settings.
- Bad, because free calls are rate-limited and slower at times.

### Confirmation

- Tests: the free server serves first even with a key; the key is the fallback and is recorded for metering; both failing names both reasons; the order follows the Settings choice over the default, and resets; replies split over lines and containing U+2028 parse.
- E2E: Settings shows the default, saves "Paid key first" and goes back to the default.

## Pros and cons of the options

### Option 2: paid first

- Good, because it matches Parallel's stated intended use.
- Bad, because it is not what the owner asked for.

### Option 3: free only

- Bad, because one rate limit or outage leaves the assistant without the web.

## Revisit triggers

- Parallel changes the free server's terms or limits, or asks us to move to a key.
- 429s from the free server appear in more than occasional turns.

## More information

- Parallel docs (MCP quickstart, Search MCP, pricing), checked 2026-11-08: `web_search`, `web_fetch` and `web_decisions` are free without a key at lower rate limits; the API is US$1 per 1,000 searches and US$1 per 1,000 extracted pages, with $5 of free usage a month.
