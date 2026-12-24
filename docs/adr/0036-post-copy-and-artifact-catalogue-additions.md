---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
related: [ADR-0001, ADR-0005, ADR-0015, ADR-0018, ADR-0024, ADR-0026, ADR-0029, ADR-0030]
---

# ADR-0036: Post copy as its own artifact, and other additions to the artifact catalogue

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0038](0038-multi-frame-formats.md), [ADR-0039](0039-post-copy-before-gate-1.md) and [ADR-0043](0043-scheduling-and-publishing.md) (2026-11-07).** `AssetSet` joins the catalogue; PostCopy is produced in the `writing_posts` state and approved at Gate 1; `ScheduledPost` moves from reserved to built.

## Context and problem statement

The ADR-0001 review asked what is missing from the artifact catalogue. Social captions and hashtags lived inside each Concept, so they could not be edited, versioned or exported separately from the image. ADR-0029 (strategy and calendar) and ADR-0030 (brand library) have since added artifacts. The product owner asked for anything else useful, including the content planner's suggestions. What else belongs in the catalogue?

## Decision drivers

- Every piece customers edit or export separately needs its own version history.
- Captions differ per channel and placement (length, hashtags, tone).
- Approvals and estimates should be auditable.
- Reserve shapes now for future features (ADR-0026) without building them.

## Considered options

1. **Add `PostCopy` (per concept × placement) and `Quote` (pinned estimate); reserve `ScheduledPost` and `PerformanceReport`; record the full catalogue in one place.**
2. Keep captions inside Concepts.

## Decision outcome

**Chosen option 1.**

### New run-level artifacts

| Artifact | Contents | Produced by |
|---|---|---|
| **PostCopy** (one per concept × placement, e.g. Instagram feed, Instagram story, Facebook, LinkedIn, Meta ad primary text and headline, Google RSA assets) | caption or primary text, headline, description, **hashtags** (branded tags from the ChannelProfile + researched topical tags), **alt text** for accessibility, first comment, link with UTM parameters, CTA button type; validated against placement limits | new step `copy.post` (T2 single call), then lint, humanisation and claims check (ADR-0015, ADR-0024) |
| **Quote** | the estimate a person approved at a gate: slots, items, unit costs from the price table at that moment, budget at that moment | gate estimate (ADR-0016, ADR-0032); pinned by the `GateDecision` |

- PostCopy is versioned independently of the image: editing a caption never touches the asset, and vice versa (ADR-0031 impact rules).
- Export packages (ADR-0018) and the calendar export (ADR-0029) take captions from PostCopy.

### Reserved (schemas sketched, not built)

- **ScheduledPost**: a PostCopy plus assets bound to a date, channel and account; for future publishing to Meta Business Suite and similar tools.
- **PerformanceReport**: metrics joined back to assets (ADR-0026).

### Full catalogue after ADR-0029, ADR-0030 and this ADR

- **Brand library (workspace, long-lived):** BrandKit, CompanyProfile, OfferingKit, Audience, CompetitorSet, ClaimsRegister, ReferenceBoard, ChannelProfile, ContentStrategy (always-on).
- **Reference data:** MomentsCalendar (per market).
- **Per run:**
  - inputs and research: Brief, CrawlSnapshot, Source, ResearchBrief
  - strategy and planning: CreativeDirections, CampaignStrategy, ContentCalendar, CampaignPlan, Concept
  - generation: PromptSpec, Asset, QAReport
  - copy and approvals: PostCopy, GateDecision, Quote
  - delivery: ExportPackage
- **Reserved:** ScheduledPost, PerformanceReport.

### Consequences

- Good, because captions are editable, versioned and exportable on their own, per channel.
- Good, because approvals are auditable against the exact estimate shown.
- Bad, because more artifacts per concept (one PostCopy per placement); acceptable, as they are small.

### Confirmation

- Tests: placement limits enforced on PostCopy; every gate approval with spend references a Quote.
- Golden-set eval for `copy.post` alongside `copy_humanise`.

## Pros and cons of the options

### Separate PostCopy and Quote (chosen)

- Good, because it matches how social teams work: captions are edited separately from images.

### Captions inside Concepts

- Bad, because one edit re-versions the whole concept, and there is no per-placement copy.

## Revisit triggers

- Channel publishing starts: promote ScheduledPost from reserved to built, in a new ADR.
