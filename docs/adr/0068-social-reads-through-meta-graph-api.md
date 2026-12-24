---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: []
informed: [content planner]
supersedes: []
related: [ADR-0009, ADR-0020, ADR-0023, ADR-0028, ADR-0030, ADR-0043, ADR-0061, ADR-0069]
---

# ADR-0068: Social profiles and competitors are read through Meta's Graph API, not from logged-out pages (amends 0061)

> **Implementation:** ✅ Completed: client profiles and competitors through the client's Meta connection or the agency's research account (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

The brand library reads the client's Instagram and Facebook profiles, and ADR-0061 reads competitors' Instagram posts. Both fetch the public page through Firecrawl. Firecrawl refuses Instagram, Facebook and other social networks by policy: it answers 403 "this website is no longer supported" (`UNSUPPORTED_SITE` in its API errors reference, checked 2026-11-08). So every profile came back unread, and the competitor read found nothing. ADR-0061 planned a logged-out browser (`playwright_public`) as the first route. Instagram and Facebook show login walls to cloud servers, and Meta's terms forbid automated collection. Each client can already connect its Facebook Page and Instagram professional account for publishing (ADR-0043). How do we read social profiles and competitors reliably and within the platforms' rules?

## Decision drivers

- The brand library and the competitor landscape need real follower counts, captions, photos and engagement, not empty cards.
- Stay within Meta's rules: no logging in as someone, no CAPTCHA solving, no working around bot checks.
- Reuse the connection clients already make for publishing (ADR-0043); its token stays sealed and out of every model's context (ADR-0028).
- Free or cheap: most Graph API reads cost nothing.

## Considered options

1. **Meta's Graph API through the client's connection**: the client's own Instagram and Facebook, and Business Discovery for competitors.
2. **A logged-out browser** (ADR-0061's `playwright_public`).
3. **A third-party social-data API** (a scraping service for Instagram and Facebook).
4. **Manual entry only.**

## Decision outcome

**Chosen option 1**, because it is the only route that is reliable, allowed and free, and it reuses the connection clients already make.

- **The client's own profiles.** When the client has a Meta connection (ADR-0043), `social.analyse` reads through it instead of Firecrawl:
  - **Instagram professional account:** username, name, biography, followers, following, post count, and the most recent posts with caption, full-size `media_url`, `permalink`, time, `like_count` and `comments_count`.
  - **Facebook Page:** name, about and followers, plus the Page's uploaded photos with caption, the largest image, link, time, and reaction and comment totals.
  - A handle that is not the connected account is read as a competitor would be (Business Discovery for Instagram).
- **The agency's Instagram research account.** One token for the agency's own Instagram professional account: provider `meta_research`, set in Settings or as `ATHENA_META_RESEARCH_TOKEN`. Athena finds the account id from the token. Through Business Discovery it reads any business or creator account, both the client's own Instagram when the client hasn't connected and competitors, so nobody has to connect a client first. Sources are tried in order: the client's connection, then the agency account, then Firecrawl. Reads through the agency account are metered to the agency.
- **Competitors** (`social.collect`, ADR-0061 step 1) use Instagram **Business Discovery** through the client's connected Instagram professional account, or else the agency's research account. It gives followers and recent posts with likes and comments, for business and creator accounts only. A personal, private or age-gated account, or a Facebook competitor Page (reading other Pages needs Meta's Page Public Content Access review), is recorded as unreadable with the reason, and staff can add it by hand (ADR-0061's `manual` adapter).
- **Firecrawl stays the route for platforms it reads.** When it refuses a site, the note says so; it is never reported as a key problem.
- **The logged-out browser route is dropped.** This amends ADR-0061 §1: its `meta_business_discovery` adapter becomes the default now, through the client's connection, and `playwright_public` is not built.
- **Configuration.** The fields, the post limit and the API version live in `config/publishers/meta_graph.yaml` with the date they were checked (CLAUDE.md rule 10).
- **Permissions on the client's token:** `instagram_basic`, `pages_read_engagement` and `pages_show_list` for the client's own accounts; Business Discovery also needs `instagram_manage_insights`. When Meta refuses for a missing permission, the note names it.
- **Metering.** Each Graph call is recorded as a usage event with zero cost (ADR-0020).
- **Untrusted input.** Captions and biographies are untrusted (ADR-0023).

### Consequences

- Good, because profiles, photos and engagement come back reliably, with counts from Meta itself (source `graph_api`, ADR-0061).
- Good, because nothing scrapes or works around a platform's checks.
- Good, because the reads are free, and the same reader feeds photo import (ADR-0069).
- Bad, because a client without a connected Page and linked Instagram account gets no automatic social read; the card says to connect it.
- Bad, because competitors that are personal accounts, private accounts or Facebook Pages are not read automatically.
- Bad, because Business Discovery needs `instagram_manage_insights` on the client's token, which an older token may lack.
- Neutral, the agency's research account must be an Instagram professional account linked to a Facebook Page, with the permissions above.

### Confirmation

- Tests with recorded Graph responses cover the client's Instagram and Facebook reads and Business Discovery, including a refused permission and a personal account.
- A test checks that a client with a connection makes no Firecrawl call for Instagram or Facebook.
- Each profile's note says how it was read: "through the connected account", "through Business Discovery", or why it was not.

## Pros and cons of the options

### Meta's Graph API

- Good, because it is supported, documented and free, and the counts are Meta's own.
- Bad, because it needs a connected Page with Instagram linked, and Business Discovery covers business and creator accounts only.

### A logged-out browser

- Good, because it needs no connection.
- Bad, because Instagram and Facebook show login walls to cloud servers, so it mostly fails, and Meta's terms forbid automated collection.

### A third-party social-data API

- Good, because it covers personal accounts and Facebook Pages.
- Bad, because it is a new paid subprocessor whose collection methods we cannot vouch for; it would need its own ADR and legal review.

### Manual entry only

- Good, because it always works.
- Bad, because staff re-type what Meta already provides.

## Challenges to the brief

ADR-0061 put the logged-out browser first and the Graph API "next". This ADR reverses that order, because the browser route does not work from a server and the client connection already exists.

## Revisit triggers

- Meta changes or removes Business Discovery fields, or the permissions it needs.
- Competitors the agency needs are mostly personal accounts or Facebook Pages: consider Page Public Content Access review, or a third-party source under a new ADR.
