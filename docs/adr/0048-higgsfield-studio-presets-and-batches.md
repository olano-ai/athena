---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
related: [ADR-0009, ADR-0012, ADR-0013, ADR-0014, ADR-0015, ADR-0024, ADR-0029, ADR-0030, ADR-0038, ADR-0047]
---

# ADR-0048: Higgsfield Marketing Studio and Ads Studio — preset and batch routes behind the adapter, benchmarks for brand extraction, never Athena's planning or QA

> **Implementation:** ⛔ Blocked: Marketing Studio templates and Ads Studio batches built as priced, budget-checked routes that go through compositing, QA and claims like any plate, with AI-persona templates labelled and refusing testimonial text; switched off (`config/preset_routes.yaml`). Waits on the owner: the list of presets the API exposes (`GET /api/presets` once a Higgsfield key is saved) and a check of the field names against Higgsfield's documentation (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

Higgsfield ships two products that overlap with parts of Athena. Facts below were checked on 2026-11-07 against Higgsfield's own pages.

- **Marketing Studio** turns a product link or product photos into "ready to post" content: product shots, ads, marketplace images, posters (editable as layers), UGC-style and motion videos of up to 15 seconds, from a library of 1,500+ templates, with 40+ avatars. It builds a **Brand Kit** from a website and offers an **Ad Reference** mode that recreates an existing ad's structure with the user's product. Its image model is available in the **Higgsfield API** (`POST /marketing-studio/image`, with presets listed at `GET /marketing-studio/image/presets`, up to 16 reference images, 1k to 4k). Its **video** presets are reachable through MCP and the website, not through the API catalogue we read.
- **Ads Studio** imports a brand and products from a website, finds selling angles, writes copy and renders static ads. In the API it is `POST /higgsfield/ads-studio/v1.0`: a brief becomes 1 to 8 ad concepts rendered as images (one image per concept) with up to 10 product reference images. Resolution, quality and renderer are not caller inputs. On the website each ad costs 4 credits.
- Higgsfield names agencies managing several clients among the intended users.

These overlap with Athena's brand extraction (ADR-0009, ADR-0030), angle and copy generation (ADR-0015, ADR-0029), concept-to-image path (ADR-0012 to ADR-0014) and carousel frames (ADR-0038; Higgsfield's CLI also has a `social_carousel` preset of three to ten slides). What Athena adds is not in either studio: verified brand extraction with evidence, claims compliance, multi-client budgets and scheduling, internal and client review stages, supplied-media plates, locales, lineage and provenance. What the studios do well is formats Athena's PromptSpec cannot express: avatar and UGC-style video, template-driven product shots, bulk static variants. How do we use them?

## Decision drivers

- Use capabilities we will not build soon without giving up provenance, claims checks or brand control.
- Brand knowledge needs evidence pointers and verbatim quotes (ADR-0009); a vendor's brand kit offers neither.
- Every asset must pass Athena's QA, claims check and gates, whatever produced it.
- Synthetic presenters raise disclosure and claims questions (ADR-0024).
- Vendor concentration is already a risk (ADR-0047).

## Considered options

1. **Use the studios as generation routes behind the Higgsfield adapter**, with their brand kit and copy used only as eval benchmarks.
2. **Replace Athena's brand extraction and offering kits** with Higgsfield's brand kit fetch.
3. **Build Athena on top of Marketing Studio** as the generation engine.
4. **Ignore them.**

## Decision outcome

**Chosen option 1**, because it adds formats and speed where PromptSpec is weak while keeping brand knowledge, claims, QA, gates and cost control inside Athena.

### What changes

- `PromptSpec.purpose` gains `preset` and `batch`. A `preset` block carries `family` (`marketing_studio_image`, `ads_studio`), `preset_id` (from config), product references (OfferingKit photos, injected mechanically), an optional person reference and the target ratio. The compiler produces it only when routing says the format is outside what structured fields can express.
- **Marketing Studio Image presets** (`enhance_prompt = true` with a `preset_id` and one or two images, product first) run through the Higgsfield API. **Ads Studio** batches run through the API with a brief assembled from the Concept, the BrandKit and the audience, so one request returns up to eight candidate images for Gate 2's "more options" or for a Gate 1 concept that asked for variants.
- **Marketing Studio video presets** (UGC, unboxing, TV spot, hyper motion) are available only through MCP, so only on a client's connected Higgsfield plan or an explicitly enabled agency plan, and are flagged experimental. Image-first video (ADR-0008) stays the default for brand-locked work.
- Outputs are ordinary `Asset`s with `plate_source = generated` and `renderer = higgsfield_preset@<version>`. They go through compositing, QA and the claims check like any plate. Metering follows ADR-0047's Higgsfield rules (estimate endpoint, idempotency key, USD capture on completion).
- **Brand input is Athena's.** Athena passes its own BrandKit values, OfferingKit references and copy; it never imports or trusts Higgsfield's brand kit. Higgsfield's **brand kit fetch and Ads Studio angle copy are benchmarks only** in the eval harness, compared with ADR-0009's golden-set labels and ADR-0015's humanisation metrics.
- **Text:** Ads Studio and posters render text inside the image. On-asset text is still composited by Athena (ADR-0013) unless the PromptSpec opts in to in-image text, in which case the OCR check applies. A preset output that carries unwanted baked-in text is a QA defect (`text_mismatch`), handled by the fix loop.
- **Synthetic presenters:** any output with an avatar or AI persona is labelled **"AI persona"** on the Gate 1 card, in export and provenance sheets, and is excluded from testimonial-style or customer-voice claims (amends ADR-0024).
- Preset ids, costs and allowed purposes live in `config/preset_routes.yaml`; a Phase 2 spike lists the presets the API exposes and their prices.

### Where they are not used

Not for brand extraction, offering extraction, strategy, angle or copy generation, calendar planning, QA, claims checking or any gate decision. Athena is not built on the studios.

### Consequences

- Good, because UGC-style, template-driven and batch formats become available without building them, through an integration already in place.
- Good, because brand, claims and QA stay in Athena, so the studios cannot weaken them.
- Good, because the benchmarks tell us whether our own extraction and copy are ahead of a funded competitor's.
- Bad, because preset quality is a black box that changes as Higgsfield updates templates; routes need re-evaluation after catalogue changes.
- Bad, because more of the output depends on Higgsfield, and avatar content adds a disclosure and claims-handling burden.
- Bad, because Marketing Studio and Ads Studio are also tools the agency's own clients or competitors could use directly; this is a positioning note, not a build decision.
- Neutral, ADR-0038's frame model stays Athena's own; a Higgsfield carousel preset is at most an alternate generator for a frame set, evaluated in Phase 2.

### Confirmation

- Router tests: `preset` and `batch` purposes resolve only for the listed use cases and never as a default; a run without a usable Higgsfield transport reports the route unavailable before Gate 1.
- QA and the claims check run on 100 % of preset and batch outputs; AI-persona labels are present on every avatar output (test on fixtures).
- Eval slices: Ads Studio batch vs Athena concept-to-spec on pilot briefs (human on-brand and "would use this" ratings); UGC-style presets vs image-first video; Higgsfield brand kit fetch vs ADR-0009 on the golden set, reported in `evals/reports/`.

## Pros and cons of the options

### Routes behind the adapter, benchmarks only for brand and copy (chosen)

- Good, because it captures their strengths and keeps Athena's guarantees.
- Bad, because black-box outputs need the same QA as everything else.

### Replace brand extraction with Higgsfield's brand kit

- Good, because less to build in Phase 1.
- Bad, because no evidence pointers, no verbatim-quote validation, no candidate-only colour rule, no diffing against the client's edits, and a vendor-controlled schema under every asset.

### Build on Marketing Studio

- Good, because the fastest route to templates and video ads.
- Bad, because multi-client management, claims compliance, review stages, budgets and provenance would sit outside the engine, and Athena would depend on a UI-first product whose API covers only part of it.

### Ignore

- Good, because nothing to maintain.
- Bad, because the formats Athena cannot express stay unavailable.

## Challenges to the brief

None. The brief predates these Higgsfield products.

## Revisit triggers

- Higgsfield's API exposes Marketing Studio video presets: move video presets from MCP to the API route.
- Preset outputs beat Athena's own on the human on-brand rating by a clear margin: widen the allowed purposes.
- A platform or client policy forbids synthetic persons in ads: disable avatar presets for that workspace.
- Higgsfield changes Marketing Studio or Ads Studio pricing by more than 30 %, or retires the API endpoints.

## More information

- Facts checked **2026-11-07 against Higgsfield's own pages**: [Marketing Studio overview](https://higgsfield.ai/marketing-studio-intro), [the new Marketing Studio](https://higgsfield.ai/blog/new-marketing-studio-higgsfield), [Ads Studio](https://higgsfield.ai/blog/higgsfield-ads-studio), [tools guide](https://higgsfield.ai/enterprise-help-center/platform/tools-creative-workflow), [CLI skills](https://higgsfield.ai/creator-hub/help-center/integrations/how-do-i-access-higgsfield-via-cli), and the API pages for [Marketing Studio Image](https://docs.higgsfield.ai/docs/models/marketing-studio-image.md) and [Ads Studio](https://docs.higgsfield.ai/docs/models/ads-studio.md). Website prices seen: Ads Studio 4 credits per ad (about US$0.20 at the stated US$0.05 per credit); Marketing Studio 15 s 720p video about 89 credits. API prices come from the estimate endpoint. Verify before building.
