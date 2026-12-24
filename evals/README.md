# Evals

The golden set and the harness that scores Athena's AI steps against it ([ADR-0011](../docs/adr/0011-prompt-registry-and-eval-gating.md), [ADR-0025](../docs/adr/0025-testing-strategy.md)). A prompt or model change is promoted only if it does not regress here.

## Layout

```
evals/golden/sites.yaml              the golden-set websites (10 chosen by the owner; public pages, used only internally)
evals/golden/<suite>/<case>/case.yaml  one case: inputs, frozen input files and the labelled expectations
evals/golden/<suite>/<case>/*        frozen inputs (crawl snapshot, brief attachments) so runs are reproducible
evals/reports/                       run reports (not committed)
```

A **suite** is one step, for example `brief_extract` or `brand_interpret`. A case freezes its inputs, so re-running it after a website changes gives the same inputs. Re-snapshot quarterly as a new golden-set version.

## Run a suite

```bash
cd services/core && uv run python -m athena.evals.run smoke
```

Suites so far: `smoke` (no AI call), `brief_extract` and `brand_interpret` (real, metered calls; `brand_interpret` scores the Phase 1 exit criteria: colours within ΔE2000 ≤ 5, logo, fonts, verbatim tone quotes, cost and latency). The runner prints each case's grades and writes a JSON report to `evals/reports/`. Graders live in `services/core/athena/evals/graders.py`: field presence, exact match, verbatim quotes (every quoted span must appear in the source), and more as suites need them.

**Paid suites run on demand only, never in CI.** CI runs `pytest`, which touches only `smoke`. A paid suite prints its rough cost and stops unless you add `--spend`; `--case <id>` runs one site (the report records it as `only_case`, and a report from a narrowed run can never promote a prompt):

```bash
cd services/core && uv run python -m athena.evals.run brand_interpret --case marha --spend
```

Or from GitHub: **Actions → evals → Run workflow**, pick the suite and, optionally, one case. It runs only when someone presses that button, and keeps the report as a run artifact for 90 days. It needs the repository secrets `ATHENA_OPENAI_API_KEY` (or `ATHENA_ANTHROPIC_API_KEY`) and `ATHENA_FIRECRAWL_API_KEY` (Settings → Secrets and variables → Actions).

## Compare two runs (pairwise judge)

A prompt or model change is judged against the run it would replace (ADR-0011). Each paid suite keeps every case's output in its report, so two reports can be compared case by case:

```bash
cd services/core && uv run python -m athena.evals.judge compare brief_extract ../../evals/reports/<baseline>.json ../../evals/reports/<candidate>.json --spend
```

The judge reads the suite's rubric (`golden/<suite>/rubric.md`) and sees the two outputs in random order. It is taken from another model family than the one that produced them, where the route has one. The candidate passes when it wins at least half the cases (ties count half), or 55 % with `--costlier` when it costs more. The judge costs about $0.02 a case and, like the suites, refuses to start without `--spend`.

A tenth of the judgements (at least one) is set aside for a person. Answer them, then see how often you agreed with the judge:

```bash
cd services/core && uv run python -m athena.evals.judge review ../../evals/reports/<suite>-judge-<time>.json
```

```bash
cd services/core && uv run python -m athena.evals.judge agreement ../../evals/reports/<suite>-judge-<time>.json
```

## The golden set

Ten Singapore sites across F&B, beauty, fitness, education, retail, clinics and B2B services, chosen by the owner (`golden/sites.yaml`), each with a hand-labelled `brand_interpret` case. A test checks that every site has a case with the labels the grader reads.
