---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0001, ADR-0002, ADR-0006, ADR-0010, ADR-0014, ADR-0035]
---

# ADR-0003: LLM invocation model — typed single calls by default, two bounded loops, explicit graduation to agents

> **Implementation:** ✅ Completed (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0035](0035-ai-assistant.md) (2026-11-07).** A third bounded loop is allowed: the AI assistant, which acts only through the internal API, with user confirmation for every write.

## Context and problem statement

Inside each step (ADR-0001) we call LLMs. We need a rule for *how*: a single structured call, a tool-calling loop, or a full autonomous agent. Without a rule, every step drifts toward "let the agent figure it out", which makes cost, latency and quality unpredictable and evals meaningless.

## Decision drivers

- Predictable cost and latency per step (SME pricing is thin).
- Testability: a step must be replayable with fixed inputs and gradeable by the eval set.
- Output must validate against the artifact schema.
- Some tasks (research gap-filling, fixing a failed asset) genuinely need iteration.

## Considered options

1. **Typed single calls by default, with an explicit allow-list of bounded loops, and criteria for graduating a step to an agent.**
2. **Agents everywhere** (each step is a tool-using agent with a goal).
3. **Single calls only**, no loops at all.

## Decision outcome

**Chosen option 1.** The rules:

### Default: LLM as a typed function

A step that uses an LLM does exactly this:

```
ctx      = build_context(step, input_artifacts)          # pure function, unit-tested
prompt   = registry.get(step.prompt_name, version)        # ADR-0011
raw      = llm.call(tier, prompt, ctx, schema=OutputModel) # native structured output, ADR-0006
out      = OutputModel.model_validate(raw)                # Pydantic; semantic validators too
artifact = persist(out, provenance)                       # ADR-0005
```

- On schema or semantic validation failure: **one repair call** that receives the validation errors and the invalid output. If that fails, the step fails and the orchestrator applies its retry policy. A repair is not a "loop"; it is bounded at one.
- Steps may make **several independent calls** (e.g. one per concept, or N samples then a deterministic or LLM pick) as long as the number is fixed by the step's code, not chosen by the model.
- No tools are given to single-call steps. Everything the model needs is in its context.

### Allowed loops (exactly two)

| Loop | Where | Bounds | Termination |
|---|---|---|---|
| **Research loop** | `research.explore` (ADR-0010) | ≤ 15 tool calls, ≤ US$1.50 tool+LLM spend, ≤ 6 min wall clock; read-only tools only | Model emits `done` with a coverage checklist, or any bound hit (then synthesise with what we have) |
| **Generate → QA → fix** | per asset `work_item` (ADR-0014) | ≤ 2 fix attempts after the first generation | QA pass, or attempts exhausted → `needs_attention` surfaced at Gate 2 |

Bounds are enforced by the loop runner, not by the prompt. Hitting a bound is a normal, logged outcome, not an error.

### Graduating a step to a full agent

A step may become an open-ended agent (model chooses tools and number of iterations within a large budget) **only via a new ADR** that shows all of:

1. **Evidence of a ceiling**: eval results showing single-call + the permitted loop shapes plateau below the target metric on the golden set.
2. **Unplannable work**: the sequence of actions cannot be fixed in advance (not merely "it's convenient").
3. **Hard budget**: per-invocation caps on calls, spend and time, enforced outside the model.
4. **Safe tools**: tools are read-only or idempotent and cannot spend generation credits without the orchestrator's reservation (ADR-0020).
5. **Typed output**: the agent still ends by emitting a schema-validated artifact; its trajectory is stored as provenance.
6. **Eval parity**: it is evaluated on the same golden set and must beat the non-agent version on quality per dollar.

### Consequences

- Good, because almost every step is a deterministic-ish function we can snapshot-test, replay and evaluate cheaply.
- Good, because cost per run is computable before it starts, which enables pre-authorisation (ADR-0020).
- Good, because prompt changes are isolated: one step, one prompt, one schema.
- Bad, because some quality may be left on the table where a model could have benefited from looking things up; we accept that until evals show it.
- Bad, because `build_context` functions must be carefully designed per step; context design becomes a core engineering activity.

### Confirmation

- Lint/CI rule: `llm.call(..., tools=...)` is only permitted in modules on the loop allow-list (`steps/research/explore.py`, `steps/qa/fix.py`).
- Loop runner emits `loop.bound_hit` metrics; dashboards show distribution of tool calls per research run.
- Every LLM-using step has an eval in `evals/` (ADR-0011).

## Pros and cons of the options

### Typed single calls + bounded loops (chosen)

- Good, because predictable and testable; matches artifact-centric design.
- Bad, because it requires up-front decomposition of each task.

### Agents everywhere

- Good, because flexible and fast to prototype.
- Bad, because cost/latency variance is high and evals become noisy.
- Bad, because outputs drift from schemas and debugging trajectories is slow.

### Single calls only

- Good, because simplest.
- Bad, because research quality depends on following leads (e.g. a competitor discovered mid-research), and asset quality depends on corrective retries.

## Revisit triggers

- A step's eval plateaus and its owner can meet the six graduation criteria above.
- Provider structured-output features change enough that the repair call becomes unnecessary (simplification, not reversal).
