---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0002, ADR-0005, ADR-0018]
---

# ADR-0004: Python pipeline + TypeScript web; Pydantic is the schema source of truth

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0049](0049-web-ui-stack.md) (2026-11-07).** The generated TypeScript client and Zod schemas are packaged with TanStack Query hooks in `packages/api-client`, shared by the web app and a future native app.

## Context and problem statement

The product surface is a Next.js web app (brief, ADR-0018), which is TypeScript. The pipeline does crawling, DOM style extraction, image analysis (palette extraction, colour distance, OCR), video post-processing, LLM calls and provider integrations. Do we write the pipeline in TypeScript (one language) or Python (split), and how do schemas stay consistent across the boundary?

## Decision drivers

- Quality of libraries for the pipeline's actual work: image/colour science, OCR, video, crawling, evals.
- Every artifact schema must be identical on both sides of the API.
- Small team: minimise context switching and duplicated logic.
- Provider SDK coverage (Anthropic, OpenAI, Google GenAI, MCP, DataForSEO).

## Considered options

1. **Python for pipeline and core API; TypeScript for the web app only.** Pydantic is the source of truth; TS types and Zod schemas are generated.
2. **TypeScript everywhere** (Next.js + Node workers), Zod as source of truth.
3. **Python everywhere**, including the UI (e.g. a Python web framework).

## Decision outcome

**Chosen option 1.**

- **Python 3.12+** for `services/core` (FastAPI core API, orchestration, steps, tools, MCP adapters, evals). Tooling: `uv`, `ruff`, `pyright` (strict in `schemas/`), `pytest`.
- **TypeScript** for `apps/web` (Next.js). The web app never touches the database; it calls the core API (ADR-0018).
- **Pydantic v2 models in `athena/schemas/` are canonical** for every artifact, API request/response and webhook payload.
- **Code generation:** CI exports JSON Schema from Pydantic (`model_json_schema`, plus the FastAPI OpenAPI document) and generates `packages/schemas-ts` (TypeScript types and Zod validators) and the typed API client. Generated files are committed and a CI check fails if they are stale.
- Schema rules that keep generation lossless: no `Any`; discriminated unions via a literal `kind` field; enums as string literals; constrained strings (`max_length`, `pattern`) rather than custom validators where the constraint must be visible to TS; custom semantic validators allowed but treated as server-only.
- The same JSON Schemas are passed to LLM providers for structured output (ADR-0006), so the schema an LLM is asked to fill is exactly the schema we validate.

### Consequences

- Good, because Python has the strongest ecosystem for what the pipeline does: Pillow/OpenCV/scikit-image (CIEDE2000 colour distance, k-means palettes), PaddleOCR/Tesseract, ffmpeg bindings, Playwright and Crawl4AI, Procrastinate, and mature eval tooling.
- Good, because one schema source avoids drift; LLM output schemas, DB payloads and UI types are the same thing.
- Good, because the web app stays a thin, replaceable client.
- Bad, because two languages, two toolchains, two CI lanes.
- Bad, because the codegen step is a moving part; schema changes need a regenerate-and-commit cycle.
- Neutral, server-only semantic validation means the UI can submit something the API rejects; the API returns structured errors the UI renders.

### Confirmation

- CI job `schemas:check` regenerates TS/Zod and fails on diff.
- Contract tests in the web app validate fixture API responses with the generated Zod schemas (ADR-0025).

## Pros and cons of the options

### Python pipeline + TS web (chosen)

- Good, because each half uses its best ecosystem.
- Bad, because of the language split.

### TypeScript everywhere

- Good, because one language, Zod everywhere, pg-boss/Graphile Worker available, good AI SDKs (Vercel AI SDK, Mastra).
- Bad, because colour science, OCR, image analysis and video tooling in Node are thinner or require shelling out to Python/native binaries anyway — we would end up with a Python sidecar regardless.
- Bad, because most crawling/brand-extraction and eval tooling we want is Python-first.

### Python everywhere

- Good, because one language.
- Bad, because the review-board UX (drag-and-drop, side-by-side variant comparison, inline editing, image annotation) is far better served by React/Next.js.

## Revisit triggers

- If the Python surface shrinks to "LLM calls + provider HTTP" (e.g. image analysis moves to provider-side features), reconsider consolidating on TypeScript.
