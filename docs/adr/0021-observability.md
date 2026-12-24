---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0002, ADR-0005, ADR-0006, ADR-0011, ADR-0020]
---

# ADR-0021: Observability — OpenTelemetry + LLM tracing, provenance as the durable record

> **Implementation:** ⏸ Postponed by the owner (2026-11-08): no traces are stored for now; the OpenTelemetry export is built and off; JSON logs, request ids and health view built; no Sentry or Langfuse (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0051](0051-hosting-on-digitalocean-app-platform.md) (2026-11-07).** App Platform's logs, deploy history and alerts cover deploys, crashes and restarts. OpenTelemetry from the code still goes to Grafana Cloud.

> **Amended by [ADR-0046](0046-hosting-on-digitalocean.md) (2026-11-07).** OpenTelemetry exports to Grafana Cloud instead of Cloud Trace. Langfuse self-hosting is deferred; LLM calls are inspected through OTel traces and provenance during the development stage.

## Context and problem statement

We need to debug failed and slow runs, inspect LLM inputs/outputs, watch provider health and costs, and track product quality signals. Some of this overlaps with provenance (ADR-0005). What do we instrument, with which tools, and what is the system of record?

## Decision drivers

- Fast root-cause of a failed step: inputs, prompt, model response, validation errors.
- Cost and latency visibility per step/provider.
- Don't duplicate provenance; don't leak customer data into too many vendors.
- Small team: managed tools, minimal ops.

## Considered options

1. **OpenTelemetry traces/metrics/logs across API and workers; an LLM-tracing tool (Langfuse) for prompt/response inspection; Sentry for errors; provenance + `run_event` in Postgres remain the durable record.**
2. Only logs + provenance.
3. A single all-in-one APM vendor for everything including LLM traces.

## Decision outcome

**Chosen option 1.**

- **System of record**: `provenance`, `step_run`, `run_event`, `usage_event` in Postgres. These are permanent (subject to retention, ADR-0023). Traces are for debugging and are short-lived (30 days).
- **OpenTelemetry** SDK in core API and workers; one trace per step execution, with `run_id`, `step_run_id`, `tenant_id` (as hashed attribute), `artifact_ids` as attributes; spans for provider calls. Exported to Google Cloud Trace/Monitoring/Logging (ADR-0022) — no extra vendor.
- **Langfuse** (self-hosted on our infrastructure in the same region, to keep prompts and customer content in our boundary) for LLM call traces: rendered prompt, response, token/cost, validation outcome, linked by `step_run_id`. Also used to browse eval runs (ADR-0011).
- **Sentry** for exceptions in web and core (PII scrubbing on).
- **Structured JSON logs** with the same correlation ids; no raw customer content in logs.
- **Key dashboards/alerts**: step failure rate by step and provider; queue latency; stuck step_runs; provider error rates/circuit breaker state; cost per run vs estimate; QA pass rates; gate decision rates; webhook delivery failures.

### Consequences

- Good, because any artifact can be traced from provenance to the exact LLM exchange (while traces are retained) and to permanent metadata afterwards.
- Good, because self-hosting Langfuse keeps prompts/responses in our region and boundary.
- Bad, because operating Langfuse (it needs Postgres + ClickHouse + object storage) adds ops load; acceptable, and switchable to its managed offering if a DPA covers it.

### Confirmation

- Every `step_run` row has a trace id; sampled audits that trace links resolve.
- Log linter forbids logging artifact bodies.

## Pros and cons of the options

### OTel + Langfuse + Sentry (chosen)

- Good, because standard instrumentation, best-fit LLM tooling, minimal vendors.
- Bad, because three tools.

### Logs + provenance only

- Good, because simplest.
- Bad, because slow debugging of LLM behaviour and latency.

### All-in-one APM

- Good, because one pane.
- Bad, because LLM payloads (customer content) would sit with another vendor; cost at volume.

## Revisit triggers

- Langfuse ops burden > 1 day/month — move to managed or alternative.
