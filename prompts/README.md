# Prompts

Role and system prompts, versioned like code ([ADR-0011](../docs/adr/0011-prompt-registry-and-eval-gating.md)). One file per prompt: `prompts/<skill>/<name>.md`, named `<skill>.<name>`.

```markdown
---
name: plan.concepts        # must match the path: prompts/plan/concepts.md
version: "3.1"             # MAJOR.MINOR, quoted
status: active             # draft | candidate | active | retired
tier: T1                   # ADR-0006: T1 reasoning, T2 workhorse, T3 fast, V vision critic
output_schema: ConceptSetV2
inputs: [CompanyProfile, BrandKit, ResearchBrief, Brief]
eval_suite: plan_concepts
owner: cchacons
---
Body, with {{ placeholders }} that the step's build_context fills.
```

## Rules

- **Any change to a prompt bumps its version.** CI compares each changed prompt with `main` and fails if the version did not go up. A wording change is a MINOR bump; a change to the inputs, the output schema or the task is MAJOR.
- **Promote with the tool, not by hand.** `python -m athena.prompts.promote <name> <eval report> [<pairwise judgement>] --write` checks the evidence and records the run in the front-matter (`eval_run`, `eval_score`, `promoted_on`); the deploy sync stores it in `prompt_version`.
- **An active prompt carries its record.** CI fails a `status: active` prompt without `eval_run`, `eval_score` and `promoted_on`; the only exception is the short grandfather list in `athena/prompts/check.py` (prompts already active before the rule). The tool refuses unless the report is from the prompt's own suite, covers every case of the suite (a `--case` run never does), and every case passed. For a version past 1.0, the pairwise judgement must be of that same report (`candidate_report`), the same suite, judge every case, name the candidate, and have an earlier version of the same prompt as its baseline.
- **A new version is promoted only after an eval run** on the golden set does not regress (ADR-0011). Until then, mark it `candidate`.
- **Placeholders are filled mechanically.** Every `{{ name }}` must be supplied, and nothing else may be. Web content, crawled text and anything a client wrote goes in only through `athena.llm.quote_untrusted`, as quoted data ([ADR-0023](../docs/adr/0023-security-and-data-protection.md)).
- **Brand constraints are not prompts.** They come from the BrandKit ([ADR-0012](../docs/adr/0012-promptspec-and-model-renderers.md)).
- **Deploys sync prompts into the `prompt_version` table.** A deployed `name@version` can never change its text; change the version instead.
