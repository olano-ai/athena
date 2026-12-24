---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: [content planner]
informed: []
supersedes: []
related: [ADR-0006, ADR-0020, ADR-0023, ADR-0028, ADR-0044, ADR-0047, ADR-0053, ADR-0057, ADR-0058, ADR-0061]
---

# ADR-0059: Free tiers first, and providers may train on what we send them

> **Implementation:** ✅ Done: a free-tier Gemini credential and model metered at US$0, first on T3 with paid fallbacks; each client's switch keeps its steps, API calls and assistant turns off free tiers and providers that train on inputs (the ChatGPT plan counts as one), and off Parallel search and Higgsfield video, whose terms allow training; the subprocessors list with every provider's terms read (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0077](0077-no-provider-training-control.md) (2026-11-09).** The per-client `provider_training` switch, the `trains_on_inputs` flag and the guards built on them are removed: Athena cannot see what a connected account does with its inputs, so it promises nothing. Free tiers first, US$0 metering and fall-through on rate limits stay.

## Context and problem statement

ADR-0023 allows only provider terms under which inputs and outputs are **not** used for training, and ADR-0047 makes Higgsfield's training opt-out a runbook item. That rules out free tiers. Google's Gemini API free tier, for example, may use what it receives to improve Google's products. The content planner's competitor analysis (ADR-0061) runs a video-and-audio model over every scraped post, which is cheap on a free tier and adds up on a paid one. The owner decided on 2026-11-08 that free tiers come first and that providers which train on our data are acceptable. This ADR records that decision and what still holds.

## Decision drivers

- Analysis volume (every competitor post, every top reel) should cost as close to nothing as possible while Athena is an internal tool in development.
- Gemini's free tier reads video and audio natively, which the analysis needs.
- A free tier's rate limit must not stop a run: paid models are the fallback.
- Some clients may later forbid training on their material; that must be possible per client without reworking routing.

## Considered options

1. **Free tiers first, training allowed by default, with a per-client switch to forbid it.**
2. Keep ADR-0023's no-training rule and pay for every call.
3. Free tiers only for public competitor material, never for client material.

## Decision outcome

**Chosen option 1.**

- **Training is allowed.** ADR-0023's "not used for training" requirement and ADR-0006's matching decision driver no longer apply. Higgsfield's training opt-out (ADR-0047) is no longer required. `docs/compliance/subprocessors.md`, when it exists, records for each provider whether it trains on inputs.
- **Free tiers first.** This generalises what ADR-0057 decided for web search (Parallel's free server first, the paid key as the fallback) to every provider. A free-tier account is its own provider credential in Settings, Models (ADR-0053), for example `google_ai_free` beside `google_ai`. Any task row can put a free-tier model first with paid fallbacks. The defaults put the free tier first for the analysis tasks: social post analysis and reel breakdowns (ADR-0061), and the V tier. T1 and T2 stay quality-first on paid models unless staff choose otherwise.
- **Rate limits fall through.** A free tier's 429 or quota error is a `ProviderFault`, so the gateway moves to the next model in the route as it already does (ADR-0006). Free calls are still metered (ADR-0020): units are recorded at US$0 under the free-tier provider, so spend reports show how much ran free.
- **Per-client switch.** Each client workspace has `provider_training: allowed | forbidden`, defaulting to `allowed`. When it is `forbidden`, routing skips free-tier models and any provider recorded as training on inputs for that client's calls. Public competitor material (ADR-0061) is not the client's, so it may always use the free tier.
- **Unchanged.** Credentials and secrets never go into prompts (ADR-0028). Web content is still untrusted input (ADR-0023). Photos of people still need the consent recorded under ADR-0024. Cross-border transfer disclosures (PDPA) still apply.

### Consequences

- Good, because analysis of competitor posts and reels costs nothing until a free quota runs out.
- Good, because the fallback is already how the gateway works; nothing new can stop a run.
- Bad, because client briefs, photos and drafts sent to a free tier may be used to train the provider's models and may be read by the provider's reviewers. The agency accepts this for its clients unless a client's switch says `forbidden`.
- Bad, because free tiers change their quotas and terms without notice; a quota cut moves work to paid models and shows up as spend.
- Neutral, the agency's client agreements should say that AI providers may process and learn from campaign material.

### Confirmation

- A test: with `provider_training: forbidden`, the route for that client contains no free-tier or training provider.
- Spend reports show free-tier units at US$0 per provider.
- The subprocessors list names which providers train on inputs.

## Pros and cons of the options

### Free tiers first, training allowed, per-client switch (chosen)

- Good, because it is cheapest and still gives a way to honour a client who objects.
- Bad, because the default exposes client material to training.

### Keep the no-training rule

- Good, because client material stays out of training.
- Bad, because every analysis call is paid, which works against the agency's content workflow.

### Free tiers only for public material

- Good, because client material stays protected.
- Bad, because it needs two routes for every task and the owner chose not to require it.

## Challenges to the brief

The brief and ADR-0023 asked for no-training terms. This ADR reverses that on the owner's decision. The consequences are written out above so that a client who asks can be told plainly.

## Revisit triggers

- A client or a client contract forbids training on their material (use the switch, and reconsider the default if it becomes common).
- `athena-prod` serves clients who expect enterprise data terms.
- A free tier's quota or terms change so that runs routinely fall back to paid models.
- A regulator or PDPA guidance treats training use as a transfer that needs consent.

## More information

- Google Gemini API terms distinguish unpaid services (content may be used to improve products, and human reviewers may read it) from paid services. Checked from memory of the terms on 2026-11-08; verify against ai.google.dev before relying on a specific clause.
- Amends ADR-0006, ADR-0023 and ADR-0047.
