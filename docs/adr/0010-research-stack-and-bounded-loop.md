---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0003, ADR-0005, ADR-0017, ADR-0020, ADR-0023, ADR-0024]
---

# ADR-0010: Research stack, bounded research loop and mandatory source attribution

> **Implementation:** ⛔ Blocked: research step before directions, with DataForSEO's search demand for the client's product, and Google Singapore's top organic results and each top phrase's past 12 months in Google Trends as citable sources when a DataForSEO login is set (metered at its stated cost); competitors' posts, websites and products (ADR-0061, ADR-0071), an Ad Library link per competitor, and an ad-library interface with the manual adapter (ads staff paste) and Meta's official adapter, which stays off without a token; ads feed the research and can be cited. Waits on the owner: a Meta Ad Library token and a decision on a third-party ad-intelligence provider after legal review (checked 2026-11-12; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0060](0060-competitor-material-may-be-reproduced.md) and extended by [ADR-0061](0061-competitor-social-content-analysis.md) (2026-11-08).** Competitor creatives may now be used as image references and reproduced; similarity is shown at the gates, not blocked. Research gains competitor social content analysis: posts and engagement, per-post analysis, reel breakdowns and a competitor landscape.

> **Amended 2026-11-07.** The "general web search provider" is the **Parallel Search API**, which also supplies page text through its Extract API. Prices checked on 2026-11-07: about US$1 per 1,000 searches in Fast mode, and $5 of free credit per account per month. Parallel's keyless MCP server is for personal use, so the app calls the API with `ATHENA_PARALLEL_API_KEY`. Results are untrusted input (ADR-0023), and any page we fetch ourselves goes through `athena.tools.fetch`. DataForSEO keeps the keyword, SERP, trends and Business Data roles above, which Parallel does not cover. Firecrawl still does the brand crawl (ADR-0052), because brand extraction needs screenshots and styles.

## Context and problem statement

Before planning, Athena produces a **ResearchBrief**: who the competitors are, what they say and show in ads, what the market is searching for, what is trending or newsworthy, ending in 8–12 candidate creative angles. The brief names DataForSEO (Labs, SERP, Trends), the Meta Ad Library API and web search. We need to fix the endpoints, how research is executed (fixed plan vs loop), and how every claim is sourced.

## Decision drivers

- **Every claim must be traceable** to a stored source (URL, retrieval time, snippet) — the brief is shown to clients and feeds ad claims.
- **Bounded cost and time** (target ≤ US$2.50 and ≤ 8 min per research run).
- **Local relevance**: Singapore location/language targeting first; any English-first market by config.
- **Data availability** for small competitors (low search volume, no ads, no news).
- **Terms of service and legal exposure** of ad-intelligence data.

## Considered options

Execution:
1. **Fixed collection plan (deterministic, parallel) → bounded LLM exploration loop (≤ 15 tool calls) → single synthesis call with citation validation.**
2. Fully agentic research (model plans and executes freely).
3. Fixed plan only, no loop.

Competitor ads:
- A. **Meta Ad Library via an ad-intelligence provider behind an `AdLibrary` interface** (official API where it returns data, third-party provider for commercial ads outside the EU/UK), plus Google Ads Transparency Center via the same pattern.
- B. Official Meta Ad Library API only.

## Decision outcome

**Chosen: execution option 1 + competitor-ads option A.**

### Stage 1 — fixed collection plan (`research.collect`, no LLM)

Run in parallel, all results stored as `Source` artifacts (raw response as blob, normalised summary in body):

| Source | Calls (initial plan) | Purpose |
|---|---|---|
| **DataForSEO Labs** | `competitors_domain` (client domain), `ranked_keywords` (client + top 5 competitors), `keyword_ideas` / `related_keywords` seeded from CompanyProfile products, `domain_intersection` (client vs top 3) | competitor discovery, keyword gaps, demand |
| **DataForSEO SERP** | Google organic + local pack for top 10 commercial keywords, location = target market (Singapore by default), language en | who actually shows up; SERP features; local competitors |
| **DataForSEO Trends** | trends explore for top 5 product/category terms, 12 months, target market | seasonality and rising terms |
| **DataForSEO Business Data** (if the client is a local business) | Google Business Profile listing + reviews for client and top 3 local competitors | voice-of-customer phrases, review themes |
| **Ad libraries** | Meta Ad Library search by competitor page/name (top 5 competitors), Google Ads Transparency by advertiser domain | creative formats, hooks, offers, longevity |
| **News / web search** | DataForSEO SERP news for brand + category (last 90 days); one general web search provider for category trends | timely hooks, events, cultural moments |

Responses are cached by `(endpoint, normalised params, market)` for 7 days (SERP/news) to 30 days (Labs/Business Data) to control cost across runs for the same tenant.

### Stage 2 — bounded exploration loop (`research.explore`, T3 tool turns + T2 reading)

- Input: a deterministic **coverage checklist** generated from Stage 1 gaps (e.g. "no ads found for competitor X", "trend spike on term Y unexplained", "competitor Z discovered in SERP but not in Labs").
- Tools (read-only, via MCP adapters, ADR-0017): `serp_search`, `news_search`, `web_search`, `fetch_page` (through the sandboxed crawler), `ad_library_search`, `keyword_overview`.
- **Hard bounds** (ADR-0003): ≤ 15 tool calls, ≤ US$1.50, ≤ 6 min. Bounds enforced by the loop runner; the model sees remaining budget each turn.
- Every tool result becomes a `Source` before the model sees it; the model sees source ids, not just text.
- Untrusted-content handling (ADR-0023): fetched pages are wrapped as quoted data; tools cannot write or spend generation credits.

### Stage 3 — synthesis (`research.synthesize`, T1, single call)

Produces the **ResearchBrief**: market snapshot, competitor table (positioning, offers, creative patterns), audience language, trends/timely hooks, risks (claims competitors make that we must not copy), and **8–12 creative angles** each with: insight, why-now, supporting `source_ids`, suggested formats/channels, and a risk note.

**Citation validation (deterministic, mandatory):**
- Every claim object has ≥ 1 `source_id` that exists in this run; quoted text must be a verbatim substring of the source's stored snippet.
- Numbers (search volumes, review counts, ad run durations) must match source values exactly.
- Claims failing validation are dropped and the call is repaired once; if > 20 % of claims fail, the step fails.
- `Source` records: `url`, `provider`, `endpoint`, `retrieved_at`, `snippet`, `content_hash`, `blob_ref`, `market`, `licence_note`.

### Competitor ads — important constraint

The official **Meta Ad Library API returns only ads about social issues, elections or politics outside the EU/UK**; commercial ads are searchable via the API only where they were delivered in the EU/UK (to be verified against Meta's current docs in the Phase 4 spike). For Singapore SME competitors, the official API will usually return **nothing**. Therefore:

- `AdLibrary` interface with adapters: `meta_official` (used where it returns data), `ad_intel_provider` (a third-party provider exposing public Ad Library / Ads Transparency listings; selection in Phase 4 spike, subject to legal review of terms), `manual` (user pastes competitor ad URLs or screenshots).
- Competitor creatives are used **only as analysed text** (hook, format, offer, visual pattern descriptions). They are **never** passed as image references into generators (ADR-0024).
- If no ad data is available, the ResearchBrief says so explicitly instead of inventing patterns.

### Consequences

- Good, because the deterministic stage guarantees baseline coverage and predictable cost; the loop only fills gaps.
- Good, because every statement in the brief is clickable back to evidence, which builds client trust and protects claims.
- Good, because caching makes repeat campaigns for the same client much cheaper.
- Bad, because the coverage checklist and plan need tuning per vertical (F&B vs B2B services vs e-commerce).
- Bad, because a third-party ad-intelligence provider adds cost, a ToS dependency and potential instability; the `manual` adapter is the guaranteed fallback.
- Neutral, small local competitors may have little SEO/ads data; the brief must be honest about thin evidence.

### Confirmation

- Validator unit tests for citation rules; golden-set metric "unsupported claim rate" must be 0 after validation, and "angles judged useful" ≥ target in human review (roadmap Phase 4).
- Loop telemetry: tool calls per run histogram; bound-hit rate.
- Cost per research run tracked by metering (ADR-0020).

## Pros and cons of the options

### Fixed plan → bounded loop → synthesis (chosen)

- Good, because predictable, auditable and still adaptive.
- Bad, because more moving parts than a single agent.

### Fully agentic

- Good, because adaptive to any vertical.
- Bad, because unbounded cost/time and uneven coverage; violates ADR-0003.

### Fixed plan only

- Good, because cheapest and simplest.
- Bad, because cannot follow leads (newly discovered competitors, unexplained trend spikes).

### Official Meta API only (B)

- Bad, because it largely returns nothing for commercial ads in our launch market.

## Challenges to the brief

The brief names "competitor creatives via the Meta Ad Library API". As far as we can verify, that API does not return commercial ads delivered only outside the EU/UK, so it cannot be the primary source for Singapore competitors. This ADR keeps the Meta Ad Library as the *data source* but adds an `AdLibrary` interface with a third-party provider and a manual fallback, and adds Google Ads Transparency Center as a second source. It also adds DataForSEO Business Data (Google Business Profile reviews), which the brief did not list, because review language is often the richest evidence available for small local businesses.

## Revisit triggers

- Meta expands API coverage of commercial ads outside the EU/UK (simplify to official adapter).
- Research cost p90 > US$4 or latency p90 > 12 min.
- Human reviewers rate angles from research no better than angles without research (roadmap Phase 4 exit criterion fails) — reconsider the stage's scope.

## More information

- DataForSEO API docs: <https://docs.dataforseo.com/v3/> · Meta Ad Library API: <https://www.facebook.com/ads/library/api/>
- Meta API scope fact checked 2026-11-05 via secondary sources (e.g. developer guides citing Graph API versions current at that date); verify against Meta's own documentation before building.
