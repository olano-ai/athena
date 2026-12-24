---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0001, ADR-0004, ADR-0005, ADR-0016, ADR-0022]
---

# ADR-0002: Orchestration — our own Postgres-backed state machine on a Postgres job queue

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0038](0038-multi-frame-formats.md) and [ADR-0039](0039-post-copy-before-gate-1.md) (2026-11-07).** One `work_item` per frame; a concept's set is complete when all frame items are terminal. New run state `writing_posts` between `humanising` and `awaiting_gate_1`.

## Context and problem statement

ADR-0001 makes the pipeline a sequence of stateless steps over durable artifacts. Something must decide which step runs next, run steps reliably (retries, timeouts, concurrency limits per provider), fan out per concept and per asset, wait days for human gates, and resume after crashes. Which engine owns this?

## Decision drivers

- Human gates open for **days** (sometimes weeks) without holding compute or memory.
- Fan-out/fan-in: Gate 1 approves N concepts → N independent generation branches → each with its own QA retry loop → Gate 2 shows them together.
- Exactly-once *effects* for paid calls (no double-billing on retry) — achieved by idempotency keys, not by the engine alone.
- Run state must be queryable by the product (the review board shows "researching… 3 of 5 concepts generated").
- Operational simplicity for a two-to-three-person team; we already run Postgres (ADR-0005).
- Pipeline language is Python (ADR-0004).
- Expected load at launch: tens to low hundreds of runs per day, each with 20–200 step executions. Not high throughput.

## Considered options

1. **Temporal** (Temporal Cloud or self-hosted) with Python SDK.
2. **Postgres-backed job runner + our own state machine.** Python candidates: Procrastinate, DBOS Transact, a hand-rolled `SELECT … FOR UPDATE SKIP LOCKED` queue. (pg-boss and Graphile Worker, suggested in the brief, are Node-only and do not fit a Python pipeline.)
3. **LangGraph** (graph runtime with checkpointer and `interrupt()` for human-in-the-loop).
4. **Fully hand-rolled** orchestration and queue.

## Decision outcome

**Chosen option: "Postgres-backed job runner + our own state machine"**, specifically:

- **The state machine is ours, in Postgres.** Tables `pipeline_run`, `work_item` and `step_run` hold state. Transitions are declared in code (`orchestration/definitions.py`) as a table of `(state, event) → (next_state, steps_to_enqueue)`, and every transition is applied in a single DB transaction that also writes an append-only `run_event` row. The state is plain, queryable data the API and UI read directly.
- **Two levels of state.** A `pipeline_run` (campaign level: `ingesting → extracting_brand → researching → planning → awaiting_gate_1 → producing → awaiting_gate_2 → exporting → completed`) and per-concept/per-asset `work_item`s (`compiling → generating → qa → fixing(≤2) → ready | needs_attention`). Fan-in is a transactional count over `work_item`s, not an engine primitive. Full diagram: [overview](../architecture/overview.md#3-pipeline-state-machine).
- **The queue is rented: [Procrastinate](https://procrastinate.readthedocs.io/)** (Postgres, LISTEN/NOTIFY, async Python, retries with backoff, scheduled/periodic jobs, queueing locks). It sits behind a 3-function interface (`enqueue_step`, `schedule`, `cancel`) so it can be swapped.
- **Human gates are just states.** Entering `awaiting_gate_1` enqueues nothing. A `GateDecision` (ADR-0016) is the event that advances the run. Reminders and auto-archive are periodic jobs, not sleeping workflows.
- **Idempotency.** Each `step_run` has a deterministic idempotency key `hash(step, input_artifact_versions, prompt_version, model, attempt_group)`. Paid provider calls pass it through (where supported) and the metering ledger (ADR-0020) refuses duplicate captures.
- **Long-running external jobs** (video, ADR-0008) are modelled as `step_run` in `awaiting_callback` with a provider job id; a webhook or the periodic reconciler completes them.
- **Per-provider concurrency** is enforced with Procrastinate queues per provider plus a token-bucket in Postgres, so a burst of Gate 1 approvals cannot exceed provider rate limits.

### Consequences

- Good, because there is one stateful system to run, back up and reason about (Postgres), and run state is product data, not engine-internal history.
- Good, because "resume" is trivial: the orchestrator re-derives what to enqueue from `work_item` states and existing artifacts.
- Good, because gates cost nothing while open, however long.
- Good, because a developer can debug a stuck run with SQL.
- Bad, because we own correctness of the transition logic (races on fan-in, stuck `running` steps). Mitigation: transitions only inside transactions with row locks; a reaper job resets `step_run`s whose heartbeat is older than their timeout; property-based tests of the transition table.
- Bad, because we do not get Temporal's history replay/visual debugger. `run_event` + traces (ADR-0021) are our substitute.
- Bad, because Procrastinate is a smaller project than Temporal; the swap interface limits the blast radius.

### Confirmation

- Transition table has exhaustive tests: every `(state, event)` pair is either defined or explicitly illegal.
- Chaos test in CI: kill workers at random points during a fixture run; the run must complete with no duplicate paid calls (checked against the metering ledger).
- Dashboard: count of `step_run`s in `running` past timeout must be zero after reaper intervals.

## Pros and cons of the options

### Temporal

- Good, because durable execution, timers, signals for human gates, retries and visibility are first-class and battle-tested.
- Good, because long waits are a native primitive.
- Bad, because it adds a second stateful system (cluster or paid cloud) with its own operations, versioning rules (workflow determinism, patching) and learning curve.
- Bad, because run state lives in Temporal history; the product still needs its own queryable copy, so we would maintain state twice.
- Bad, because determinism constraints on workflow code are a recurring tax when the workflow logic changes as often as ours will early on.

### Postgres job runner + own state machine (chosen)

- Good, because it reuses the database we must run anyway and keeps state in our schema.
- Good, because the workload (hundreds of runs/day) is far below where Postgres queues struggle.
- Bad, because we write and test the state machine ourselves.

**DBOS Transact** was the closest alternative within this option: durable Python workflows checkpointed in Postgres, with `recv()` for long waits. Rejected for now because it reintroduces engine-owned workflow state and determinism-style constraints, while our artifact model already makes steps idempotent and resumable. It is the first candidate if we outgrow our own state machine but don't want Temporal.

### LangGraph

- Good, because it offers checkpointing, `interrupt()` for human review and a familiar graph model for LLM apps.
- Bad, because its persisted state is the graph's state blob, not our typed artifacts; we would mirror state again.
- Bad, because it couples orchestration to an LLM framework, while most of our steps are plain functions and provider calls.
- Bad, because it nudges designs toward LLM-driven routing, which ADR-0003 forbids at the orchestration level.
- Rejected as orchestrator. Also not adopted inside steps: the two permitted loops (ADR-0003) are small enough to be plain code.

### Fully hand-rolled

- Good, because zero dependencies.
- Bad, because retries, backoff, scheduling, stalled-job recovery and LISTEN/NOTIFY wake-ups are commodity features with subtle bugs; renting them is cheaper than writing them.

## Challenges to the brief

The brief suggests pg-boss or Graphile Worker as Postgres-backed candidates. Both are Node.js libraries; with a Python pipeline (ADR-0004) we use Procrastinate instead. The *pattern* the brief proposes is unchanged.

## Revisit triggers

- Sustained > 5,000 step executions/hour or queue latency p95 > 5 s at normal load.
- Workflows that need compensation across multiple external systems (e.g. scheduled ad publishing with rollback) — consider Temporal or DBOS.
- More than two incidents in a quarter caused by our transition logic.

## More information

- Procrastinate docs: <https://procrastinate.readthedocs.io/> · DBOS: <https://docs.dbos.dev/> · Temporal Python SDK: <https://docs.temporal.io/develop/python>
