---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0002, ADR-0007, ADR-0013, ADR-0014, ADR-0017, ADR-0020, ADR-0027, ADR-0028]
---

# ADR-0008: Video generation — Higgsfield aggregator, image-first keyframes, draft→final routing, async jobs

> **Implementation:** ⛔ Blocked: video from finished pictures as async jobs; every submission carries a signed webhook address (served under `/api/hooks/video/higgsfield`, because only `/api` reaches the backend on App Platform), so a finished clip comes home at once, and the per-minute reconciler stays as the fallback. When the per-minute check has finished more than a fifth of the week's clips, the queue shows "Video clips are arriving late" with what to check. Waits on a vendor: the real Higgsfield webhook signature scheme is unverified (needs Higgsfield's documentation or a live clip); until then the per-minute reconciler finishes every clip. Multi-shot reels: ADR-0038 (checked 2026-11-09; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0047](0047-generation-providers-revised.md) (2026-11-07).** Higgsfield's API documentation confirms signed webhooks (`hf_webhook`, statuses `completed`, `failed`, `nsfw`), `Idempotency-Key`, an estimate endpoint, seven-day default retention (shortened with `Hf-Expires-After`) and no charge for failed or moderated requests. The reconciler stays mandatory because deliveries are not retried once data has expired. Video routes use the API catalogue.

> **Amended by [ADR-0064](0064-video-prices-from-higgsfield.md) (2026-11-08).** Each clip is priced by Higgsfield's estimate endpoint for the exact request before it is submitted; Athena keeps no video prices of its own.

> **Amended by [ADR-0027](0027-generation-providers-openai-and-higgsfield.md) and [ADR-0028](0028-connected-provider-accounts-and-hybrid-billing.md) (2026-11-07).** fal.ai is no longer the planned second adapter. Higgsfield is reached through its REST API for Athena's account and through MCP for user-connected accounts.

## Context and problem statement

Short-form video (5–15 s social clips, 9:16 / 1:1 / 16:9) is a key deliverable but the most expensive and least controllable one. The video model landscape (Kling, Seedance, Wan, MiniMax/Hailuo, Veo and others) changes monthly. We need to decide how we access models, how we keep videos on-brand, how we route between draft and final quality, and how we handle long-running asynchronous jobs.

## Decision drivers

- **Brand lock**: text-to-video drifts from brand palette, product appearance and composition.
- **Cost**: a final-quality clip costs roughly 10–100× an image; drafts must be cheap.
- **Model churn**: the best model for a given motion style changes often.
- **Async**: generation takes from tens of seconds to many minutes; results arrive via callback or polling.
- **Reliability**: no lost jobs, no double-charged jobs.

## Considered options

Access:
1. **Higgsfield API as a single aggregator** (one key, many models), behind our own `VideoProvider` interface.
2. Direct integrations with each video model vendor.
3. Another aggregator (fal.ai, Replicate) as primary.

Generation mode:
- A. **Image-first** (brand-locked keyframe → image-to-video) always.
- B. Text-to-video allowed when no keyframe is suitable.

## Decision outcome

**Chosen: Higgsfield behind a `VideoProvider` interface (option 1) + image-first always (A).**

### Image-first policy

- Every video starts from a **keyframe `Asset` that has passed image QA** (ADR-0014) — and for final renders, one the user has approved at Gate 2. Keyframes are produced by the image pipeline (ADR-0007) with the video's target aspect ratio.
- Optional **end frame** (first/last-frame conditioning) when the model supports it, also brand-locked.
- **Text-to-video is not used for deliverables.** It may be used internally for motion-style exploration only, never shown as a candidate asset.
- **Text, logo and end-card are composited after generation** (ffmpeg pipeline, ADR-0013); prompts instruct the model to avoid generating text.

### Draft → final routing

| Stage | Purpose | Model class (config) | Settings |
|---|---|---|---|
| **Motion draft** | let the user judge motion, pacing and camera at Gate 2 | cheapest acceptable image-to-video model | ≤ 720p, 5 s, no audio |
| **Final** | deliverable | premium model selected per motion style (people/lifestyle, product orbit, cinematic camera move, stylised) | 1080p, 5–10 s, audio off by default |

- Finals are rendered **only after the user approves a draft** at Gate 2 (explicit credit reservation shown).
- `config/video_routing.yaml` maps `(motion_style, duration, aspect_ratio) → model, settings`, versioned and eval-validated like image routing.
- Video QA samples frames (first, last, every 1 s) through the image critic plus temporal checks (flicker/morphing via frame-to-frame embedding distance, product-shape drift vs keyframe). One automatic retry for drafts; finals that fail QA go to `needs_attention` rather than auto-retrying at premium cost.

### Async handling

- Submit → store provider job id on the `step_run`, state `awaiting_callback` (ADR-0002).
- **Webhook** endpoint `/v1/hooks/video/<provider>` verifies signature (if provided) and correlates by our idempotency key and provider job id. Webhooks are treated as hints: on receipt we **fetch the job status from the API** rather than trusting the payload.
- **Reconciler** periodic job (every 60 s) polls all `awaiting_callback` jobs older than their expected duration, so a lost webhook only delays completion.
- Outputs are downloaded immediately to our object storage (provider URLs expire) and become `Asset` artifacts with provenance.
- Timeouts per model class (e.g. 20 min); on timeout the job is cancelled at the provider (if possible) and the reservation released or captured according to the provider's charge semantics.

### Consequences

- Good, because one integration gives access to many models, and switching the model for a motion style is a config change.
- Good, because image-first keeps palette, product and composition on-brand and lets cheap image QA filter before expensive video spend.
- Good, because the reconciler makes us robust to webhook delivery problems.
- Bad, because the aggregator is a dependency and margin layer: if Higgsfield raises prices, drops a model or has an outage, all video is affected. Mitigation: the `VideoProvider` interface is shaped around generic image-to-video parameters so a second adapter (fal.ai or a direct vendor) can be added in days.
- Bad, because image-first constrains some creative styles (e.g. pure abstract motion); acceptable for SME ad use.
- Neutral, per-second pricing makes duration the primary cost lever; the planner (ADR-0016 gate estimate) defaults to 5–6 s clips.

### Confirmation

- No code path can submit a video job without a `keyframe_asset_id` whose `QAReport` passed (validated in the step and by DB FK).
- Integration test with recorded provider responses covering: webhook first, poll first, duplicate webhook, lost webhook, timeout (ADR-0025).
- Dashboard: jobs completed via webhook vs reconciler; alert if the reconciler completes > 20 % of jobs.

## Pros and cons of the options

### Higgsfield aggregator (chosen)

- Good, because one key/billing/job format over many video models; self-serve, pay-as-you-go API.
- Bad, because an extra intermediary and some uncertainty about webhook guarantees (to verify in the Phase 5 spike).

### Direct vendor integrations

- Good, because lowest unit price and earliest access to features.
- Bad, because N contracts, N job formats, N billing relationships; poor fit for a small team while the model ranking is unstable.

### Other aggregator as primary

- Good, because comparable breadth; some have strong developer tooling.
- Neutral, a credible fallback adapter. The brief selects Higgsfield; we keep the alternative as the planned second adapter.

### Text-to-video for deliverables

- Bad, because brand drift and higher QA failure rates at the most expensive step.

## Revisit triggers

- Higgsfield price change > 25 %, dropped access to a model we route to, or SLA problems in two consecutive months.
- A native-audio or longer-duration requirement our routed models cannot meet.
- Video share of spend > 60 % — revisit draft settings and default durations.

## More information

- Vendor facts (checked 2026-11-05, secondary sources; verify before implementation): Higgsfield advertises a self-serve developer API with pay-as-you-go USD billing separate from consumer plans, covering many video/image models with per-second pricing. Webhook semantics for the official API were not confirmed — hence the reconciler.
