<div align="center">

# Athena

**An open-source AI studio for social media content, built for agencies.**
From a client's website and photos to an approved, on-brand content calendar of posts, carousels, stories and reels, with a person in charge at every step.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![ci](https://github.com/olano-ai/athena/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/olano-ai/athena/actions/workflows/ci.yml)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)
[![Decisions: 80 ADRs](https://img.shields.io/badge/decisions-80%20ADRs-8A2BE2.svg)](docs/adr/README.md)

[Install](docs/installation.md) · [How it works](#how-it-works) · [Roadmap](docs/roadmap.md) · [Contribute](#contributing) · [Architecture](docs/architecture/overview.md)

<img src="docs/images/console.png" alt="Athena's operations console: every client, what needs a person, what is next and the month's spend against budget" width="900">

</div>

## Why Athena?

Small agencies make hundreds of social posts a month for clients who each have their own brand, photos, calendar and budget. General AI tools make one picture at a time and forget the brand between prompts. Athena treats content production as a **pipeline you can trust**:

- **It learns the brand once.** It reads the client's website, logo, colours, fonts, tone and photos into a brand library, and every later step uses it.
- **It plans before it spends.** Strategy, calendar and concepts with their captions are approved *before* any image or video is paid for.
- **It uses what the client already has.** The client's own photos come first; generation fills the gaps.
- **People stay in charge.** Nothing reaches a client or goes live without a person pressing the button.
- **Every cent is visible.** Each AI call is metered in US dollars and stopped by budgets you set per client, campaign and month.

Athena was born as an agency's internal tool in Singapore, and its design is written down in 80 decision records, so you can see not just what it does but *why*.

## Features

| | |
|---|---|
| 🏷️ **Brand library** | Crawls a client's website and extracts logo, colours, fonts and tone into a versioned brand kit; imports their photos and clips into a media library |
| 🧭 **Strategy and planning** | Research, an alignment step on audience and message, creative directions, a strategy and a content calendar with local moments, every step editable and re-runnable |
| 🖼️ **Concepts with copy** | Single images, carousels, stories and reels, with captions written in English, Chinese, Malay or Tamil where a placement needs them |
| 🎨 **On-brand production** | Uses the client's photos where it can and generates the rest (OpenAI, Google Gemini, Higgsfield). Text and logos are **composited** from layout templates, never left to an image model to misspell |
| 🔍 **Automated critic** | Checks every result against the brief and the brand, and retries within a strict limit |
| ✅ **Review gates** | An internal review, then an optional client review through a signed link that works on a phone |
| 📅 **Scheduling and publishing** | Scheduler exports and Meta publishing, only after a person presses Publish or Schedule |
| 💬 **AI assistant** | Works through the same API as the signed-in person, with every change shown as a proposal first |
| 📈 **Operations console** | Every client in one place: what needs a person, what is next, spend against budget |
| 🕵️ **Competitor analysis** | Studies competitors' best social posts and websites and shows where the white space is |

<details>
<summary><b>See a month of concepts</b></summary>
<br>
<img src="docs/images/concepts.jpg" alt="A month of concepts for a fictional bakery: a content calendar with local moments and the first three post concepts" width="900">
<p><sub>From the clickable prototype, with fictional sample clients. Photos from Unsplash, used under the Unsplash License.</sub></p>
</details>

## How it works

Every step reads typed, versioned **artifacts** and writes new ones. The order of steps is a state machine stored in PostgreSQL, not decided by an LLM, so runs are resumable, auditable and cheap to repeat.

```mermaid
flowchart LR
    brief["Brief and<br/>client website"] --> brand["Brand library<br/>logo, colours, tone, photos"]
    brand --> plan["Research, strategy<br/>and calendar"]
    plan --> concepts["Concepts<br/>with captions"]
    concepts --> gate1{"Gate 1<br/>person approves"}
    gate1 --> produce["Production<br/>photos, generation,<br/>composited text"]
    produce --> critic["Critic<br/>checks and retries"]
    critic --> gate2{"Gate 2<br/>team, then client"}
    gate2 --> publish["Export, schedule<br/>or publish"]
```

The ideas that hold it together:

1. **Artifacts, not a chain.** Immutable, typed outputs with full provenance: step, prompt version, model, inputs, cost and time.
2. **Deterministic orchestration.** An explicit state machine we own; human gates are states, not waiting processes.
3. **Single typed LLM calls.** Context in, structured output out, validated against a schema. Only three bounded loops exist.
4. **Prompts are versioned code**, promoted only after an evaluation on a golden set.
5. **Model quirks live in renderers**, so swapping a provider touches one function.

Read the [architecture overview](docs/architecture/overview.md) for the diagrams and the [ADR index](docs/adr/README.md) for every decision.

## Quick start

You need Docker, Node.js 22 and pnpm. Full steps, configuration and deployment are in the [installation guide](docs/installation.md).

```bash
git clone https://github.com/olano-ai/athena.git && cd athena
```

```bash
docker compose -f infra/docker-compose.yml up --build
```

```bash
pnpm install && pnpm --filter @athena/web dev
```

Open http://localhost:3000 and create the admin account on the **Set up Athena** screen. Athena runs without any AI key; add one in **Settings** when you want to generate ([which keys](docs/secrets.md)).

Just want to look around? Open [`design/prototype/index.html`](design/prototype/index.html) in a browser: a clickable prototype with fictional clients, no setup needed.

## Tech stack

| Layer | Tools |
|---|---|
| Core API and workers | Python 3.12, FastAPI, Pydantic, SQLAlchemy, Alembic, Procrastinate |
| Data | PostgreSQL 16 (state machine, queue, artifacts, row-level security), S3-compatible object storage |
| Web app | Next.js (static export), React, shadcn/ui, TanStack Query, generated TypeScript types and Zod schemas |
| AI providers | Anthropic, OpenAI, Google Gemini and Higgsfield, behind one metered gateway; routes and prices in config |
| Media | Headless Chromium for layout compositing, ffmpeg for video |
| Quality | pytest, ruff, pyright, ESLint, Vitest, Playwright with axe at desktop and iPhone sizes, gitleaks |
| Hosting | One container, a static site and a database, about $25 a month on DigitalOcean App Platform; anything that runs containers works |

## Project status

Athena is in **Phase 3** of the [roadmap](docs/roadmap.md): the brand library, supplied media, generation, the critic, review gates, the console, the assistant and publishing files are built. Next up are the planning workspace, competitor analysis, reels and the first pilot clients. It is young software: expect changes, and read the ADRs before building on it.

## Contributing

**Athena is better with you.** Whether you write Python, TypeScript, HTML and CSS, prompts or docs, there is something here for you, and every contribution gets a careful review.

Good places to start:

- 🎨 **Layout templates.** Design a new post template family in [`layouts/base`](layouts/base) with HTML and CSS. No Python needed.
- 📮 **Publishers.** Add a scheduler or platform next to [`scheduler_csv` and `meta_graph`](services/core/athena/publishers).
- 🧪 **Evals.** Help label the golden set or write graders in [`evals/`](evals/README.md), so prompt changes can be measured.
- 🎬 **Video.** Multi-shot reels and reel breakdowns are next on the [roadmap](docs/roadmap.md).
- 📱 **Phone and accessibility.** Every review screen must work at iPhone width and pass axe; screens that can improve are welcome.
- 📝 **Docs.** Clearer setup steps, translations of the guides, or a fix to anything that confused you.

How to begin:

1. Read the [contributing guide](CONTRIBUTING.md) and the short list of [rules in CLAUDE.md](CLAUDE.md#decision-making-rules-non-negotiable-unless-an-adr-supersedes-them).
2. Open an issue to say what you would like to do, or pick one that is open.
3. Fork, branch, and open a pull request. CI runs the same checks you can run with `pnpm run check`, and tests never call a paid provider.

Have a bigger idea, like a new provider or a new pipeline step? Propose it as an [ADR](docs/adr/template.md): the problem, the options, your choice and its consequences. That is how every part of Athena was decided.

## Community

- 💡 Questions, ideas and bugs: [open an issue](https://github.com/olano-ai/athena/issues/new/choose).
- 🔒 Security problems: report them privately, as described in [SECURITY.md](SECURITY.md).
- 🤝 Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).
- 🤖 Working with an AI coding agent? [CLAUDE.md](CLAUDE.md) is its guide to the repository, and a good summary for people too.

## Licence

Athena is open source under the [MIT License](LICENSE). The AI and data services it calls have their own terms; you bring your own accounts and keys, and Athena never ships with any.
