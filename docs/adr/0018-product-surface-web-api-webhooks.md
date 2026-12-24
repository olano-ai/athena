---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0004, ADR-0016, ADR-0017, ADR-0019, ADR-0020, ADR-0022, ADR-0032, ADR-0035]
---

# ADR-0018: Product surface — Next.js review-board app, core API, public API and webhooks

> **Implementation:** ✅ Completed: web app and core API; outbound webhooks per client (signed thin payloads, 24 hours of retries, delivery log, replay and test send) and a read-only public API under `/api/v1` (not `/v1`, for the same reason; the event `budget.low` replaces `credits.low`, since there are no credits) with scoped, hashed, rotatable API keys, both switched off until an admin turns them on in Settings (ADR-0032). Each key's rate limit, and the client link's, is a sliding minute held in Postgres (migration 0042), so every container shares one count. Write endpoints, with the Idempotency-Key handling they need, are deferred with the rest of the public API by ADR-0032 for the internal tool; the owner confirmed on 2026-11-09 that the public API stays read-only until an outside integration needs a write (checked 2026-11-09; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0049](0049-web-ui-stack.md) (2026-11-07).** The web app is Next.js and React with shadcn/ui, TanStack Query and Table, dnd-kit and react-hook-form. It reaches the API only through `packages/api-client`, and server components are limited to the shell, sign-in check and the client link's first paint.

> **Amended by [ADR-0043](0043-scheduling-and-publishing.md) and [ADR-0044](0044-operations-console-budgets-and-cost-tracking.md) (2026-11-07).** Publishing starts in Phase 3 with file exports and reaches the Meta Graph API in Phase 4, through `ScheduledPost`. A staff operations console (clients, schedule, spend, settings) is part of the web app and uses the same internal API.

> **Amended by [ADR-0032](0032-internal-agency-tool-scope.md) and [ADR-0035](0035-ai-assistant.md) (2026-11-07).** The public `/v1` API, webhooks and external MCP access are deferred (internal tool). The AI assistant ships at launch as a client of the internal API.

## Context and problem statement

Users reach Athena through a web app (onboarding, campaign brief, review boards for the gates, asset library, billing). Agencies want the same pipeline as an API with webhooks to integrate into their tools. A chat entry point may come later. We need to decide the shape of the API layer(s), who owns business logic and DB access, how the public API and webhooks work, and how export/publishing works.

## Decision drivers

- One owner of domain logic and the database (avoid logic split across TS and Python).
- The public API should be the same API the web app uses (dogfooding), not a second implementation.
- Long-running work is asynchronous; clients need push notifications.
- Simple first version of export; channel publishing later.

## Considered options

1. **Python FastAPI "core API" owns all domain logic and DB access; Next.js is UI + thin BFF using a generated client; public API = versioned subset of the core API; signed webhooks.**
2. Next.js API routes own the domain (TS + ORM); Python only for workers.
3. GraphQL gateway in front of services.

## Decision outcome

**Chosen option 1.**

### Components

- **Core API** (`services/core`, FastAPI): REST/JSON, OpenAPI 3.1 generated from Pydantic models (ADR-0004). Owns migrations (Alembic), all reads/writes, orchestration triggers, signed blob URLs.
- **Web app** (`apps/web`, Next.js App Router, React, Tailwind + a component library such as shadcn/ui): server components call the core API with the user's session token via a generated TS client; no direct DB access. Live progress via **Server-Sent Events** from the core API (`/v1/runs/{id}/events`, fed by `run_event` + Postgres LISTEN/NOTIFY).
- **Public API**: the same core API under `/v1`, exposed to agency API keys (ADR-0019). Endpoints: create brief/run, get run state, list/get artifacts (concepts, assets, QA reports), submit gate decisions, request edits/variants, create exports. Idempotency-Key header on all POSTs. Cursor pagination. Rate limits per key.
- **Webhooks**: per workspace endpoints with event filters. Events: `run.state_changed`, `gate.awaiting_decision`, `asset.ready`, `asset.needs_attention`, `export.ready`, `credits.low`. Payloads are thin (ids + state; fetch details via API), signed with HMAC-SHA256 (`Athena-Signature: t=…,v1=…`), retried with exponential backoff for 24 h, with a delivery log and manual replay in the UI.

### Export and channels

- **Phase 3**: `ExportPackage` artifact = ZIP of selected assets in all derived aspect ratios + layered manifests + a copy sheet (CSV/JSON: headline, primary text, CTA per placement) + a provenance sheet. Direct download and webhook.
- **Later** (ADR-0026 phase): push to Meta (Marketing API: upload creatives as drafts) and Google Ads (asset upload), never auto-launch campaigns. Separate ADR when started.

### Chat entry point (later)

A chat panel will translate natural language into **the same structured API actions** (create brief, edit concept field, request change) with confirmation before spend. It is a client of the API, not a new pipeline.

### Consequences

- Good, because one implementation of business rules; the public API is exercised by our own UI daily.
- Good, because the web app stays thin and replaceable.
- Bad, because UI features that need new data require Python API changes first (cross-language coordination).
- Bad, because SSE requires care behind load balancers (timeouts, reconnection with `Last-Event-ID`).

### Confirmation

- CI fails if the generated TS client is stale.
- Lint/arch test: `apps/web` has no DB driver dependency.
- Webhook signer has a published verification snippet and test vectors.

## Pros and cons of the options

### FastAPI core + Next.js UI (chosen)

- Good, because single domain owner aligned with the pipeline language.
- Bad, because two deployables for the product surface.

### Next.js owns the domain

- Good, because full-stack TS for product features.
- Bad, because domain logic split across languages (pipeline in Python), two ORMs, two migration systems.

### GraphQL gateway

- Good, because flexible client queries.
- Bad, because extra layer and complexity for a small API; REST + OpenAPI is better for agencies' integrations and webhooks.

## Revisit triggers

- UI iteration speed is consistently blocked on API changes — consider a TS BFF with its own read models.
