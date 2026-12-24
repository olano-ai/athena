---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
supersedes: [ADR-0027]
related: [ADR-0006, ADR-0007, ADR-0008, ADR-0012, ADR-0013, ADR-0017, ADR-0020, ADR-0023, ADR-0028, ADR-0037, ADR-0044, ADR-0048]
---

# ADR-0047: Generation providers revised — OpenAI and Google Gemini direct, Higgsfield through its API and through MCP (supersedes ADR-0027)

> **Implementation:** ✅ Completed: OpenAI and Gemini images, Higgsfield video by API, each person's own Higgsfield account through MCP in the assistant (ADR-0074), and a connected plan as an explicit funding choice at Gate 1 and on a new post (the person confirms the spend, calls are capped, and a failure never switches accounts silently). The plan route uses the tools a connected account lists (read 2026-11-13): `generate_image` with `params` (model, prompt, aspect ratio, reference pictures imported with `media_import_url`), and `jobs_wait` for a picture that finishes later; a price check said 0.25 credits a picture. Switched off in `config/higgsfield_mcp.yaml` until the owner turns it on; the first real picture confirms the answer's shape (checked 2026-11-13; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0074](0074-higgsfield-mcp-for-each-persons-own-account.md) (2026-11-08).** The condition of Higgsfield's written confirmation and its feature flag are dropped: Athena acts as each person's own agent, so each person connects their own Higgsfield account through MCP in Settings and the assistant uses it, with every credit-spending call confirmed.

> **Amended by [ADR-0059](0059-free-tiers-first-and-provider-training-allowed.md) (2026-11-08).** Higgsfield's training opt-out is no longer required, and Google's free tier may be used first.

> **Amended by [ADR-0052](0052-lean-development-topology.md) (2026-11-07).** In development, the cut-out and upscaling models are deferred until Phase 2 needs them, then added as a media worker or a larger `backend`.

## Context and problem statement

ADR-0027 dropped the direct Google image integration on the assumption that Higgsfield's pay-as-you-go REST API offers Nano Banana Pro and the image utilities Athena needs (background removal, upscaling, outpaint and reframe). On 2026-11-07 we read Higgsfield's own help-centre and API documentation, and that assumption does not hold:

- The **Higgsfield API** is a separate product with its own US-dollar balance. Its catalogue lists 84 entries: 67 video and 17 image. The image entries are the SOUL family, Marketing Studio Image, Ads Studio, Grok Image 2.0, Recraft V4.1 (four variants), Qwen Image 3, Ideogram 4.0 and Z-Image Turbo. **Nano Banana, a standalone GPT Image model, and endpoints for upscaling, background removal or outpainting are not listed.**
- **Nano Banana Pro, upscaling, background removal and outpaint or reframe** are available through Higgsfield's website, **MCP** and **CLI**. Those connect to a person's own paid plan and **always spend plan credits**, with no API key, no idempotency keys and no webhooks. Their use falls under Higgsfield's Developer Terms: the account holder is responsible for what an agent generates.
- The API gives what a backend needs: an estimate endpoint, `Idempotency-Key`, signed webhooks, short output retention, failed and moderated requests not charged, and an account-level training opt-out.

The product owner has chosen to reach Nano Banana Pro through the **Google Gemini API directly**. Which providers does Athena use for generation, over which transports, and where do the utilities live?

## Decision drivers

- Nano Banana Pro is the model best suited to reference-heavy and product-in-scene work (ADR-0007), and Athena's agency-managed runs need it on a proper backend contract.
- Backend generation needs idempotency, estimates, webhooks and predictable retention. MCP and CLI are agent-oriented and credit-billed.
- Keep the number of generation vendors as low as the routing table allows, but not at the price of a missing capability.
- Utilities (cut-outs, upscaling) run on every supplied photo (ADR-0037) and every logo, so their per-call cost and availability matter.
- Client-connected accounts (ADR-0028) can only act through MCP for Higgsfield.

## Considered options

1. **Four transports behind one interface:** OpenAI API (GPT Image), Google Gemini API (Nano Banana Pro), Higgsfield API (catalogue image models and all video), Higgsfield MCP (connected accounts only). Utilities run in-house.
2. **Higgsfield API models only for reference-heavy work**, no Nano Banana in agency-managed routes (Marketing Studio Image, Qwen Image 3 edit, Grok Image 2.0, GPT Image edit as alternates).
3. **Higgsfield MCP on the agency's plan** as the managed transport for Nano Banana Pro and utilities.
4. **Keep ADR-0027 as written.**

## Decision outcome

**Chosen option 1**, because it gives Nano Banana Pro on a backend contract Athena holds, keeps Higgsfield where its API is strong (video, catalogue image models, estimates, webhooks), and makes the utilities independent of any one vendor's endpoints.

### Transports

`ImageProvider` and `VideoProvider` (ADR-0017) carry a transport; renderers (ADR-0012) target a model; the transport carries the rendered payload and the funding account's credentials.

| Transport | Used for | Funding |
|---|---|---|
| `openai_api` | GPT Image generation and edits | agency key, or a client's connected key (ADR-0028) |
| `gemini_api` (new) | Nano Banana Pro generation and edits | agency key, or a client's connected Google AI Studio key |
| `higgsfield_api` | Higgsfield catalogue image models (Marketing Studio Image, Qwen Image 3, Grok Image 2.0, Recraft V4.1, Z-Image Turbo, Ideogram 4.0, SOUL), Ads Studio (ADR-0048), and **all video** (ADR-0008) | the agency's API organisation, USD balance |
| `higgsfield_mcp` | a client's own Higgsfield plan: Nano Banana Pro, utilities, preset video (ADR-0048) | the client's plan credits |

### Routing (replaces ADR-0027's table; initial, validated in Phase 2 evals)

| Use case | Primary | Alternate |
|---|---|---|
| Exploration and drafts | GPT Image low or medium | Z-Image Turbo or Qwen Image 3 via the Higgsfield API |
| Reference-heavy composition (two or more references) and product-in-scene edits | **Nano Banana Pro (Gemini API)** | Marketing Studio Image (up to 16 references), Qwen Image 3 edit, GPT Image edit |
| Photorealistic lifestyle and people | Nano Banana Pro | GPT Image high |
| Integrated in-image text (`text_mode = in_image`, ADR-0013) | GPT Image high | Nano Banana Pro |
| Illustration and graphic styles | GPT Image | Recraft V4.1 (RGB palette controls) or another catalogue model per eval |
| Aspect-ratio reframe or outpaint of an approved plate | edit call on the provider that made the plate | the other of Gemini or GPT Image |
| Video drafts and finals | Higgsfield API video catalogue per `config/video_routing.yaml` (ADR-0008) | a second catalogue model for the motion style |
| QA fix retries | same route, patched spec | alternate on the second retry |

- Routing stays a pure function and receives the set of usable providers and funding sources for the run (ADR-0028). Unresolvable combinations are reported before Gate 1, never after spend.
- ADR-0007's cost ceilings carry over for agency-managed generation, now expressed in USD budgets (ADR-0044).
- **Critic rule (ADR-0006):** Nano Banana images are judged by a V-tier model that is not from Google; GPT Image outputs by one that is not from OpenAI; Higgsfield catalogue outputs by either.

### Utilities live in `worker-media`

- **Background removal and upscaling** run in-house as open-source models (a BiRefNet or rembg class cut-out model, a Real-ESRGAN class upscaler), chosen in a Phase 2 spike against 50 product photos. They are the primary for agency-managed runs, with no per-call cost. When a client's Higgsfield plan funds the run, Higgsfield's MCP utilities may be used instead.
- **Reframe and outpaint** are edit calls on the plate's provider (Gemini or OpenAI), followed by deterministic re-layout (ADR-0013).

### Higgsfield API operating rules (facts checked 2026-11-07)

- Credentials are a key id and secret sent as `Authorization: Key <id>:<secret>`, server-side only, stored in the deploy secrets (ADR-0046). One API organisation per environment, with separate keys for `dev` and `prod`.
- Every submission carries Athena's step **idempotency key** as `Idempotency-Key`. The **estimate endpoint** feeds the Gate 1 estimate and Quote (ADR-0036) for Higgsfield calls.
- Completion arrives by **webhook** (`hf_webhook` query parameter, HTTPS, answered within ten seconds, statuses `completed`, `failed`, `nsfw`) to `/v1/hooks/video/higgsfield`, treated as a hint as in ADR-0008, with the **reconciler** polling `/requests/{id}/status` as the fallback. Deliveries are not retried once the request's data has expired, so the reconciler stays mandatory.
- Outputs are downloaded to Spaces at once. Requests are sent with `Hf-Expires-After: 3600`, and after a confirmed download Athena calls `DELETE /requests/{id}`, so prompts and files do not linger at the vendor. Billing records remain with Higgsfield.
- The console's **model-training opt-out is switched on** for each organisation. It is off by default and has no API, so it is a checklist item in the environment runbook and in the Phase 0 exit criteria.
- `nsfw` maps to a `safety` blocker defect (ADR-0014). Failed and `nsfw` requests are not charged, so a `usage_event` is captured only on `completed`.
- Rate limits are concurrency-based: requests above the limit queue, a full queue returns `429` with `Retry-After`. Athena's per-provider token bucket (ADR-0002) is set from the limit shown in the console, below it.

### Consequences

- Good, because Nano Banana Pro returns on a direct contract, and the managed path has idempotency, estimates, webhooks and short retention.
- Good, because utilities stop depending on endpoints Higgsfield does not offer, and cost nothing per call.
- Good, because Higgsfield concentration shrinks: GPT Image and Gemini are independent alternates for every image route.
- Bad, because there are three generation contracts again (OpenAI, Google, Higgsfield) and one more renderer and transport to maintain.
- Bad, because open-source cut-out and upscale models need compute in `worker-media` and quality checks per product category.
- Bad, because Higgsfield's API catalogue differs from its website and can change without notice, so routes referencing catalogue models need the evals re-run when it does.
- Neutral, fal.ai is still not used. A client's Higgsfield plan remains the only way to reach Nano Banana through Higgsfield.

### Confirmation

- Router tests: every use case resolves for each combination of available providers (OpenAI only, Gemini only, Higgsfield only, any pair, all).
- Lint: Gemini image SDK calls only in `athena/tools/google_image/`; Higgsfield HTTP calls only in `athena/tools/higgsfield/`.
- Phase 2 eval slices: Nano Banana Pro vs Marketing Studio Image vs Qwen Image 3 edit on reference-heavy cases; open-source cut-out and upscale vs Higgsfield's MCP utilities on 50 product photos, acceptable on at least 90 %.
- Integration tests with recorded Higgsfield responses: webhook first, poll first, duplicate webhook, lost webhook, expired data, `429` with `Retry-After`, `nsfw` (ADR-0025).
- Environment runbook checklist: training opt-out on, retention header sent, keys per environment.

## Pros and cons of the options

### Four transports, utilities in-house (chosen)

- Good, because each capability sits on the contract that suits it.
- Bad, because the most integrations of the options considered.

### Higgsfield API models only for reference-heavy work

- Good, because two generation vendors and no Google image contract.
- Bad, because Nano Banana Pro is dropped from managed routes, and reference-heavy quality would rest on catalogue models not yet evaluated for this job.

### Higgsfield MCP on the agency's plan

- Good, because Nano Banana Pro and every utility sit behind one account.
- Bad, because it is billed in plan credits with no idempotency, webhooks or SLA, uses an agent-oriented interface for backend work, and ties managed runs to a consumer-style subscription.

### Keep ADR-0027

- Bad, because it routes to endpoints that the documentation does not list.

## Challenges to the brief

The brief named Google Nano Banana as a direct provider, ADR-0027 moved it behind Higgsfield, and this ADR moves it back to Google directly. The owner's request for "OpenAI plus Higgsfield MCP" stands for **client-connected** accounts (ADR-0028). For Athena's own runs Higgsfield is used through its API, which is the backend product.

## Revisit triggers

- Higgsfield's API adds Nano Banana or utility endpoints: re-run the evals and consider dropping the direct Gemini route.
- Google changes Gemini image terms or pricing by more than 30 %, or Nano Banana Pro is retired.
- Open-source cut-out quality falls below 90 % acceptable on a product category: use Higgsfield's MCP utilities on a funded account or add a hosted utility.
- Higgsfield price change above 30 %, or two consecutive months of reliability problems: re-evaluate video routing.

## More information

- Vendor facts checked **2026-11-07 against Higgsfield's own pages** (no longer secondary sources): [What is the Higgsfield API](https://higgsfield.ai/creator-hub/help-center/integrations/what-is-the-higgsfield-api), [What is Higgsfield MCP](https://higgsfield.ai/creator-hub/help-center/integrations/what-is-higgsfield-mcp), [How do I access Higgsfield via CLI](https://higgsfield.ai/creator-hub/help-center/integrations/how-do-i-access-higgsfield-via-cli), and the API documentation at [docs.higgsfield.ai](https://docs.higgsfield.ai/docs/llms.txt): model catalogue, webhooks, billing and retention, data retention, rate limits, authentication, file uploads and the training opt-out. Verify again before building; catalogue and prices change.
- Google Gemini image model IDs, pricing and data-use terms were **not re-checked on this date**. ADR-0007's note (2026-11-05, secondary sources) is the last check. Verify against Google's own documentation, including the no-training terms for the paid API tier, before building the transport.
