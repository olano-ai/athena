---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
related: [ADR-0001, ADR-0005, ADR-0009, ADR-0012, ADR-0016, ADR-0024, ADR-0029, ADR-0031]
---

# ADR-0030: Brand library — long-lived brand, offering (product/service) and audience knowledge reused across campaigns

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0061](0061-competitor-social-content-analysis.md) (2026-11-08).** `CompetitorSet` gains each competitor's social handles, and competitor posts, analyses and reel breakdowns are kept per client and reused across campaigns.

> **Amended by [ADR-0037](0037-supplied-media-plates.md) and [ADR-0040](0040-layout-kits.md) (2026-11-07).** The brand library gains a media library (venue, people, lifestyle photos and clips with rights attestations) and a `LayoutKit` of template families per client.

## Context and problem statement

The initial plan built the BrandKit and CompanyProfile inside each run. In practice a brand runs many campaigns and, with always-on mode (ADR-0029), a new plan every month. Re-extracting the brand each time wastes money, loses the customer's edits and gives inconsistent results. The product owner also asked for a **product kit / service kit** next to the BrandKit: most ads sell a specific product or service, and product fidelity (packaging, shape, label) is one of the hardest things to get right.

Where does long-lived knowledge about a brand live, and what does it contain?

## Decision drivers

- Set up once per brand; the second campaign should be faster and cheaper.
- Customer edits must persist across campaigns.
- Product and service facts and images need their own structure, because campaigns target specific offerings.
- Runs must stay reproducible: a run uses fixed versions even if the library changes later.

## Considered options

1. **A workspace-level "brand library" of versioned artifacts (BrandKit, CompanyProfile, OfferingKits, Audiences, CompetitorSet, ClaimsRegister, ReferenceBoard, ChannelProfiles), reused and pinned by runs, with a "refresh from website" action.**
2. Keep brand artifacts per run and copy them forward.
3. Per-run BrandKit plus free-text product descriptions in the Brief.

## Decision outcome

**Chosen option 1.**

### Brand library (one per workspace, i.e. per brand)

| Artifact | Contents | Built from |
|---|---|---|
| **BrandKit** | as ADR-0009 | crawl, uploads, edits |
| **CompanyProfile** | as ADR-0009 | crawl, Brief free text, edits |
| **OfferingKit** × n (`kind: product \| service`) | name, category, description, variants/SKUs, price (with evidence), benefits, proof points (linked to the ClaimsRegister), target audience refs. **Product:** multi-angle photos, background-removed cut-outs, packaging/label references, must-show details, don'ts (e.g. never show the product opened). **Service:** process steps, outcomes, people/location photos, before/after rules, booking link | product pages and JSON-LD `Product`/`Offer` from the crawl; store feeds (Shopify, WooCommerce) when available; uploads |
| **Audience** × n | personas, pains, motivations, language they use (from reviews and research) | research (ADR-0010), strategy (ADR-0029), edits |
| **CompetitorSet** | competitors the customer confirmed or excluded, with domains and social pages | research, edits |
| **ClaimsRegister** | approved claims, each with evidence and an expiry (e.g. "promo valid until"); the single source the claims check uses (ADR-0024) | CompanyProfile facts, OfferingKits, user attestations |
| **ReferenceBoard** | the client's liked references, with style descriptors | uploads (Brief) |
| **ChannelProfile** × channel | handles, cadence defaults, branded hashtags, link-in-bio/UTM defaults, per-channel tone adjustments (e.g. LinkedIn more formal) | setup, edits |

- These are ordinary immutable, versioned artifacts (ADR-0005), scoped to the workspace instead of a run. Every run **pins** the versions it used.
- The **Brief** now references library items by id ("advertise OfferingKit X to Audience Y") instead of describing them in free text.
- **Product references are injected mechanically.** When a Concept features an offering, the PromptSpec compiler (ADR-0012) attaches that offering's reference images with role `product` and its must-show details and don'ts. The LLM does not choose them.
- **Refresh from website** re-crawls, re-extracts and shows a **diff** (new colours, new products, changed prices). The customer accepts changes field by field; accepted changes become new versions and trigger change propagation (ADR-0031).
- The first run's BrandKit check (ADR-0016) becomes a **brand library check**: BrandKit, offerings found and audiences, all confirmable or skippable.

### Consequences

- Good, because later campaigns skip ingestion and extraction (cost and minutes saved) and keep the customer's corrections.
- Good, because product fidelity gets first-class inputs (cut-outs, packaging references, must-show rules).
- Good, because claims are checked against one maintained register with evidence and expiry.
- Bad, because the library can go stale (prices, discontinued products); mitigated by refresh diffs, claim expiry and a "last refreshed" indicator.
- Bad, because more artifacts to design and present.

### Confirmation

- Second-campaign cost and time for a golden-set brand are at least 40 % lower than the first.
- Tests: runs reference pinned library versions; editing the library never changes a past run's inputs.
- Golden set adds labelled OfferingKits for e-commerce sites: product names and prices extracted correctly on ≥ 90 % of product pages.

## Pros and cons of the options

### Workspace brand library (chosen)

- Good, because it matches how brands work: one identity, many campaigns.
- Bad, because of the extra design and UX surface.

### Per run, copied forward

- Bad, because copies drift, edits get lost, and there is no single place to fix a wrong colour.

### Free-text products in the Brief

- Bad, because no structured product images or facts, so product fidelity and claims checking suffer.

## Revisit triggers

- Customers manage more than ~50 offerings per brand: add catalogue import, search and bulk tools.
- Store-feed integrations become a common request: write an ADR for e-commerce connectors.
