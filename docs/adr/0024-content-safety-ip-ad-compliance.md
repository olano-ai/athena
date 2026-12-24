---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0009, ADR-0010, ADR-0013, ADR-0014, ADR-0015, ADR-0023]
---

# ADR-0024: Content safety, intellectual property and advertising-claims compliance

> **Implementation:** ✅ Completed: claims and regulated-category rules, people consent, provenance sheet and AI-disclosure reminder, competitor similarity as a note (ADR-0060), and the critic's own safety check on every picture (anyone under 18, alcohol or gambling for a person to check; sexual content, violence, weapons, drugs or hateful symbols block the picture) (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0060](0060-competitor-material-may-be-reproduced.md) (2026-11-08).** Concepts may reproduce a competitor's tagline, format and distinctive look, and competitor creatives may be style or layout references. The similarity check becomes a note at the gates, never a block. The claims rules and the own-logo-only rule are unchanged.

> **Amended by [ADR-0048](0048-higgsfield-studio-presets-and-batches.md) (2026-11-07).** Outputs that show an avatar or AI persona are labelled "AI persona" at Gate 1 and in export and provenance sheets, and are excluded from testimonial-style or customer-voice claims.

## Context and problem statement

Athena produces ads that customers publish under their name. Risks: unsupported or misleading claims, imitation of competitors' creatives, use of reference images the customer has no rights to, depictions of real people, regulated categories (health, finance, alcohol), and platform rules on AI-generated content. We need product-level rules the pipeline enforces.

## Decision drivers

- Customers are liable for their ads, but we must not make it easy to produce non-compliant ones.
- Singapore Code of Advertising Practice (ASAS) principles — legal, decent, honest, truthful; substantiation of claims — and platform ad policies (Meta, Google).
- Copyright/trademark risk from references and competitor material.
- Platform disclosure rules for AI-generated or altered media.

## Considered options

1. **Pipeline-enforced rules: claims whitelist from evidence, competitor material as text-only analysis, rights attestation for uploads, no real-person likeness generation, regulated-category flags, provenance metadata preserved.**
2. Terms-of-service disclaimer only.

## Decision outcome

**Chosen option 1.**

- **Claims**: copy may only make factual claims (prices, discounts, awards, certifications, "No. 1", health/efficacy statements, comparisons) that map to a **CompanyProfile fact with evidence** (ADR-0009) or a fact the user explicitly entered and attested. The claims check (ADR-0014, ADR-0015) blocks others. Superlatives and comparative claims against named competitors are blocked by default.
- **Competitor material**: competitor ads, pages and images are used only as **analysed text** (ADR-0010). They are never passed as image references to generators, and concepts may not reproduce a competitor's tagline or distinctive visual identity. The critic includes a similarity check of generated assets against stored competitor creatives (embedding similarity threshold).
- **Client references**: uploaded reference ads/images require a rights attestation ("I own these or am using them as style inspiration"). Third-party reference ads are used as **style** references (described and, where useful, passed with role `style`), never as `layout`/`product` references to copy them.
- **People**: no generation of identifiable real people (celebrities, public figures) or of the client's staff from photos without explicit consent attestation. Generic models/people only.
- **Regulated categories** (health/medical, financial services, alcohol, weight loss, education outcomes, property): detected from CompanyProfile; enable stricter claim rules and show a compliance reminder at Gate 1 and Gate 2.
- **Safety**: provider moderation results are respected; additional checks for minors, sexual content, violence, hateful symbols. Blocked items are never shown as candidates.
- **AI provenance**: we **preserve** provider provenance signals (C2PA metadata where present; invisible watermarks such as SynthID are untouched by our compositing) and record generation provenance in `ExportPackage`. The export sheet reminds users of platform AI-disclosure labels.
- **Trademarks/logos**: only the client's own logo is ever placed (ADR-0013).

### Consequences

- Good, because the most common compliance failures (unsupported claims, imitation) are blocked by design.
- Good, because it is a trust feature for agencies.
- Bad, because some legitimate claims will be blocked until the user adds evidence; the UI must make "add evidence" easy.
- Bad, because similarity checks against competitor creatives need a maintained embedding index per workspace.

### Confirmation

- Eval suite with adversarial briefs (asks for "best in Singapore", competitor comparisons, health cures) — blocked rate must be 100 %.
- Audit log of attestations.

## Pros and cons of the options

### Pipeline-enforced rules (chosen)

- Good, because compliance is a property of the system.
- Bad, because more checks and some friction.

### Disclaimer only

- Bad, because shifts all risk to SME customers who lack legal review, and damages platform reputation.

## Revisit triggers

- Legal review findings; new ASAS guidance or platform policy changes on AI content.
