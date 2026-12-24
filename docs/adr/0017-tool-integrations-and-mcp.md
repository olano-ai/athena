---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0003, ADR-0007, ADR-0008, ADR-0009, ADR-0010, ADR-0020, ADR-0023, ADR-0027]
---

# ADR-0017: Tool integrations — one Python library per provider, exposed as MCP servers

> **Implementation:** ✅ Completed: provider libraries in `tools/` and five read-only MCP servers on the official SDK: `athena-web` (web search and page reading), `athena-image` and `athena-video` (models and a request's price, never a spend), `athena-ads` (Meta's Ad Library, off without its key, ad text quoted as untrusted) and `athena-seo` (DataForSEO search demand, Google Singapore results and Google Trends; each call passes the agency's monthly cap and is metered at the cost DataForSEO states). By design, the research loop does not go through MCP because it is a fixed sequence of searches with no model choosing tools (checked 2026-11-12; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0047](0047-generation-providers-revised.md) (2026-11-07).** `ImageProvider` and `VideoProvider` transports are `openai_api`, `gemini_api`, `higgsfield_api` and `higgsfield_mcp`. The planned `athena-image` MCP server covers OpenAI, Google and Higgsfield.

> **Amended by [ADR-0043](0043-scheduling-and-publishing.md) (2026-11-07).** A `Publisher` interface with `manual_export`, `scheduler_csv` and `meta_graph` adapters joins the interface list.

> **Correction (2026-11-07).** The planned `athena-image` server covers OpenAI direct and Higgsfield (including Nano Banana) per [ADR-0027](0027-generation-providers-openai-and-higgsfield.md), not Gemini direct.

> **Amended by [ADR-0027](0027-generation-providers-openai-and-higgsfield.md) (2026-11-07).** Higgsfield MCP is used as a *transport* inside the Higgsfield provider library for user-connected accounts. That is the only way to act on a user's Higgsfield plan.

## Context and problem statement

Athena integrates DataForSEO, a crawler (Crawl4AI/Firecrawl), ad libraries, web/news search, Gemini image, OpenAI image and Higgsfield. The brief asks for these to be **MCP servers** so they are reusable from other agent runtimes (e.g. Claude Code, a future chat entry point, agency-side agents). But most calls in our pipeline are made by deterministic code (renderers → image provider, collection plan → DataForSEO), not by an LLM choosing tools. How should integrations be packaged?

## Decision drivers

- Reuse from other agent runtimes (MCP).
- Deterministic pipeline code should not pay protocol/network overhead or lose type safety.
- One place for retries, rate limits, caching, metering and secrets per provider.
- Testability with recorded responses (ADR-0025).

## Considered options

1. **Library-first: a typed Python client per provider in `athena/tools/`; thin MCP server adapters in `athena/mcp/` generated from the same functions. Pipeline code calls libraries in-process; LLM tool loops and external runtimes use MCP.**
2. MCP-only: every call, including deterministic ones, goes through MCP servers.
3. Libraries only, no MCP.

## Decision outcome

**Chosen option 1.**

- **`athena/tools/<provider>/`**: typed client (Pydantic request/response models), built on a shared `ProviderClient` base that provides: auth from Secret Manager, timeouts, retry/backoff, per-provider rate limiting (shared token bucket, ADR-0002), response caching (keyed by normalised request, TTL per endpoint), **metering hook** (ADR-0020), tracing (ADR-0021) and recorded-fixture mode for tests.
- **Interfaces over vendors** where we expect swaps: `Crawler`, `SearchProvider`, `AdLibrary`, `ImageProvider`, `VideoProvider`, `KeywordData`. Vendor clients implement them.
- **`athena/mcp/<server>.py`**: MCP servers built with the official MCP Python SDK, exposing curated tools (not every endpoint) with descriptions written for LLMs and JSON schemas derived from the same Pydantic models. Planned servers: `athena-seo` (DataForSEO Labs/SERP/Trends/Business Data), `athena-web` (search, news, fetch via sandboxed crawler), `athena-adlib` (ad libraries), `athena-image` (Gemini + OpenAI image generation/edit via renderers), `athena-video` (Higgsfield submit/status), and later `athena-artifacts` (read-only artifact access for a chat entry point).
- **Who uses what:** deterministic steps → libraries in-process. The research loop (ADR-0010) → MCP client over an in-process transport, so its tool surface is exactly what an external runtime would see. External agent runtimes → MCP over Streamable HTTP with tenant-scoped OAuth/API keys, and **every spend-capable MCP tool requires a credit reservation id** (ADR-0020).
- MCP tool outputs that contain third-party content are marked as untrusted data (ADR-0023).

### Consequences

- Good, because deterministic code stays fast and typed, while the tools remain reusable via MCP.
- Good, because metering, caching and rate limiting are implemented once, below both faces.
- Good, because the research loop exercises the same MCP surface external users get, keeping it honest.
- Bad, because two faces per provider to keep in sync; mitigated by generating MCP tool schemas from the library's Pydantic models and contract tests.
- Bad, because exposing spend-capable tools (image/video) externally needs careful authorisation; deferred until the agency API phase.

### Confirmation

- CI check: every MCP tool maps to a library function; schemas are generated, not hand-written.
- Lint: provider HTTP calls only inside `athena/tools/`.
- Contract tests run each MCP server against recorded fixtures.

## Pros and cons of the options

### Library-first with MCP adapters (chosen)

- Good, because best of both: type-safe internals, portable tools.
- Bad, because the adapter layer is extra code.

### MCP-only

- Good, because one integration surface.
- Bad, because adds serialisation/process boundaries and weaker typing to every deterministic call, complicates transactions and idempotency, and makes local testing heavier — for no reuse benefit on those paths.

### Libraries only

- Good, because simplest.
- Bad, because loses the reuse goal from the brief.

## Challenges to the brief

The brief says "tools as MCP servers". This ADR keeps that goal — every integration *is* available as an MCP server — but makes the in-process library the primary implementation, and only LLM-driven tool use goes through MCP inside Athena. Reason: most of our calls are not tool choices by a model, and routing them through MCP would add overhead and lose type safety without any reuse benefit.

## Revisit triggers

- We adopt an agent runtime for in-pipeline steps that can only consume MCP.
- External MCP usage becomes a meaningful revenue line — split MCP servers into separately deployed services.
