---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
consulted: [content planner]
related: [ADR-0001, ADR-0012, ADR-0013, ADR-0014, ADR-0024, ADR-0027, ADR-0030, ADR-0038]
---

# ADR-0037: Supplied media as first-class plates — client photos and clips go through the compositor, not the generator

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0047](0047-generation-providers-revised.md) (2026-11-07).** Background removal and upscaling in `media.prepare` run in `worker-media` with open-source models. Higgsfield's MCP utilities are used only when a client's connected Higgsfield plan funds the run.

## Context and problem statement

Every asset in ADR-0001 to ADR-0036 is produced by image generation: a Concept becomes a PromptSpec, a model draws a plate, the compositor adds text and logo. Yet a large share of SME social content is the client's own material: a product shot from a photographer, a photo of the shop, a staff portrait, a short phone clip of a dish being plated. Agencies already hold these files, clients trust them, and they carry no "AI look" risk. Athena had no path for them except as *reference images* for a generator. How do supplied photos and clips become finished posts?

## Decision drivers

- Most always-on posts for an F&B, retail or services client use real photos. Forcing generation wastes money and produces something less true than the original.
- A supplied-media path is the **hedge** if Phase 2 generation quality disappoints: brand library plus compositor plus humanised captions is still a product.
- Supplied plates skip the expensive and subjective parts of QA (AI-look rubric, product drift) but still need the objective checks (contrast, safe zones, claims).
- Rights: the agency must attest that it may use the file (ADR-0024).
- Keep one Asset model so Gate 2, export and publishing treat both kinds alike.

## Considered options

1. **Supplied media as a first-class plate source.** `Asset.plate_source` distinguishes generated, uploaded and derived plates; a Concept chooses `media_source`; a cheap `media.prepare` step replaces `image.generate`; QA skips the generation-only checks.
2. **Always generate.** Supplied photos are only `product`/`style` references for the generator (status quo).
3. **Uploads bypass the pipeline.** Staff composite in their design tool and upload the finished post.

## Decision outcome

**Chosen option 1**, because it uses the client's best material at near-zero cost, keeps every asset inside the same artifact, QA, gate and export model, and gives the team a working product even while generation quality is being proven.

### Model changes

- `Asset.plate_source: Literal["generated", "uploaded", "derived"]`. `derived` covers aspect-ratio variants and reframes of either kind.
- `Concept.media_source: Literal["generated", "supplied", "either"]` with `supplied_media_refs: list[BlobRef]` (photo or clip, with the OfferingKit or ReferenceBoard item it came from, or a per-run upload). Default `either`: the planner proposes `supplied` when an OfferingKit or the brand library holds a usable photo for the offering and format, else `generated`. The user can switch a concept at Gate 1 and sees the cost difference (supplied is free of generation spend).
- Supplied files live in the brand library (OfferingKit photos, a new `MediaLibrary` section of the ReferenceBoard: venue, people, lifestyle, behind the scenes) or are uploaded with the Brief. Each upload records a **rights attestation** (ADR-0024) and the people shown consent flag when faces are visible.

### Work item path for supplied plates

```
compiling → preparing → qa → ready | needs_attention
```

- `compiling` still produces a PromptSpec, but only its `aspect_ratio`, `text_layers`, `safe_zones`, `brand` and `text_mode` fields are used; `subject`, `scene`, `lighting`, `style` are empty, and `references` holds the supplied file with role `plate`.
- **`media.prepare`** (code, `worker-media`): colour-managed decode, EXIF orientation, crop or smart-reframe to the ratio (saliency-based, with the compositor's safe zones in mind), optional Higgsfield **background removal** or **upscale** when the file is below the ratio's minimum size (ADR-0027 utilities, metered), light normalisation (no stylisation). Clips: trim to the slot's duration, scale, frame-sample for QA. Output: the plate blob with `plate_source = uploaded`.
- Then `layout.composite` and `qa.critic` as usual.

### QA for supplied plates (amends ADR-0014)

| Check | Supplied plate |
|---|---|
| 1 Technical | runs (minimum resolution for the ratio, file integrity) |
| 2 Palette distance | runs as **advisory only**: a real photo need not match the palette; the compositor picks text colours and scrims to stay on brand |
| 3 Text accuracy | runs only for composited layers (OCR not needed) |
| 4 Reference fidelity | skipped |
| 5 Composition safety | runs (safe zones for text and logo) |
| 6 Vision rubric | **brand adherence and integration only**; AI-slop, anatomy, pseudo-logo and product-drift items skipped |
| 7 Claims check | runs |

A supplied plate with a cluttered safe zone is fixed by the compositor (scrim or panel, alternative template) rather than by regeneration; `qa.fix` has no image retry for supplied plates.

### Consequences

- Good, because real-photo posts cost cents (compositing and copy only) and are ready in minutes.
- Good, because the brand library's photos are used rather than imitated, and clients recognise their own material.
- Good, because the product is useful before generation quality is proven.
- Bad, because the compositor must handle arbitrary photos: busy backgrounds, low contrast, faces under text. Template scrims, panels and smart reframing carry more weight.
- Bad, because the rights attestation adds a step to every upload, and people-consent handling must be explained to clients.
- Neutral, mixed campaigns (some generated, some supplied) are normal; the Gate 1 estimate shows both.

### Confirmation

- Tests: a `supplied` concept never enqueues `image.generate`; its `usage_event`s contain no generation provider except the optional utilities.
- Golden set gains 10 supplied photos per brand; metric: QA pass rate at attempt 0 for supplied plates ≥ 90 %, and human "looks designed" rating ≥ 4/5.
- Roadmap Phase 2 exit: a supplied-media post from upload to `ready` in ≤ 5 minutes with zero generation spend.

## Pros and cons of the options

### Supplied media as a plate source (chosen)

- Good, because cheapest, truest and fully inside the existing model.
- Bad, because compositor robustness becomes a quality bottleneck.

### Always generate

- Good, because one path.
- Bad, because it spends money to approximate photos the client already has, with higher QA failure and lower trust.

### Uploads bypass the pipeline

- Good, because zero build effort.
- Bad, because no captions, claims check, provenance, calendar slot or export; two ways of working for the team.

## Challenges to the brief

The brief describes Athena as an image and video *generation* workflow. This ADR widens it: Athena is a content production workflow in which generation is one plate source among others. The content planner's point that most of the agency's monthly posts start from client photos drove the change.

## Revisit triggers

- Supplied-plate QA pass rate below 80 % after two compositor iterations: add a smart-crop or photo-retouch step.
- More than 70 % of posts are supplied media: reprioritise compositor templates over generation routing in the roadmap.
