---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: []
informed: [content planner]
supersedes: []
related: [ADR-0009, ADR-0010, ADR-0020, ADR-0023, ADR-0057, ADR-0061, ADR-0068]
---

# ADR-0071: Competitor research beyond social posts: their websites and products, suggested competitors, and their ads

> **Implementation:** ✅ Completed: competitor websites with products and a typed reading, suggestions from web search, Ad Library links (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

Competitor analysis (ADR-0061) read only competitors' Instagram posts, and those reads failed: Firecrawl refuses social networks, and ADR-0068 moves them to Meta's API. The agency wants deep competitor analysis: what competitors sell and at what price, how they position themselves, which offers and campaigns they run, and what their ads say. It also wants to find the competitors in the first place. Staff typed every handle by hand. Which sources do we use, and how?

## Decision drivers

- Real material: products, prices, offers and campaigns, not guesses.
- Within each platform's rules: no logging in, no working around bot checks (ADR-0068).
- Every claim traceable to a page or a search result (ADR-0023: web content is untrusted).
- Metered and cheap (ADR-0020); free search first (ADR-0057).

## Considered options

1. **Websites through Firecrawl, suggestions through web search, ads through Meta's Ad Library website** (link out), with Instagram through Meta's API (ADR-0068).
2. Option 1, plus Meta's Ad Library API.
3. A third-party competitive-intelligence or social-scraping service.

## Decision outcome

**Chosen option 1.**

- **Websites and products** (`competitor.sites`, after `social.collect` in the competitors run). Each competitor in the `CompetitorSet` may have a `website`. Firecrawl reads up to six pages: home, about, products or collections, and the shallowest others. It doesn't request branding, which rivals don't need.
  - **Products by code:** taken from structured product data and JSON-LD, with name, price, image and link, at most 30.
  - **One typed reading:** a `competitor.site` call, tier T2, writes `CompetitorSiteDraft`: positioning, audience, price position, offers, campaigns, tone, proof points, strengths, gaps the client could own, and quotes.
  - **Quotes are kept only when they appear word for word** in the pages.
  - **Storage:** results are a `CompetitorSites` artifact per client, reused until staff read again.
- **Suggested competitors** (`POST /competitors/suggest`).
  - Up to five web searches, built from the client's name and its offerings, run on Parallel (free server first).
  - One typed `competitor.suggest` call proposes competitors with a website and Instagram handle where a result shows them.
  - A suggestion that cites no search result, or is already listed (or is the client), is dropped and counted.
  - Staff choose which to add: nothing is added on its own.
- **Ads.** Each competitor links to Meta's Ad Library website for Singapore. Meta's Ad Library API returns ordinary commercial ads only when they were shown in the EU (or the UK), plus political and issue ads anywhere (checked 2026-11-08, `ads_archive` reference). So for Singapore campaigns the API returns nothing useful, and the website is the legitimate source. Staff can paste what they find as competitor notes.
- **Instagram** comes from ADR-0068, including the agency's research account, so no client has to connect for its competitors to be read.

### Consequences

- Good, because the landscape can rest on what competitors sell, charge and promote, not only on what they post.
- Good, because finding competitors takes one click, with sources.
- Good, because every quote is verifiable and every product comes from structured data.
- Bad, because each website read costs about seven Firecrawl credits plus one mid-tier call. Ten competitors cost roughly US$0.40–0.60.
- Bad, because sites that hide prices or render with heavy scripts give thin results; the note says how many pages and products were read.
- Bad, because ads stay a manual step for Singapore-only advertisers.

### Confirmation

- `tests/test_competitor_sites.py` checks that:
  - each website is read once;
  - invented quotes are dropped;
  - products and prices come from structured data;
  - page text reaches the model as quoted data;
  - suggestions that cite nothing, or name the client, are dropped.
- Playwright: suggest, add, save with the website, see the websites section and the Ad Library link, at desktop and iPhone widths with axe.

## Pros and cons of the options

### Websites, web search and the Ad Library website

- Good, because every source is public and used within its rules.
- Bad, because ads need a person to look.

### Adding Meta's Ad Library API

- Good, because it covers multinational competitors' EU ads automatically.
- Bad, because it returns nothing for Singapore-only commercial ads, and needs identity confirmation and an app. It is worth building when a client's competitors advertise in the EU.

### A third-party service

- Good, because it covers more platforms and ads.
- Bad, because it is a paid subprocessor whose collection methods we cannot vouch for, and it needs legal review and its own ADR.

## Revisit triggers

- A client's competitors advertise in the EU: add the Ad Library API for them.
- Staff paste many ads by hand: consider a supported ads source under a new ADR.
- Website reads come back thin for most competitors: add the `basic` crawler as a fallback, as the brand library has.
