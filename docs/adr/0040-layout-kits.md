---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
consulted: [content planner]
related: [ADR-0005, ADR-0009, ADR-0011, ADR-0013, ADR-0030, ADR-0031, ADR-0037, ADR-0038, ADR-0041]
---

# ADR-0040: Layout kits — designer-authored template families, versioned in the repo and per client in the brand library

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

ADR-0013 composites text and logos from "8–12 HTML/CSS templates at launch". The pipeline around it is specified in detail, but the templates decide whether a post looks designed or like a banner generator. An agency sells design; its designers will want control over hierarchy, spacing, type scale and per-client looks, and clients expect their feed to have a recognisable system. Where do templates live, who authors them, how are they versioned, and how does a client get its own look?

## Decision drivers

- Designers, not engineers, should own the look; they work in HTML/CSS or in design tools, not Python.
- Templates are quality-critical code: versioned, reviewed, snapshot-tested (ADR-0011, ADR-0025).
- Each client needs its own system; the default must still look good.
- Variety: the same template family on every post is the "banner generator" failure.
- Multilingual text (ADR-0041) and multi-frame formats (ADR-0038) need template support.

## Considered options

1. **Layout kits.** A base library of template families in the repo; a per-client `LayoutKit` artifact in the brand library that pins, overrides or adds families; the planner picks a family per concept; the compositor renders only from the pinned kit.
2. **One global template set**, tuned by engineers (status quo).
3. **Design-tool integration first** (import Figma frames as templates).

## Decision outcome

**Chosen option 1**, because it gives designers ownership and clients a system, while keeping templates testable and versioned like prompts.

### Template families

- A **template family** is a folder: `family.yaml` (name, formats, ratios supported, slots: headline, subline, cta, logo, legal, badge; min and max lines and font sizes; safe areas per ratio; contrast rule; scrim and panel options; frame roles for carousels) plus one HTML/CSS file per ratio or a responsive single file, plus a preview render per ratio.
- Templates bind **brand tokens**, never literal values: `--brand-primary`, `--font-heading`, `--logo-light`, which the compositor fills from the BrandKit (ADR-0009) at render time. Script-aware font fallbacks per locale (ADR-0041) are part of the token set.
- The **base library** lives in the repo at `layouts/base/<family>/`, versioned with a `version` field and eval-gated like prompts (ADR-0011): snapshot renders on fixture plates must be reviewed in the PR.

### LayoutKit (brand library, ADR-0030)

- `LayoutKit { base_version, families: [{name, source: base | client, overrides}], default_family_per_format, excluded_families }`, immutable and versioned (ADR-0005); runs pin the version they used.
- A client kit starts as "base library, this version". Designers fork a family into the client's kit (edited HTML/CSS stored as blobs on the artifact), set defaults per format, and exclude families that do not fit the brand. A kit editor in the web app renders live previews with the client's BrandKit on fixture plates; saving creates a new version.
- Changing a kit marks affected composited assets for **free re-layout** (ADR-0031 impact rule: layout changes never regenerate plates).

### Selection and variety

- `plan.concepts` chooses a `template_family` per concept from the pinned kit's families for that format, guided by the concept's tone and frame roles; the choice is a field on the Concept and editable at Gate 1.
- A deterministic variety rule: no family is used for more than 40 % of a calendar month's slots per channel unless the kit marks it as the signature family. The operations console (ADR-0044) shows family usage per client per month.

### Consequences

- Good, because design quality has an owner and a place, and each client gets a system rather than a theme.
- Good, because templates are code with versions, previews and snapshot tests, so a design change is reviewable and reversible.
- Bad, because the agency must author and maintain families; the base library needs 8–12 strong families before Phase 3, which is design effort the roadmap must account for.
- Bad, because a kit editor is a non-trivial UI; a first version may be "upload the folder" with previews only.
- Neutral, Figma-to-template import is attractive but out of scope; a later ADR may add it.

### Confirmation

- Snapshot tests: every base family × ratio × fixture plate renders byte-stably; every family satisfies contrast and safe-area rules on all fixture plates.
- Tests: compositor refuses a family not in the run's pinned kit; kit changes mark assets without enqueueing generation.
- Metric: human "looks designed" rating ≥ 4/5 on QA-passed assets (roadmap Phase 2/3); family usage distribution per client.

## Pros and cons of the options

### Layout kits (chosen)

- Good, because ownership, versioning and per-client systems in one model.
- Bad, because design effort up front.

### One global template set

- Good, because least to build.
- Bad, because every client looks the same and designers cannot change it without an engineer.

### Design-tool import first

- Good, because designers stay in their tool.
- Bad, because robust Figma-to-HTML with dynamic slots and multilingual text is a project of its own; it can sit on top of kits later.

## Challenges to the brief

None. This deepens ADR-0013 and extends ADR-0030's brand library.

## Revisit triggers

- Designers spend more than a day per client kit: build the Figma import or a visual editor.
- Human "looks designed" rating stays below 3.5/5 after the base library's second iteration.
