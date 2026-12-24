---
status: Accepted
date: 2026-11-08
deciders: [cchacons]
consulted: []
informed: [content planner]
supersedes: []
related: [ADR-0011, ADR-0020, ADR-0025]
---

# ADR-0076: Paid evals run on demand, never in CI (amends 0011)

> **Implementation:** ✅ Completed: paid suites refuse to start without `--spend`, the manual `evals` workflow is the only place GitHub runs them, CI runs only the free `smoke` suite and the attachment checks, and a prompt change's pull request says which eval run it was measured on (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

## Context and problem statement

ADR-0011 has CI run a step's paid eval suite on every pull request that touches prompts, renderers or model routing, plus a nightly full run, and fail a pull request that has no eval report. On 2026-11-08 the owner asked that evals "doesn't run on every single CI, but it's like a one-time kind of eval, available for us to run on demand in the future". Several sessions push to the repository each day, and a pull request's CI often runs more than once. Paid runs from every CI would be the largest spend in the development stage, and nobody would choose when they happen. When do paid evals run, and how does a prompt change still prove it does not regress?

## Decision drivers

- Spend is chosen by a person (ADR-0020); nothing paid runs because a branch was pushed.
- A prompt change must still be measured on the golden set before it is promoted (ADR-0011).
- CI must stay free, fast and deterministic (ADR-0025).
- Measurements must be repeatable by anyone with the keys, from a laptop or from GitHub.

## Considered options

1. **On demand only.** Paid suites start only when a person asks: `--spend` on the command line, or **Run workflow** on the manual `evals` workflow. CI runs the free checks.
2. **ADR-0011 as written.** CI runs the paid suite on prompt-touching pull requests, plus a nightly full run.
3. **Paid runs on a label.** CI runs the paid suite only when a pull request carries an `eval` label.

## Decision outcome

**Chosen option 1: on demand only**, because it is what the owner asked for. It keeps every paid run a person's choice and costs nothing when nobody runs a suite.

- `athena.evals.run <suite>` prints the rough cost of a paid suite and stops unless it is given `--spend`. `--case <id>` runs one case.
- GitHub runs paid suites only through the `evals` workflow (`workflow_dispatch`, no schedule, no push or pull-request trigger). Its report is kept as a run artifact.
- CI runs `pytest`. That covers the `smoke` suite (no AI call) and checks that every golden-set case is labelled and that its frozen attachments read. A test fails if a paid suite would start without `--spend`.
- **Promotion (amends ADR-0011's CI clause):** a pull request that adds a prompt version, or changes model routing or a renderer, says in its description which on-demand run measured it: the suite, the cases, the result and the date. The reviewer checks that against ADR-0011's promotion rule. CI still fails a prompt change that has no version bump.
- The rest of ADR-0011 stands: prompts as versioned files, the registry, frozen golden-set snapshots, and the promotion rule's thresholds.

### Consequences

- Good, because nothing paid runs unless a person asks, so spend stays visible and chosen.
- Good, because CI stays free and deterministic.
- Bad, because a prompt change can merge without a fresh measurement if the author and reviewer skip it. The pull-request note is a convention, not a machine check.
- Bad, because no nightly run catches drift when a provider changes a model behind the same name. A person has to rerun the suites when a provider announces a change (see revisit triggers).
- Neutral, the harness, graders and golden set are the same as ADR-0011's; only the trigger changes.

### Confirmation

- `.github/workflows/evals.yml` has only `workflow_dispatch`; `ci.yml` never calls a paid suite.
- `tests/test_evals.py`: paid suites do not start without `--spend`; every golden case is labelled; brief attachments read.
- Review: a prompt-version pull request names its eval run.

## Pros and cons of the options

### On demand only (chosen)

- Good, because every paid run is chosen.
- Bad, because measuring depends on people remembering to.

### ADR-0011 as written

- Good, because every prompt change is measured automatically.
- Bad, because it spends on every push of a prompt branch and every rerun, in a repository several sessions push to daily.

### Paid runs on a label

- Good, because it keeps the report on the pull request.
- Bad, because a label can stay on through several pushes and reruns, which is the spend the owner wants to avoid.

## Challenges to the brief

This narrows ADR-0011's "CI runs the step's eval suite" to a person-started run. The owner made that call on 2026-11-08.

## Revisit triggers

- A prompt change that regressed reaches athena-dev because no on-demand run was made.
- A provider announces a change to a model Athena routes to.
- Pilot clients start (Phase 3 exit). A scheduled weekly run may then be worth its cost.

## More information

- How to run a suite: [evals/README.md](../../evals/README.md).
- First measured runs, 2026-11-08: `brand_interpret` 1.3, 2 of 10 sites passing every check (see the roadmap); `brief_extract`, 5 of 5 cases, including PDF, PowerPoint, Word and email attachments.
