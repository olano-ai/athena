---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: []
informed: [content planner]
supersedes: []
related: [ADR-0008, ADR-0020, ADR-0047, ADR-0058]
---

# ADR-0064: Video prices come from Higgsfield's estimate for each request, not from a table of ours

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

ADR-0058 priced videos from per-second figures in `config/video_generation.yaml`. They were placeholders that nobody had checked against Higgsfield. The owner said Athena must use Higgsfield's own prices, not prices we hardcode, because a clip's price varies with the model, its length and its settings.

Two questions follow. Where does a price come from before a clip is made (for the budget checks and for what staff see)? What is recorded as the cost once it is made?

## Decision drivers

- The owner's instruction: Higgsfield's prices, not ours.
- Every external call is metered in USD, and spend-heavy steps pass the budget checks first (ADR-0020, ADR-0058).
- Prices change: a copy kept in Athena goes stale (CLAUDE.md rule 10).
- Higgsfield's status reply carries no cost (checked 2026-11-08).

## Considered options

1. **Ask Higgsfield's estimate endpoint for the exact request body, before submitting it, and record that amount as the cost when the clip completes.**
2. Keep a price table in config and check it against Higgsfield's pricing page by hand.
3. Read the cost afterwards from Higgsfield's usage analytics (`GET /models/usage`).

## Decision outcome

**Chosen option 1.**

- `HiggsfieldVideoProvider.estimate(endpoint, body)` calls `POST https://api.higgsfield.ai/estimate/<endpoint>` with the same body that will be submitted and reads `{"usd": "..."}`. Higgsfield's billing documentation calls this amount authoritative for the account. The price therefore follows whatever Higgsfield charges for that model, length and sound setting, and the 4K variant, as each is priced.
- The studio (`plan_video`, `start_video`) and the post pipeline (`video.generate`) ask first. The budget checks use that price, the job stores it, and it is metered when the clip completes. Higgsfield charges only requests that finish; failed, moderated and cancelled ones are not charged, so nothing is metered for them.
- If Higgsfield cannot give a price, nothing is submitted. The studio answers 424 ("could not price this video, so nothing was started or spent"), and a post's clip needs attention.
- Staff see the price before anything is made. The post's video maker asks `POST /api/items/{id}/video/price` whenever the length or sound changes. The studio has `POST /api/studio/videos/price`. The assistant has a `price_video` read tool and quotes it on the card (prompt `assistant.turn` 1.4).
- `config/video_generation.yaml` keeps only the endpoints, the lengths Athena offers, and whether a model takes `sound`. It holds no prices. Sound is sent explicitly and is off unless asked for: Higgsfield's default is on, and sound changes the price. Kling 3.0 Standard, Pro and 4K are offered alongside Kling 2.6 Pro. Final stays Kling 2.6 Pro; the owner moved the draft to the cheaper Kling 2.5 Turbo Standard (5 or 10 s, no sound option) on 2026-11-08.
- This is the Higgsfield **API**, billed in US dollars from the agency's API balance (ADR-0047). Higgsfield's MCP and CLI spend the credits of a higgsfield.ai plan instead. They stay reserved for client-connected plans, which are still blocked.

### Consequences

- Good, because the recorded cost is Higgsfield's own figure for that exact request, and no table of ours goes stale.
- Good, because a Higgsfield outage stops a video before anything is spent, not after.
- Bad, because each price shown costs one extra call to Higgsfield, which is free but adds a round trip. The post's video maker caches each length and sound combination for ten minutes.
- Bad, because the estimate is taken just before submitting. A price change in the seconds between the two calls would not be seen. Higgsfield's invoices remain the record for reconciliation.
- Images are unchanged: their cost comes from the token counts each provider returns, priced from `config/models.yaml` (ADR-0055).

### Confirmation

- Tests: the transport posts to `/estimate/<endpoint>` with the key and the body, and rejects an answer that is not a price. `VideoModel` has no price field. A post's clip and a studio clip are metered at Higgsfield's estimate for the very body that was submitted. Both price endpoints return Higgsfield's figure, and sound changes it. When the estimate fails, nothing is submitted or spent. The assistant's `price_video` returns Higgsfield's price.
- E2E: the post's video maker shows Higgsfield's price and updates it with the length and sound.

## Pros and cons of the options

### Option 2: a price table checked by hand

- Good, because it needs no extra call.
- Bad, because it is what the owner rejected, and it goes stale when Higgsfield changes prices or adds settings.

### Option 3: usage analytics afterwards

- Bad, because Higgsfield says analytics are not a billing record, can lag, and may miss requests, and they give no price before spending.

## Revisit triggers

- Higgsfield adds the charged cost to the status reply or the webhook. Record that figure instead of the estimate.
- The estimate endpoint is removed or changes shape.

## More information

- Higgsfield docs, checked 2026-11-08:
  - Billing and retention: the estimate endpoint, no charge for failed or moderated requests.
  - Request status: no cost field.
  - Kling 3.0 image to video: duration 3 to 15 s, `sound` on or off with on as the default.
  - Kling 2.6 Pro image to video: 5 or 10 s.
  - Usage and billing: `/models/usage` is not a billing record.
