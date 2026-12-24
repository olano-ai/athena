---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0002, ADR-0004, ADR-0011, ADR-0012, ADR-0017]
---

# ADR-0025: Testing strategy — contracts, record/replay, renderer snapshots, evals

> **Implementation:** ✅ Completed: unit, API and renderer tests in CI; record/replay cassettes for Higgsfield and for model calls (a request with no recording fails and never reaches a provider; recording needs `ATHENA_RECORD=1` and is refused in CI), with a committed real-model cassette (`tests/cassettes/llm_openai_hello.json`, recorded 2026-11-13) that CI replays offline; a live smoke test that runs on demand only (ADR-0076); tests cannot reach paid APIs. The smoke test stays on demand: the owner decided against a daily schedule on 2026-11-09 (checked 2026-11-13; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0049](0049-web-ui-stack.md) (2026-11-07).** Web tests are Vitest with Testing Library for components and Playwright end to end at desktop and iPhone viewports, with axe accessibility checks.

## Context and problem statement

Athena mixes deterministic code (orchestration, extraction, renderers, compositor, ledger) with non-deterministic, paid provider calls. Tests must be fast and free on every PR, while quality is measured by evals. How do we split testing responsibilities?

## Decision drivers

- Fast, free, deterministic CI on every PR.
- Confidence that provider integrations still match reality.
- Quality regressions caught by evals (ADR-0011), not by brittle assertions on LLM text.

## Considered options

1. **Layered strategy: unit + property tests for deterministic code; contract tests on schemas; record/replay fixtures for providers; snapshot tests for renderers/compositor; chaos tests for orchestration; evals for quality; small live smoke suite on staging.**
2. Mostly end-to-end tests against live providers.

## Decision outcome

**Chosen option 1.**

| Layer | What | When |
|---|---|---|
| Unit/property | state-machine transitions (exhaustive pairs, Hypothesis), ledger invariants, colour/OCR/palette functions, validators, `build_context` functions | every PR |
| Contract | Pydantic ↔ generated Zod/TS; OpenAPI ↔ web client; MCP schemas ↔ libraries; artifact upcasters with fixtures of every schema version | every PR |
| Record/replay | provider clients run against recorded HTTP fixtures (VCR-style, secrets scrubbed); LLM calls replayed from recorded responses keyed by request hash | every PR |
| Snapshot | renderer payloads per model; compositor output images (perceptual-hash tolerance) | every PR |
| Orchestration chaos | fixture run with randomly killed workers; no duplicate paid calls, run completes | every PR (fast) / nightly (long) |
| Evals | per-step suites on golden set (ADR-0011) | PRs touching prompts/models/renderers; nightly full |
| Live smoke | one small real run per day on staging with low caps; fixtures refreshed when providers change | daily |
| Web | component tests, Playwright E2E against the core API with replayed providers | every PR |

- Fixture refresh is a deliberate command (`make record PROVIDER=...`) with review of diffs.
- No test asserts exact LLM prose; tests assert schema validity, validators and deterministic properties.

### Consequences

- Good, because PR CI is free of provider spend and deterministic.
- Good, because evals carry quality, tests carry correctness.
- Bad, because recorded fixtures go stale; daily live smoke and fixture refresh mitigate.

### Confirmation

- CI fails on any network call to a provider host outside the live-smoke job.
- Coverage targets: 90 % for orchestration, ledger and validators; no target for glue code.

## Pros and cons of the options

### Layered (chosen)

- Good, because fast, cheap, meaningful.
- Bad, because fixture maintenance.

### Live E2E heavy

- Bad, because slow, flaky, costly and non-deterministic.

## Revisit triggers

- Fixture staleness causes > 2 production incidents a quarter.
