---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0003, ADR-0005, ADR-0006, ADR-0013, ADR-0016, ADR-0017, ADR-0023, ADR-0030]
---

# ADR-0009: Website ingestion and BrandKit extraction — deterministic-first, LLM for judgement, verified quotes

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0052](0052-lean-development-topology.md) (2026-11-07).** In development, Firecrawl is the primary crawler and Crawl4AI the fallback. The Phase 1 spike checks that Firecrawl can return the computed styles needed to measure colours and fonts; if not, Crawl4AI runs on demand.

> **Amended by [ADR-0048](0048-higgsfield-studio-presets-and-batches.md) (2026-11-07).** Higgsfield's brand kit fetch is an eval benchmark only, like Firecrawl. It is never a source of truth for the BrandKit.

> **Amended by [ADR-0047](0047-generation-providers-revised.md) (2026-11-07).** Background removal and upscaling for logos and products run in `worker-media` with open-source models. They are not Higgsfield REST endpoints.

> **Amended by [ADR-0030](0030-brand-library-and-offering-kits.md) (2026-11-07).** Extraction feeds a workspace-level brand library and also builds OfferingKits (products and services) from product pages and store feeds. The BrandKit check becomes a brand library check.

## Context and problem statement

The website URL is Athena's only required input about the company. From it (plus optional uploaded assets, free text and social handles) we must build a **CompanyProfile** (what they sell, to whom, USPs, facts usable in claims, contact/location) and a **BrandKit** (colours, typography, logo variants, tone of voice with quoted examples, visual-DNA description, do/don't rules). Many SG SMEs run Wix, Shopify, WordPress or Squarespace sites; some are thin, some are JS-heavy, some block bots; many have no social presence. This is the first build phase (roadmap Phase 1) and everything downstream inherits its errors.

## Decision drivers

- **Accuracy over richness**: a wrong brand colour or an invented quote poisons every asset.
- **Access to computed styles**: real brand colours and fonts are in rendered CSS, not in page text.
- **Cost and latency**: target ≤ US$0.50 and ≤ 3 min p95 per brand.
- **Robustness** to JS rendering, cookie walls and bot protection.
- **Data control**: crawled content is tenant data we store (ADR-0005) and untrusted input (ADR-0023).

## Considered options

Crawler:
1. **Self-hosted Playwright-based crawler (Crawl4AI) as primary, Firecrawl as fallback.**
2. Firecrawl only (hosted).
3. Hand-rolled Playwright only.

Extraction split:
- A. **Deterministic extraction for everything measurable; LLM only for judgement fields; verify LLM output against evidence.**
- B. LLM extracts everything from page text + screenshots.

## Decision outcome

**Chosen: crawler option 1 + extraction split A.**

### Ingestion (`ingest.crawl` → `CrawlSnapshot`)

- Fetch `robots.txt` and sitemap; select **≤ 12 pages**: home, about, products/services (top 5 by nav prominence), contact, one blog/news page, pricing if present. Selection is deterministic (URL and nav heuristics), with a T3 LLM tie-break only when the nav is ambiguous.
- For each page store: final HTML, cleaned Markdown, **full-page and above-the-fold screenshots at 1440 px desktop and 390 px mobile**, computed-style samples (see below), JSON-LD, meta/OG tags, link graph. All as blobs referenced by one `CrawlSnapshot` artifact.
- Crawl4AI (Python, Playwright, open source) runs in our workers so we can execute our own JS hooks for computed styles. **Firecrawl** is used automatically when the primary crawl is blocked (bot wall, 403/429, empty render) or times out.
- Both sit behind a `Crawler` interface (ADR-0017). The crawler runs in an egress-restricted sandbox with SSRF protection (ADR-0023).

### Deterministic extraction (`brand.measure`, no LLM)

| Field | Method |
|---|---|
| **Colour candidates** | (a) computed `color`, `background-color`, `border-color`, button/link/CTA styles weighted by rendered area and prominence; (b) k-means in CIELAB on above-the-fold screenshots; (c) logo SVG fills/raster palette. Merge with CIEDE2000 ΔE < 5 clustering; rank into `primary / secondary / accent / neutral` by area + CTA usage. |
| **Typography** | computed `font-family` for h1–h3, body, buttons; `@font-face` sources; Google Fonts / Adobe Fonts links; weights and sizes in use. |
| **Logo candidates** | header `<img>`/`<svg>` linked to `/`, JSON-LD `Organization.logo`, `apple-touch-icon`, favicon, OG image; scored by position, size, alt text and filename. SVG preferred; raster checked for resolution and transparency. |
| **Facts** | JSON-LD (Organization, LocalBusiness, Product, Offer), address, phone, opening hours, social links, UEN if shown. |
| **Copy corpus** | headings, hero copy, CTAs, product descriptions — deduplicated, with page URL and DOM path for each snippet. |

### LLM judgement (`brand.interpret`, T2; screenshots via vision)

- Produces: products/services and audience (CompanyProfile), USPs, **tone of voice** (descriptors + **quoted examples**), **visual DNA** (photography vs illustration, lighting, composition, density, mood, recurring motifs — from screenshots), **do/don't rules**, and the final role assignment of colours and fonts from the measured candidates.
- **Grounding rules enforced by validators:**
  - Every tone-of-voice example must be a **verbatim substring** of the copy corpus (normalised whitespace/quotes) and carries its source URL. Non-matching quotes are dropped and the call is repaired once.
  - Colours and fonts may only be *selected* from measured candidates (by id), never invented.
  - Every CompanyProfile fact usable in ad claims carries an evidence pointer (page URL + snippet id). Facts without evidence are stored as `unverified` and are excluded from the claims whitelist (ADR-0024).
- Uploaded brand assets (logo files, brand guidelines PDF, fonts, colour codes) **override** extracted values field by field; the BrandKit records which fields came from `uploaded`, `measured`, `inferred` or `user_edited`.

### Missing assets

| Missing | Behaviour |
|---|---|
| **Logo** (none found, or only a low-res raster) | Never generate or redraw a logo. Use the best raster if ≥ 256 px on its short side, with background removal if needed; otherwise BrandKit is flagged `logo_missing` and the user is asked to upload one at BrandKit review. Until then assets are produced without a logo layer. |
| **Fonts** (proprietary/unavailable for compositing) | Map to the closest open-licence font (Google Fonts) by classification (serif/sans/slab/script, x-height, width, weight range) and record `substitute_for`; user can upload licensed font files. |
| **Colours** (monochrome or template-default site) | Detect template defaults (known Wix/Shopify/WordPress theme palettes) and down-weight them; if confidence is low, flag and propose a palette derived from the logo. |
| **Social handles** | Optional enrichment. If provided, collect public profile metadata and recent post imagery through a provider adapter (ADR-0017) respecting platform terms; never required. |
| **Thin website** (< 300 words of copy) | Rely more on the `Brief` free text and uploads; mark tone of voice `low_confidence`; ask 3–5 targeted questions at BrandKit review. |

### BrandKit review

The BrandKit and CompanyProfile are shown to the user for a **quick, skippable confirmation** before planning (ADR-0016 "BrandKit check"). Edits create new versions with `producer = human`.

### Consequences

- Good, because the most error-prone fields (colours, fonts, logos, quotes) are measured or verified, not guessed.
- Good, because extraction is cheap: one T2 vision call plus deterministic code per brand.
- Good, because screenshots give the critic (ADR-0014) a concrete visual reference of the brand.
- Bad, because we maintain a crawler and a computed-style extractor; bot-protected sites cost Firecrawl credits.
- Bad, because template-default detection is heuristic and will misfire on some sites.

### Confirmation

- Golden set (ADR-0011) includes hand-labelled BrandKits for 10 SME sites: metrics are palette match (ΔE to labelled colours), font family match, logo selection accuracy, quote verbatim rate (must be 100 %), and human rating of tone/visual DNA.
- Validator tests for verbatim-quote and candidate-only colour/font rules.

## Pros and cons of the options

### Crawl4AI primary + Firecrawl fallback (chosen)

- Good, because full control of rendering and JS hooks for computed styles; no per-page cost on the common path; hosted fallback for hard sites.
- Bad, because two integrations and our own browser fleet to run.

### Firecrawl only

- Good, because zero crawler operations, good JS/anti-bot handling, and it now offers branding-oriented extraction formats.
- Bad, because per-page cost on every brand, less control over computed-style sampling, and the most important extraction logic would live in a vendor's black box. Kept as fallback and as a benchmark in evals.

### Hand-rolled Playwright only

- Good, because full control.
- Bad, because re-implementing Markdown cleaning, crawl politeness and page selection that Crawl4AI provides.

### LLM extracts everything (B)

- Good, because quick to build.
- Bad, because models confidently invent hex codes, font names and quotes; errors would propagate to every asset.

## Revisit triggers

- Firecrawl fallback rate > 30 % of brands (consider Firecrawl primary).
- Golden-set palette or logo accuracy below target after two iterations.

## More information

- Crawl4AI: <https://docs.crawl4ai.com/> · Firecrawl: <https://docs.firecrawl.dev/>
