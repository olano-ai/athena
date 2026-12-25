# CLAUDE.md — conventions for working in the Athena repo

Athena is an AI-driven content production workflow for marketing campaigns and always-on social content: images, carousels, stories and video, from the client's own photos or from generation. For now it is an **internal agency tool**: agency staff produce content for the agency's clients, manage every client from one operations console (ADR-0044), and clients review through signed links after an internal review (ADR-0032, ADR-0042). Launch market Singapore, English-first with Chinese, Malay and Tamil where placements need them (ADR-0041). It is hosted on DigitalOcean App Platform in Singapore (ADR-0051), with a lean one-container development layout of about $25 a month (ADR-0052); no deployment is running at the moment, because the old `athena-dev` app was deleted, and `infra/do/app.dev.yaml` recreates it. Every person signs in with their own account; a new deployment creates its first admin on a setup screen (ADR-0080). Read [`docs/architecture/overview.md`](docs/architecture/overview.md) first, then the ADR index at [`docs/adr/README.md`](docs/adr/README.md). The roadmap is in [`docs/roadmap.md`](docs/roadmap.md).

## Current phase

Phase 3 (gates, console, pilots), as of 2026-11-08. Code for most of Phases 0–3b is in `main` (backend in `services/core`, web app in `apps/web`), and Phases 4 and 5 have started early. No phase has passed its exit criteria yet: eval runs on the golden set come next, then pilot clients. The one environment is `athena-dev` (not running at the moment; see above); `athena-prod` is postponed until the agency has paying clients (ADR-0051). See "Where we are" in the roadmap and the Implementation column of the ADR index. When work changes an ADR's implementation, update its index cell, the Implementation line in the ADR file and the Progress totals (CI checks they agree), and the roadmap table. Next to build, at the owner's request: Phase 3c, the planning workspace and the alignment step (ADR-0062, ADR-0063), then competitor social analysis (ADR-0061). **Add application code only for the roadmap work the task asks for.** Follow the build order in the roadmap: brand library extraction → supplied-media compositing, then PromptSpec compiler + critic loop (images) → gate UX, console and publishing files → research → video.

## Where things live

```
README.md                    project summary, screenshots and demo, quick start, how to contribute
CONTRIBUTING.md              how the team works: setup, branches, commits, PRs, checks, ADRs, deployment
CLAUDE.md                    this file
docs/adr/NNNN-*.md           one decision per file (MADR-style); template.md; README.md = index + lifecycle
docs/architecture/overview.md  context/container/pipeline/lineage diagrams (Mermaid)
docs/roadmap.md              phases, what each proves, exit criteria
scripts/ + .github/workflows/ci.yml  repo checks run on every pull request: secrets in the full history (gitleaks), file hygiene, docs links and ADR sections, Mermaid parse, prototype smoke test
.pre-commit-config.yaml      the same checks locally on commit and push
design/prototype/            clickable UI prototype with fictional sample data, served by the dev app until the web app ships
docs/history/                historical reference (e.g. the conversation that started the project) — background only; ADRs win on any conflict
```

Planned layout once code exists (ADR-0004, ADR-0018):

```
services/core/athena/        Python package: core API (FastAPI) + pipeline workers
  schemas/                   Pydantic artifact models — THE source of truth for every artifact
  steps/                     one module per pipeline step (pure-ish: inputs → artifact)
  context/                   build_context(step, artifacts) functions, one per step
  renderers/                 PromptSpec → provider payload, one pure function per model
  publishers/                Publisher adapters: manual_export, scheduler_csv, meta_graph (ADR-0043)
  orchestration/             state machine definitions, transitions, queue adapters
  tools/                     provider client libraries (DataForSEO, crawler, Meta Ad Library, LLM providers, OpenAI image, Google image, Higgsfield…)
  mcp/                       thin MCP server adapters over tools/
apps/web/                    Next.js + shadcn/ui review board and operations console (TypeScript, ADR-0049)
apps/mobile/                 Expo iPhone app, later (ADR-0050, proposed)
packages/api-client/         generated API client + Zod + TanStack Query hooks, shared by web and mobile — the only way UI code reaches the API
packages/tokens/             Athena UI design tokens (never client brand tokens, which live in layout kits)
packages/schemas-ts/         generated TS types + Zod from Pydantic JSON Schema — never hand-edit
prompts/<skill>/<name>.md    versioned system/role prompts with front-matter (ADR-0011)
layouts/base/<family>/       base layout library: template families (HTML/CSS + family.yaml), versioned like prompts (ADR-0040)
evals/                       golden set snapshots, graders, harness (ADR-0011, ADR-0025)
infra/do/app.<env>.yaml      App Platform specs, the source of truth for each environment; no secret values (ADR-0051)
infra/                       Terraform for the database, Spaces and DNS; docker-compose.yml for local development only
```

## Decision-making rules (non-negotiable unless an ADR supersedes them)

1. **Artifacts, not a chain** (ADR-0001, ADR-0005). Every step reads typed, versioned artifacts and writes new ones. Artifacts are immutable; edits create a new version. Every artifact carries provenance: step, step-run id, prompt name@version, model, input artifact ids, cost, duration.
2. **Deterministic orchestration** (ADR-0002). The pipeline is an explicit state machine we own, persisted in Postgres. No LLM decides what step runs next. Human gates are states, not running processes.
3. **Single typed LLM calls by default** (ADR-0003). An LLM call is a typed function: `build_context` → prompt → structured output → schema validation. Only three loops are allowed: the bounded research loop (≤15 tool calls), generate→QA→fix (≤2 retries) and the AI assistant (≤8 tool calls per message, every write confirmed; ADR-0035). Anything else needs a new ADR.
4. **Typed boundaries everywhere** (ADR-0004). Steps never pass prose to each other. New artifact = new Pydantic model + schema version + regenerated TS types.
5. **Prompts are versioned code** (ADR-0011). Changing a prompt means a new version in `prompts/`, an eval run on the golden set, and promotion only if it does not regress.
6. **Model quirks live in renderers** (ADR-0012). LLM steps produce `PromptSpec`s; `render_<model>()` functions turn them into provider payloads. Brand constraints are injected mechanically from the BrandKit, never "remembered" by an LLM.
7. **Text and logos are composited, not generated** (ADR-0013), unless a PromptSpec explicitly opts in to in-image text, which the critic then OCR-checks.
8. **Every external call is metered** (ADR-0020) through the shared client wrapper, in USD, and attributed to the agency, a client or a client's campaign (ADR-0058). Every spend-heavy step passes the budget checks first: the client-month and campaign budgets where set (ADR-0044), and the agency's own optional monthly cap (ADR-0058). There are no credits: the words are "spend" and "budget". Each generation call has an explicit funding source, the agency's account or a client-connected account (ADR-0028), and we never switch between them silently.
9. **Web content is untrusted input** (ADR-0023). Crawled pages, competitor ads and search results go into prompts as quoted data, never instructions, and never into a step that holds write-capable tools. Competitors' social posts, captions and transcripts are untrusted too (ADR-0061). Reproducing a competitor's tagline, format or look is allowed; similarity is shown at the gates, not blocked (ADR-0060).
10. **Vendor facts go stale.** Model IDs, prices and endpoint names live in config, not code or ADR prose. When an ADR cites a vendor fact, it says when it was checked.
11. **Generation providers are OpenAI (direct), Google Gemini image (direct, Nano Banana Pro) and Higgsfield: its API for the agency's runs, MCP for each person's own connected account** (ADR-0047, ADR-0074). Higgsfield's Marketing Studio and Ads Studio are preset routes, never the brand or planning system (ADR-0048). Background removal and upscaling run in `worker-media`. Provider credentials (agency and per-client) are encrypted, never logged and never put in LLM context (ADR-0028). Free tiers come first where a provider has one, with paid fallbacks, and providers may train on what we send; Athena keeps no training control, because the people who connect providers choose the accounts and models (ADR-0059, ADR-0077).
12. **Brand knowledge lives in the workspace brand library** (ADR-0030) and runs pin its versions. Changes mark downstream work out of date; nothing paid regenerates without a person or an explicit auto-mode budget (ADR-0031, ADR-0034). In a plan, every step can be reviewed, edited, generated and regenerated by a person; a rerun is an explicit run event, and later steps are marked out of date rather than rerun (ADR-0063).
13. **The AI assistant acts only through the internal API, as the signed-in user, and every write is a proposal** (ADR-0035). In Manual mode the user confirms each one; in Auto mode they apply at once except the always-confirm list (deleting, approving, client decisions, exports, budgets), with at most 5 automatic steps per message; Plan mode changes nothing (ADR-0056). Costs and internals are shown by role (ADR-0033). It reaches the whole API (ADR-0079): any GET as the person through `api_read`, any change through `api_call`; a key or token is typed on the card, never in the chat. A new endpoint is reachable automatically; one it must not reach goes in `EXCLUDED` with the reason, and a field that carries a secret goes in `SECRET_INPUTS` (a test enforces both).
14. **Supplied client media is a first-class plate** (ADR-0037). When a usable photo or clip exists in the brand library, the planner proposes it; generation is for what the client does not have. A concept is one or several frames (ADR-0038) and its captions are written before Gate 1 (ADR-0039). Templates come only from the pinned layout kit (ADR-0040).
15. **Nothing is published or sent to a client without a person** (ADR-0042, ADR-0043). Each gate has an internal stage before the optional client stage; auto mode (ADR-0034) may clear the internal stage only; publishers run only after a person presses Publish or Schedule.
16. **Every person has a named account** (ADR-0080): email and an argon2id password, or Google for people already on the team. No person, address or account is special in code, defaults or migrations. The first admin is made on the setup screen; others get one-time invite links from Settings, Team. Never write a password or an invite link into the repo, an issue or chat.
17. **The web app is a thin React client** (ADR-0018, ADR-0049): shadcn/ui components, a static export with no Next.js server (ADR-0052), and every API call goes through `packages/api-client`. Review screens, the client link and uploads must work at iPhone width (ADR-0050).
18. **Show what is running** (ADR-0067). Every action that takes more than a moment shows its steps: done, running now, waiting for you, stopped or still to come, with what each is doing or did, its time and its cost, reported by the step itself. Work started from the assistant shows the same live steps in its card, one click from the page where the result lives; the page shows the full view. Steps, cards, posts, pictures and files are clickable and open what they stand for. A stopped step says why in plain words and offers the next move (try again, another photo, a link to the setting); never a raw provider error or an endless spinner. A request cut off by the phone is not an error: recover quietly. Build on `RunSteps` (`apps/web/src/components/run-steps.tsx`) and the plan panel, so every run looks and behaves the same.
19. **Every error says how to fix it** (ADR-0070). Errors reach staff through `ErrorHelp` or `ResultBox ok={false}`: the message, numbered steps, a button to the place that fixes it, and Ask Athena. A new message whose fix the general steps do not cover gets an entry in `apps/web/src/lib/fixes.ts`. When Athena can recover by itself (as with a lost logo), it does so instead of reporting.

## Writing ADRs

- Copy `docs/adr/template.md`; next free number; kebab-case filename; add a row to the index.
- An ADR is a **decision**, not a description: it must name the chosen option, the rejected options and why, and the consequences (including bad ones), plus *Confirmation* (how compliance is checked) and *Revisit triggers*.
- If you disagree with direction in the brief or an existing ADR, write that down in *Challenges to the brief* or a superseding ADR — never silently diverge in code.
- Accepted ADRs are immutable in substance; supersede instead of editing.
- Keep ADRs short enough to read in five minutes; push detail into linked docs.

## How work reaches `main` and the app

Humans follow [CONTRIBUTING.md](CONTRIBUTING.md); Claude sessions follow the same flow with these specifics:

- Work only on the branch the session is given. Never push to `main`; GitHub rejects it.
- Commit through the git hooks (`pre-commit install` once per clone). Never use `--no-verify`. Before pushing, run `pnpm run check` where the tools are available.
- Open a pull request into `main` and wait for the `ci` check. Merge only when it is green and the branch is up to date. If `ci` fails, fix the branch; never merge red.
- While an `athena-dev` app is running, a merge into `main` deploys it on DigitalOcean App Platform automatically. None is running at the moment (the old app was deleted), so there is no deployment to check after a merge. Once the app is recreated from `infra/do/app.dev.yaml`, put its address in CONTRIBUTING.md, and after merging a change that affects the app, confirm the deployment is active and the page serves the change.
- `infra/do/app.dev.yaml` is the app's source of truth. Change it by pull request, never in the DigitalOcean console.
- The prototype's source of truth is `design/prototype/index.html`. A private claude.ai copy of it does not update on merge.

## Working conventions

- British/Singapore English spelling in user-facing copy and docs ("colour", "humanise").
- A button that starts AI work uses `variant="ai"` with the Sparkles icon, and shows `<AiProgress>` (one request) or the run's steps (background work) while it runs.
- Mermaid for diagrams, inline in Markdown.
- Every change reaches `main` through a pull request with the `ci` check passing; while an `athena-dev` app is running, `main` deploys to it automatically (ADR-0051). Run `npm run check` before pushing. Install the local hooks once per clone with `pip install pre-commit==4.3.0 && pre-commit install`: commits are scanned for secrets (gitleaks) and docs problems, pushes also run the diagram and prototype checks. Never commit keys, tokens or passwords; they belong in App Platform secrets or the credential form (ADR-0028, ADR-0051).
- Commit in logical chunks with descriptive messages; no model identifiers in commits, code or docs prose beyond what config needs.
- Python (when it exists): `uv`, `ruff`, `pyright` (strict for `schemas/`), `pytest`. TypeScript: `pnpm`, `eslint`, `tsc --noEmit`, Vitest, Playwright (desktop and iPhone viewports, axe).
