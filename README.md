<a id="readme-top"></a>

<div align="center">

<img src="docs/images/logo.svg" alt="Athena logo" width="88" height="88">

# Athena

**The open-source AI studio for agencies that make social media content.**<br>
From a client's website and photos to an approved, on-brand content calendar, with a person in charge at every step.

[![ci](https://github.com/olano-ai/athena/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/olano-ai/athena/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/github/license/olano-ai/athena?color=d4ff3f&labelColor=0a0a0a)](LICENSE)
[![GitHub stars](https://img.shields.io/github/stars/olano-ai/athena?style=flat&color=d4ff3f&labelColor=0a0a0a&logo=github)](https://github.com/olano-ai/athena/stargazers)
[![Forks](https://img.shields.io/github/forks/olano-ai/athena?style=flat&color=d4ff3f&labelColor=0a0a0a&logo=github)](https://github.com/olano-ai/athena/forks)
[![Contributors](https://img.shields.io/github/contributors/olano-ai/athena?color=d4ff3f&labelColor=0a0a0a)](https://github.com/olano-ai/athena/graphs/contributors)
[![Last commit](https://img.shields.io/github/last-commit/olano-ai/athena?color=d4ff3f&labelColor=0a0a0a)](https://github.com/olano-ai/athena/commits/main)
[![Open issues](https://img.shields.io/github/issues/olano-ai/athena?color=d4ff3f&labelColor=0a0a0a)](https://github.com/olano-ai/athena/issues)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-d4ff3f?labelColor=0a0a0a)](CONTRIBUTING.md)
[![Decisions: 80 ADRs](https://img.shields.io/badge/decisions-80%20ADRs-d4ff3f?labelColor=0a0a0a)](docs/adr/README.md)

[**Quick start**](#quick-start) · [**Features**](#features) · [**How it works**](#how-it-works) · [**Roadmap**](#roadmap) · [**Contribute**](#contributing) · [**Architecture**](docs/architecture/overview.md)

<img src="docs/images/demo-1-plan.gif" alt="Animated demo: the operations console, then a client's December concepts with a content calendar, and a concept being approved" width="880">

<sub>From the clickable prototype with fictional sample clients. [Watch the full 22-second walkthrough (MP4)](docs/images/demo.mp4).</sub>

</div>

---

## Why Athena?

Small agencies make hundreds of social posts a month for clients who each have their own brand, photos, calendar and budget. General AI tools make one picture at a time and forget the brand between prompts. Athena treats content production as a **pipeline you can trust**:

- 🏷️ **It learns the brand once.** It reads the client's website, logo, colours, fonts, tone and photos into a brand library, and every later step uses it.
- 🧭 **It plans before it spends.** Strategy, calendar and concepts with their captions are approved *before* any image or video is paid for.
- 📸 **It uses what the client already has.** The client's own photos come first; generation fills the gaps.
- 🙋 **People stay in charge.** Nothing reaches a client or goes live without a person pressing the button.
- 💵 **Every cent is visible.** Each AI call is metered in US dollars and stopped by budgets you set per client, campaign and month.

Athena started as an agency's internal tool in Singapore. Its design is written down in 80 decision records, so you can see not just what it does but *why*.

<div align="center">
<img src="docs/images/hero.jpg" alt="Athena on a desktop showing a month of concepts for a fictional bakery, and on a phone showing the client review link with Approve and Ask for changes buttons" width="900">
</div>

<p align="right"><a href="#readme-top">back to top ↑</a></p>

## Features

<table>
<tr>
<td width="50%" valign="top">
<h3>📈 Operations console</h3>
Every client on one screen: what needs a person, what is next, and the month's spend against budget.
<br><br>
<img src="docs/images/screenshot-console.jpg" alt="The operations console listing four fictional clients with what needs attention, next steps and spend bars">
</td>
<td width="50%" valign="top">
<h3>🗓️ A month of concepts</h3>
A content calendar with local moments, and concepts for single images, carousels, stories and reels, captions written before anything is paid for.
<br><br>
<img src="docs/images/screenshot-concepts.jpg" alt="December concepts for a fictional bakery with a calendar strip and three concept cards">
</td>
</tr>
<tr>
<td width="50%" valign="top">
<h3>✅ Review gates</h3>
An internal review, then an optional client review. Variants show their quality checks, and text and logos are composited from layout templates, never left to an image model to misspell.
<br><br>
<img src="docs/images/screenshot-review.jpg" alt="Finals for a fictional fashion label: two variants of a dress post with quality scores and size options">
</td>
<td width="50%" valign="top">
<h3>💵 Spend and budgets</h3>
What each client and campaign has cost, by step and by who pays the provider. Budgets alert the team at 80%; at 100% paid work waits for an admin.
<br><br>
<img src="docs/images/screenshot-spend.jpg" alt="Spend and budgets table with spend per client broken down by step and funding account">
</td>
</tr>
<tr>
<td width="50%" valign="top">
<h3>💬 Assistant</h3>
Works through the same API as the signed-in person. Every change is a proposal with its cost, and nothing happens until you confirm.
<br><br>
<img src="docs/images/screenshot-assistant.jpg" alt="The assistant panel explaining a concept choice and proposing two story variants with a Confirm button showing the price">
</td>
<td width="50%" valign="top" align="center">
<h3>📱 Client review link</h3>
A signed link the client opens on their phone. Only approved work appears, and costs never do.
<br><br>
<img src="docs/images/screenshot-client-link.jpg" alt="The client review link at iPhone 13 width: a dress post with Ask for changes and Approve buttons" width="260">
</td>
</tr>
</table>

<sub>Screenshots from the clickable prototype in <a href="design/prototype/index.html"><code>design/prototype/index.html</code></a>, with fictional sample clients. Photos from <a href="https://unsplash.com">Unsplash</a>, used under the <a href="https://unsplash.com/license">Unsplash License</a>.</sub>

<details>
<summary><b>And under the hood</b></summary>
<br>

| | |
|---|---|
| 🏷️ **Brand library** | Crawls a client's website and extracts logo, colours, fonts and tone into a versioned brand kit; imports their photos and clips into a media library |
| 📄 **Brief intake** | Reads a client's brief from PDF, PowerPoint, Word or email, with a source for every field and a list of open questions |
| 🎨 **On-brand production** | Uses the client's photos where it can and generates the rest (OpenAI, Google Gemini, Higgsfield), composited into layout templates from the client's layout kit |
| 🔍 **Automated critic** | Checks every result against the brief and the brand, and retries within a strict limit |
| 🌏 **Languages** | Captions in English, Chinese, Malay or Tamil where a placement needs them |
| 📅 **Scheduling and publishing** | Scheduler exports, and Meta publishing (built, waiting on Meta's app review), only after a person presses Publish or Schedule |
| 🧭 **Planning workspace** *(in progress)* | An alignment step, then directions, strategy and calendar, each with a card you can edit, version, compare and regenerate |
| 🕵️ **Competitor analysis** *(in progress)* | Studies competitors' top Instagram posts and websites and shows where the white space is |
| 🎬 **Video** *(in progress)* | Short videos from finished pictures as background jobs; multi-shot reels are next |

</details>

<details>
<summary><b>All six screens at a glance</b></summary>
<br>
<img src="docs/images/collage.jpg" alt="Collage of six screens: operations console, a month of concepts, gate review, spend and budgets, assistant, and the client link on a phone">
</details>

<p align="right"><a href="#readme-top">back to top ↑</a></p>

## See it in action

<table>
<tr>
<td width="50%" valign="top"><b>Finals, then the client's view</b><br><img src="docs/images/demo-2-review.gif" alt="Animated demo: the finals screen, then the client review link where a post is approved"></td>
<td width="50%" valign="top"><b>The assistant proposes, you confirm</b><br><img src="docs/images/demo-3-assistant.gif" alt="Animated demo: the assistant panel opens and a proposed action is confirmed"></td>
</tr>
</table>

Prefer one video? [Watch the whole walkthrough (MP4, 22 seconds)](docs/images/demo.mp4). Or open [`design/prototype/index.html`](design/prototype/index.html) in a browser and click around yourself: no setup needed.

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

<details>
<summary><b>The five ideas that hold it together</b></summary>
<br>

1. **Artifacts, not a chain.** Immutable, typed outputs with full provenance: step, prompt version, model, inputs, cost and time.
2. **Deterministic orchestration.** An explicit state machine we own; human gates are states, not waiting processes.
3. **Single typed LLM calls.** Context in, structured output out, validated against a schema. Only three bounded loops exist.
4. **Prompts are versioned code**, promoted only after an evaluation on a golden set.
5. **Model quirks live in renderers**, so swapping a provider touches one function.

Read the [architecture overview](docs/architecture/overview.md) for the diagrams and the [ADR index](docs/adr/README.md) for every decision.

</details>

### Athena compared with the alternatives

| | Doing it by hand | Generic AI tools | **Athena** |
|---|---|---|---|
| Brand consistency | Depends on who is working that day | Re-explained in every prompt | **Brand library read once, injected into every step** |
| Client's own photos | Used, slowly | Usually ignored | **Proposed first; generation fills the gaps** |
| Text on images | Typed by a designer | Often misspelt by the image model | **Composited from layout templates** |
| Planning | Spreadsheets and decks | A chat per idea | **Strategy, calendar and captions approved before spending** |
| Cost control | Hours on a timesheet | A credit card and surprises | **Every call metered in USD, stopped by budgets** |
| Client approval | Email threads and screenshots | Not included | **Signed phone link, every answer tied to a version** |
| Who decides | People | The tool, one prompt at a time | **People, at every gate** |
| Audit trail | Folders | None | **Every artifact records its inputs, prompt, model and cost** |

<p align="right"><a href="#readme-top">back to top ↑</a></p>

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

> [!TIP]
> Just want to look around? Open [`design/prototype/index.html`](design/prototype/index.html) in a browser: a clickable prototype with fictional clients, no setup needed.

## Tech stack

![Python](https://img.shields.io/badge/Python_3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-E92063?logo=pydantic&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL_16-4169E1?logo=postgresql&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-000000?logo=nextdotjs&logoColor=white)
![React](https://img.shields.io/badge/React-20232A?logo=react&logoColor=61DAFB)
![shadcn/ui](https://img.shields.io/badge/shadcn%2Fui-000000?logo=shadcnui&logoColor=white)
![TanStack Query](https://img.shields.io/badge/TanStack_Query-FF4154?logo=reactquery&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-2EAD33?logo=playwright&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![DigitalOcean](https://img.shields.io/badge/DigitalOcean-0080FF?logo=digitalocean&logoColor=white)

<details>
<summary><b>Details by layer</b></summary>
<br>

| Layer | Tools |
|---|---|
| Core API and workers | Python 3.12, FastAPI, Pydantic, SQLAlchemy, Alembic, Procrastinate |
| Data | PostgreSQL 16 (state machine, queue, artifacts, row-level security), S3-compatible object storage |
| Web app | Next.js (static export), React, shadcn/ui, TanStack Query, generated TypeScript types and Zod schemas |
| AI providers | Anthropic, OpenAI, Google Gemini and Higgsfield, behind one metered gateway; routes and prices in config |
| Media | Headless Chromium for layout compositing, ffmpeg for video |
| Quality | pytest, ruff, pyright, ESLint, Vitest, Playwright with axe at desktop and iPhone sizes, gitleaks |
| Hosting | One container, a static site and a database, about $25 a month on DigitalOcean App Platform; anything that runs containers works |

</details>

<p align="right"><a href="#readme-top">back to top ↑</a></p>

## Roadmap

Athena is in **Phase 3** of the [roadmap](docs/roadmap.md). The code for Phases 0 to 3b is built; no phase has passed its exit criteria yet, because those need eval runs on the golden set and pilot clients. It is young software: expect changes, and read the ADRs before building on it.

- [x] Artifacts, state machine, metered AI gateway and versioned prompts
- [x] Named accounts, with optional Google sign-in, and row-level security
- [x] Brand library from a client's website, and brief intake from PDF, PowerPoint, Word and email
- [x] The client's own photos, generation, the critic and carousels
- [x] Review gates, planner, captions, operations console, assistant and publishing files
- [x] Client review link on a phone
- [x] Always-on calendars, four languages and layout kits
- [ ] Planning workspace: "this step only" reruns for research and posts *(started)*
- [ ] Competitor social analysis: reel breakdowns and ad-library adapters *(started)*
- [ ] Meta publishing live *(built; waiting on Meta's app review)*
- [ ] Multi-shot reels *(short videos from pictures are built)*
- [ ] Eval runs on the golden set, then the first pilot clients
- [ ] Feedback loop and productisation

See [Where we are](docs/roadmap.md#where-we-are-checked-2026-12-24) for the detail, and the [ADR index](docs/adr/README.md#progress) for how much of each decision is built.

## Contributing

**Athena is better with you.** Whether you write Python, TypeScript, HTML and CSS, prompts or docs, there is something here for you, and every contribution gets a careful review.

👉 **New here? Pick a [good first issue](https://github.com/olano-ai/athena/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)** or browse [help wanted](https://github.com/olano-ai/athena/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22).

| Area | Where to start | Good for |
|---|---|---|
| 🎨 Layout templates | Design a new post template family in [`layouts/base`](layouts/base) | HTML and CSS, no Python needed |
| 📮 Publishers | Add a scheduler or platform next to [`scheduler_csv` and `meta_graph`](services/core/athena/publishers) | Python |
| 🧪 Evals | Label the golden set or write graders in [`evals/`](evals/README.md) | Python, careful eyes |
| 🎬 Video | Multi-shot reels and reel breakdowns, next on the [roadmap](docs/roadmap.md) | Python, ffmpeg |
| 📱 Phone and accessibility | Every review screen must work at iPhone width and pass axe | TypeScript, React |
| 📝 Docs | Clearer setup steps, translated guides, or a fix to anything that confused you | Anyone |

How to begin:

1. Read the [contributing guide](CONTRIBUTING.md) and the short list of [rules in CLAUDE.md](CLAUDE.md#decision-making-rules-non-negotiable-unless-an-adr-supersedes-them).
2. Comment on an issue to say you would like to take it, or open one to propose something.
3. Fork, branch, and open a pull request. CI runs the same checks you can run with `pnpm run check`, and tests never call a paid provider.

Have a bigger idea, like a new provider or a new pipeline step? Propose it as an [ADR](docs/adr/template.md): the problem, the options, your choice and its consequences. That is how every part of Athena was decided.

<a href="https://github.com/olano-ai/athena/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=olano-ai/athena" alt="Contributors">
</a>

<details>
<summary><b>Star history</b></summary>
<br>
<a href="https://star-history.com/#olano-ai/athena&Date">
  <img src="https://api.star-history.com/svg?repos=olano-ai/athena&type=Date" alt="Star history chart" width="600">
</a>
</details>

## Community

- 💡 Questions, ideas and bugs: [open an issue](https://github.com/olano-ai/athena/issues/new/choose).
- 🔒 Security problems: report them privately, as described in [SECURITY.md](SECURITY.md).
- 🤝 Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).
- 🤖 Working with an AI coding agent? [CLAUDE.md](CLAUDE.md) is its guide to the repository, and a good summary for people too.

If Athena is useful to you, a ⭐ helps other agencies find it.

## Acknowledgements

- Sample photos in the prototype and screenshots come from [Unsplash](https://unsplash.com), used under the [Unsplash License](https://unsplash.com/license). The sample clients are fictional.
- Built on the shoulders of [FastAPI](https://fastapi.tiangolo.com), [Pydantic](https://docs.pydantic.dev), [PostgreSQL](https://www.postgresql.org), [Procrastinate](https://procrastinate.readthedocs.io), [Next.js](https://nextjs.org), [shadcn/ui](https://ui.shadcn.com), [TanStack Query](https://tanstack.com/query), [Playwright](https://playwright.dev), [Mermaid](https://mermaid.js.org) and [ffmpeg](https://ffmpeg.org).
- Decision records follow [MADR](https://adr.github.io/madr/). Badges by [Shields.io](https://shields.io).

## Licence

Athena is open source under the [MIT License](LICENSE). The AI and data services it calls have their own terms; you bring your own accounts and keys, and Athena never ships with any.

<p align="right"><a href="#readme-top">back to top ↑</a></p>
