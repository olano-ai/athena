---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
related: [ADR-0002, ADR-0009, ADR-0013, ADR-0020, ADR-0023, ADR-0045, ADR-0047, ADR-0049, ADR-0051]
---

# ADR-0052: Lean development topology on App Platform — one backend container, a static web app and a dev database, about $25 a month

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0080](0080-named-accounts-and-first-run-setup.md) (2026-12-24).** Google sign-in no longer uses an allow-list variable: it admits only active people already on the team, and email-and-password sign-in sits beside it.

> **Owner's decision (2026-11-08).** Athena stays on `athena-dev` only: the build is finished and the brand evals run there. `athena-prod` is created only once the agency has paying clients on Athena and can afford it, not when pilots start. Its size is decided then; a lean layout like ADR-0052's is the first option to consider before this ADR's split layout.

## Context and problem statement

ADR-0051 laid out Athena on App Platform with one container per part: web, API, three workers, an egress proxy and Managed PostgreSQL. At the account's prices, checked through the API on 2026-11-07, that is about $111 a month before any AI provider spend. During the development stage only two people use Athena. The product owner judged $111 too expensive and chose a leaner setup at about $25 a month. What is the smallest layout that still runs the same code and keeps the path to ADR-0051's production layout open?

## Decision drivers

- About $25 a month while only the two owners use Athena.
- Same code and images in development and production; only the layout differs.
- Keep the shared login, budgets, metering and untrusted-input rules unchanged.
- Defer heavy components until a phase actually needs them.

## Considered options

1. **Lean, about $24 a month.** A static web app, one 1 GiB `backend` container for the API and all background work, Firecrawl for crawling, heavy media tools deferred, and an App Platform dev database.
2. **Lean with our own Chrome, about $37 a month.** As option 1, but `backend` is 2 GiB and crawling uses Crawl4AI in-house.
3. **ADR-0051's split layout, about $111 a month.**

## Decision outcome

**Chosen option 1**, the owner's choice, because it is the cheapest layout that runs the real code, and each deferred part can be added by a spec change when its phase arrives.

### Development layout (`athena-dev`)

| Component | Type and size | Per month |
|---|---|---|
| `web` | static site: Next.js static export at `/`, free tier | $0 |
| `backend` | service, 1 vCPU, 1 GiB, at `/api`. One image runs FastAPI, one Procrastinate worker process for all queues at low concurrency, and the egress proxy as a local process, under a small process supervisor | $12 |
| `migrate` | pre-deploy job | about $0 |
| Database | App Platform dev database for PostgreSQL. If it is no longer offered, the smallest Managed PostgreSQL | about $7, or about $15 |
| Spaces | one private bucket | about $5 |
| **Total** | | **about $24, plus Firecrawl usage** |

### Rules

- **Same origin.** The static web app and the API share the app's domain at `/` and `/api`, so session cookies work without CORS.
- **The web app is a static export (amends ADR-0049).** It has no Next.js server: no server components, no route handlers, no server-side rendering. Every screen, including the client review link, renders in the browser through `packages/api-client`.
- **Sign-in moves entirely into the API (amends ADR-0045).** The shared `odysseus` login is unchanged. Named accounts use Google sign-in handled by the API, with the same allow-list (`ATHENA_STAFF_GOOGLE_ACCOUNTS`) and the same session table. Auth.js is not used, because a static site cannot run it. The native app path in ADR-0050 already assumed API-issued sessions.
- **Crawling in development uses Firecrawl (amends ADR-0009).** Firecrawl fetches pages, Markdown and screenshots, metered like any provider (ADR-0020). Crawl4AI becomes the fallback. The Phase 1 spike checks whether Firecrawl can return the computed styles ADR-0009 needs to measure colours and fonts. If it cannot, Crawl4AI runs on demand inside `backend`, one page at a time. Crawled content stays untrusted input (ADR-0023).
- **Layout rendering.** The compositor starts headless Chromium on demand inside `backend`, one render at a time (ADR-0013). Memory use is watched in App Platform's metrics.
- **Deferred until needed (amends ADR-0047).** The cut-out and upscaling models, OCR, and ffmpeg are not deployed in development until Phase 2 or Phase 5 needs them. Then a media worker or a larger `backend` is added by a spec change, sized with the eval data.
- **Production keeps ADR-0051's split layout** and Managed PostgreSQL with backups. The exact sizes are decided when `athena-prod` is created for pilot clients.

### Consequences

- Good, because development hosting costs about a fifth of the split layout.
- Good, because the code is the same; going to production is a spec change, not a rewrite.
- Good, because sign-in in the API serves the web app and a future iPhone app the same way.
- Bad, because the API and the background work share 1 GiB, so a heavy crawl or render can slow the API, and an out-of-memory restart interrupts both. Procrastinate's retries and the reaper (ADR-0002) recover the jobs.
- Bad, because Firecrawl costs per page and is another processor of crawled public pages; Phase 1 may still need Crawl4AI for computed styles.
- Bad, because a dev database may have no backups. Development data must be rebuildable from the golden set and fixtures.
- Neutral, a static web app is simpler to host and cache, and costs nothing.

### Confirmation

- `infra/do/app.dev.yaml` matches this layout; any component beyond it needs a spec change in a pull request.
- The development app's monthly bill, read from DigitalOcean, stays near $25 plus Firecrawl usage, and is shown in the operations console.
- Phase 0 chaos test: a fixture run survives a redeploy of `backend` with no duplicate metered calls.

## Pros and cons of the options

### Lean, about $24 (chosen)

- Good, because cheapest, with the same code as production.
- Bad, because shared memory and a paid crawler.

### Lean with our own Chrome, about $37

- Good, because no per-page crawl cost and computed styles are guaranteed.
- Bad, because about 50 % more per month for two users.

### Split layout, about $111

- Good, because closest to production.
- Bad, because the cost is not justified for two users.

## Challenges to the brief

None. ADR-0051 stays the production design; this ADR sets the development layout only.

## Revisit triggers

- `backend` restarts for lack of memory, or the API slows during crawls or renders: move to 2 GiB or split out a worker.
- Firecrawl costs more than about $10 a month, or cannot provide computed styles: run Crawl4AI in-house.
- Pilot clients start: create `athena-prod` with ADR-0051's layout.

## More information

- App Platform instance prices were read from the account's API on 2026-11-07: 1 GiB shared at $12, 2 GiB at $25.
- Not checked on that date: the dev database offer and price, the Managed PostgreSQL and Spaces prices, Firecrawl's pricing, and whether Firecrawl can return computed styles. Verify all of these before building.
- **Checked 2026-11-07 (Phase 1 spike).** Firecrawl's `branding` scrape format returns the measured colours (primary, secondary, accent, background, text), font families and roles, button styles and the logo, which is what `brand.measure` needs, so Crawl4AI is not deployed. Without a Firecrawl key, or if Firecrawl fails, a basic crawler fetches up to 8 pages through the SSRF-safe fetcher and reads colours and fonts from the CSS. Firecrawl costs 1 credit per page or map call; on the Hobby plan, extra credits are 1,000 per $5, which is the price `config/providers.yaml` meters.
