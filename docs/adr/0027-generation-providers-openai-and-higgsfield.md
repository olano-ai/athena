---
status: Superseded by ADR-0047
date: 2026-11-07
deciders: [cchacons]
supersedes: [ADR-0007]
related: [ADR-0008, ADR-0012, ADR-0013, ADR-0014, ADR-0017, ADR-0020, ADR-0028]
---

# ADR-0027: Generation providers — OpenAI direct plus Higgsfield; Nano Banana via Higgsfield; no fal.ai for now

> **Implementation:** ➖ Superseded (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Superseded by [ADR-0047](0047-generation-providers-revised.md) (2026-11-07).** Higgsfield's own API documentation lists no Nano Banana model and no upscale, background-removal or outpaint endpoints; those exist only through its website, MCP and CLI on plan credits. Nano Banana Pro is reached through the Google Gemini API directly, Higgsfield is used through its API for catalogue image models and all video, and the utilities run in `worker-media`.

## Context and problem statement

ADR-0007 routed images between two direct integrations: Google Nano Banana (Gemini image models) and OpenAI GPT Image. ADR-0008 put video on Higgsfield and named fal.ai as the planned second video adapter. Since then:

- **Higgsfield** offers Nano Banana Pro alongside its own and third-party image and video models. It also offers image utilities we need anyway: upscaling, background removal, outpainting and video reframing. These are available through its pay-as-you-go REST API and through a hosted **MCP server** that signs in to a Higgsfield account with OAuth.
- The product owner wants users to be able to **connect their own OpenAI and Higgsfield accounts** (ADR-0028).
- fal.ai was evaluated as a media gateway and declined for now: it would be another processor of client assets and an extra vendor, with no capability we cannot get from OpenAI plus Higgsfield.

Which providers does Athena integrate for image and video generation, and how?

## Decision drivers

- Fewest integrations, contracts and data processors that still cover our routing needs (ADR-0007's use-case table).
- Support both Athena-managed accounts and user-connected accounts (ADR-0028) through one provider interface.
- Keep Nano Banana's strength in reference-heavy composition without a separate Google image contract.
- Keep model quirks in renderers (ADR-0012) regardless of which account or transport is used.

## Considered options

1. **OpenAI (direct) for GPT Image + Higgsfield for everything else (Nano Banana Pro, Higgsfield-native models, video, utilities).** No direct Google image integration. No fal.ai.
2. Keep ADR-0007 as is (direct Google + direct OpenAI) and add Higgsfield only for video.
3. Higgsfield only, including GPT Image if it is offered there.
4. Add fal.ai as a media gateway or second adapter.

## Decision outcome

**Chosen option 1.**

### Providers

| Provider | Reached via | Used for |
|---|---|---|
| **OpenAI** | OpenAI API (Images API or the Responses image tool), direct | GPT Image: in-image text, illustration/graphic styles, alternate for photorealism and edits |
| **Higgsfield** | Higgsfield **REST API** for Athena-managed accounts; Higgsfield **MCP** for user-connected accounts (ADR-0028) | Nano Banana Pro (reference-heavy composition, product-in-scene), Higgsfield-native image models, all video (ADR-0008), utilities: upscale, background removal, outpaint/reframe |

- Google remains an **LLM** provider for text and vision steps (ADR-0006). Only the direct *image-generation* integration is dropped.
- **fal.ai is not used.** ADR-0008's "second video adapter (fal.ai)" is withdrawn. The `VideoProvider` interface stays, so a second adapter can still be added later by a new ADR.

### Routing (replaces ADR-0007's table; initial, to be validated in Phase 2 evals)

| Use case | Primary | Alternate |
|---|---|---|
| Exploration / drafts | cheapest acceptable model in config (GPT Image low/medium quality, or a fast Higgsfield image model) | the other |
| Reference-heavy composition (≥ 2 references) | Nano Banana Pro via Higgsfield | GPT Image edit with references |
| Product-in-scene edits | Nano Banana Pro via Higgsfield | GPT Image edit |
| Photorealistic lifestyle / people | Nano Banana Pro via Higgsfield | GPT Image high |
| Integrated in-image text (`text_mode = in_image`, ADR-0013) | GPT Image high | Nano Banana Pro via Higgsfield |
| Illustration / graphic styles | GPT Image | Higgsfield image model per eval |
| Aspect-ratio reframe / outpaint of an approved plate | Higgsfield outpaint/reframe | same provider that made the plate |
| Background removal, upscaling (logos, products, finals) | Higgsfield utilities | local open-source fallback (e.g. background removal in `worker-media`) |
| QA fix retries | same route, patched spec | switch to the alternate on the 2nd retry |

- Routing stays a pure function. It now also receives the **providers available for this run** (ADR-0028): if a user has connected only OpenAI and has opted out of Athena-managed accounts, Higgsfield routes are unavailable and the alternate is used, or the item is flagged at Gate 1 before any spend.
- Exact model IDs, quality settings and which models Higgsfield exposes (e.g. whether a fast Nano Banana tier is available) live in `config/image_routing.yaml`. They are verified in the Phase 2 spike.
- **Cost ceilings from ADR-0007 carry over unchanged** for Athena-managed generation. For connected accounts, ADR-0028 defines how estimates and caps are shown instead.

### Transports behind one interface

- `ImageProvider` and `VideoProvider` (ADR-0017) gain a **transport** dimension: `openai_api`, `higgsfield_rest`, `higgsfield_mcp`. Renderers (ADR-0012) target a *model* (`render_gpt_image`, `render_nano_banana`, `render_higgsfield_<model>`). The transport only carries the rendered payload and the credentials of the funding account.
- MCP-transport jobs are tracked by polling through the existing reconciler (ADR-0008); webhooks are used only where the REST API provides them.

### Consequences

- Good, because two generation vendors instead of three, with Nano Banana kept.
- Good, because Higgsfield's utilities cover background removal, upscaling and reframing, which ADR-0009 and ADR-0013 needed anyway.
- Good, because the same interface serves Athena-managed and user-connected accounts.
- Bad, because more of our image quality depends on one aggregator (Higgsfield): its pricing, its model catalogue, its uptime. GPT Image direct is the guaranteed alternate for every image route.
- Bad, because Nano Banana through an aggregator may lag Google's newest features and adds a margin; we accept this for one fewer contract.
- Neutral, two Higgsfield transports (REST and MCP) to maintain behind one adapter.

### Confirmation

- Router tests: every use case resolves for each combination of available providers (OpenAI only, Higgsfield only, both); unresolvable combinations are reported before Gate 1, never after spend.
- Phase 2 eval slices per use case, including Nano Banana via Higgsfield vs GPT Image.
- Lint: no direct Google image-generation SDK calls in `athena/tools/`.

## Pros and cons of the options

### OpenAI direct + Higgsfield (chosen)

- Good, because it covers every routing row with two vendors and supports connected accounts on both.
- Bad, because of the aggregator concentration described above.

### Keep ADR-0007 (direct Google + direct OpenAI) plus Higgsfield video

- Good, because direct Google access gives the newest Nano Banana features first.
- Bad, because a third generation contract and integration, and users would need a third account to connect.

### Higgsfield only

- Good, because one vendor.
- Bad, because there is no independent fallback, and OpenAI was explicitly requested for connected accounts.

### fal.ai gateway or second adapter

- Good, because the broadest catalogue, LoRA training and mature developer tooling.
- Bad, because another processor of client assets and another bill, with no capability we need that OpenAI plus Higgsfield lack today. Declined for now by the product owner.

## Challenges to the brief

- The brief and ADR-0007 named "Google Nano Banana" as a direct provider. We keep the model but reach it through Higgsfield.
- The product owner asked for "OpenAI + Higgsfield MCP". This ADR uses Higgsfield **MCP for user-connected accounts** but the Higgsfield **REST API for Athena's own account**. The REST API is pay-as-you-go, is billed separately from consumer plans and is built for backend use. MCP is the only way to act on a user's own Higgsfield plan. Both sit behind one adapter, so the transport can be changed by config.

## Revisit triggers

- Higgsfield drops Nano Banana Pro, changes its price by more than 30 %, or two consecutive months of reliability problems: re-add a direct Google image integration.
- Phase 2 evals show Nano Banana via Higgsfield is clearly worse than direct (latency, failures, missing parameters).
- A need for per-client fine-tuned models (LoRA): reconsider fal.ai or similar in a new ADR.

## More information

- Vendor facts checked 2026-11-07 via secondary sources only (official pages could not be fetched from this environment): Higgsfield's hosted MCP server at `mcp.higgsfield.ai/mcp` signs in with OAuth, needs a paid Higgsfield plan and spends that plan's credits; it covers image and video generation across 30+ models (including Nano Banana Pro), upscaling, background removal and outpainting/reframing. Higgsfield's terms treat MCP use as developer access, with the account holder responsible for what is generated. Verify against Higgsfield's official docs and terms before building.
