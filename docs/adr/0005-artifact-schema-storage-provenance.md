---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0001, ADR-0002, ADR-0004, ADR-0019, ADR-0020, ADR-0023]
---

# ADR-0005: Artifact schema, immutable versioning, provenance and storage layout

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0038](0038-multi-frame-formats.md) and [ADR-0046](0046-hosting-on-digitalocean.md) (2026-11-07).** `AssetSet` is a new artifact kind. Blobs live in DigitalOcean Spaces under the same per-tenant layout, with `s3://` URIs instead of `gs://`.

## Context and problem statement

ADR-0001 makes artifacts the backbone of Athena. We need to decide how they are identified, versioned, stored (structured data and binary blobs), linked (lineage), evolved (schema changes) and annotated with provenance.

## Decision drivers

- Immutability: what a gate approved must never change underneath it.
- Cheap lineage queries: "which assets descend from Concept X v2?", "what did this run cost?".
- Human edits are first-class versions.
- Binary assets (images, video, screenshots, crawl HTML) can be large; structured data is small.
- Schemas will evolve weekly in early phases.
- Tenant isolation (ADR-0019) and data deletion obligations (ADR-0023).

## Considered options

1. **Postgres for artifact metadata + JSONB bodies; content-addressed object storage for blobs; immutable versioned rows; lineage as an edge table.**
2. **Document store** (e.g. MongoDB/Firestore) for artifacts.
3. **Event sourcing** — artifacts as projections of an event log.
4. **Mutable rows with an audit table.**

## Decision outcome

**Chosen option 1.**

### Identity and versioning

- Every artifact has a **`lineage_id`** (stable logical identity, e.g. "Concept #3 of this plan") and a **`version`** (1, 2, 3…). The pair is unique. Each row also has its own `artifact_id` (UUIDv7, time-ordered).
- Rows are **insert-only**. There is no `UPDATE` of `body` or `provenance`; a DB trigger rejects it. A new version is a new row.
- Mutable *status* (e.g. `stale`, `superseded`, `deleted`) lives in a separate `artifact_status` table so the immutable body stays immutable.
- References between artifacts always pin an exact `artifact_id` (never "latest"). "Latest" is a view (`artifact_latest`) used only by the UI and the orchestrator when starting new work.

### Tables (simplified)

```sql
artifact(
  artifact_id uuid primary key,          -- UUIDv7
  tenant_id uuid not null,               -- RLS key (ADR-0019)
  workspace_id uuid not null, campaign_id uuid, run_id uuid,
  kind text not null,                    -- 'BrandKit', 'Concept', ...
  schema_version int not null,           -- per-kind schema version
  lineage_id uuid not null, version int not null,
  body jsonb not null,                   -- Pydantic model dump
  content_hash bytea not null,           -- sha256 of canonical JSON body
  producer text not null,                -- 'step:brand.extract' | 'human:<user_id>' | 'import'
  created_at timestamptz not null default now(),
  unique (lineage_id, version)
);
artifact_input(artifact_id uuid, input_artifact_id uuid, role text);   -- lineage edges
artifact_blob(artifact_id uuid, role text, blob_sha256 bytea);         -- blobs used by artifact
blob(sha256 bytea primary key, tenant_id uuid, mime text, bytes bigint,
     width int, height int, duration_ms int, storage_uri text, created_at timestamptz);
provenance(artifact_id uuid primary key, step text, step_run_id uuid,
     prompt_name text, prompt_version text, model_provider text, model_id text,
     model_params jsonb, renderer text, renderer_version text,
     cost_usd_micros bigint, input_tokens int, output_tokens int,
     duration_ms int, attempt int, tool_calls jsonb, seed bigint, extra jsonb);
artifact_status(artifact_id uuid, status text, reason text, at timestamptz, by text);
```

### Provenance (required on every artifact)

`step`, `step_run_id`, `prompt_name@prompt_version` (or `null` for deterministic steps), `model_provider/model_id/params`, `renderer@version` (for generated assets), input artifact ids (via `artifact_input`), `cost_usd_micros`, token counts, `duration_ms`, `attempt`, tool call summary, seed. Human-produced versions record `producer = human:<user_id>` and the edit diff in `extra`.

### Blobs

- Stored once, **content-addressed** by SHA-256, in object storage at
  `gs://athena-<env>-artifacts/t/<tenant_id>/blobs/sha256/<aa>/<bb>/<sha256>.<ext>`.
  Tenant prefixing (not global dedup) keeps deletion and isolation simple.
- Artifact bodies reference blobs with a `BlobRef {sha256, mime, bytes, width?, height?, duration_ms?}`; the API issues short-lived signed URLs, never public URLs.
- Provider-returned URLs (which expire) are downloaded immediately; we never store a third-party URL as the canonical location of an asset.
- Large *structured* payloads (e.g. raw DataForSEO responses, crawl HTML) are blobs, not JSONB, and are referenced from `Source` / `CrawlSnapshot` artifacts.

### Schema evolution

- Each artifact kind has an integer `schema_version`. Pydantic models are named per version in code (`BrandKitV1`, `BrandKitV2`) with an alias for the current one.
- **Upcasters** (`v1 → v2` pure functions) run on read; old rows are never rewritten. Upcasters are unit-tested with stored fixtures of every historical version.
- Breaking changes that cannot be upcast require a new artifact kind.

### Caching

- A step may reuse an existing output if `(step, input artifact_ids, prompt_version, model_id, renderer_version, params)` hashes to an existing step output's cache key. This is how re-runs after a downstream edit avoid paying for upstream steps again.

### Consequences

- Good, because lineage, cost roll-ups and "what changed between v2 and v3" are SQL queries.
- Good, because Postgres gives us transactions spanning artifact writes and state transitions (ADR-0002).
- Good, because immutable, pinned references make gate approvals trustworthy.
- Bad, because storage grows with every edit and retry; acceptable, with retention policies (ADR-0023) and blob lifecycle rules for rejected variants (e.g. delete rejected draft blobs after 90 days).
- Bad, because upcasters must be maintained for the life of the data.
- Neutral, JSONB bodies are not indexed by default; we add expression indexes only for queried fields.

### Confirmation

- DB trigger forbidding updates to `artifact.body` and `provenance`; migration test asserts it.
- Every Pydantic artifact model has a fixture per schema version and an upcaster test.
- `provenance` row is created in the same transaction as the artifact (FK + `NOT NULL` checks).

## Pros and cons of the options

### Postgres + object storage (chosen)

- Good, because transactional with orchestration state; mature; one system.
- Bad, because JSONB querying is less ergonomic than a document DB for deep queries — rarely needed here.

### Document store

- Good, because natural fit for nested documents.
- Bad, because a second database, weaker transactions with run state, and lineage joins are awkward.

### Event sourcing

- Good, because full history by construction.
- Bad, because projections, replays and event versioning are heavy machinery for a small team; immutable versioned artifacts give us most of the benefit.

### Mutable rows + audit table

- Good, because simplest queries for "current".
- Bad, because pinned references become impossible and approvals can be silently invalidated.

## Revisit triggers

- Artifact table > 100M rows or JSONB bodies routinely > 1 MB — partition by `tenant_id`/time or move more payload to blobs.
