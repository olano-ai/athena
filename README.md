<a id="readme-top"></a>

<div align="center">

<img src="docs/images/banner.jpg" alt="Athena: on-brand social content, with a person in charge. Open-source AI studio for agencies, shown on a desktop and a phone" width="960">

### Turn a client's website, brief and photos into a month of on-brand posts.<br>Plan before you spend. Approve every step. Open source.

[![ci](https://github.com/olano-ai/athena/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/olano-ai/athena/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/github/license/olano-ai/athena?color=d4ff3f&labelColor=0a0a0a)](LICENSE)
[![GitHub stars](https://img.shields.io/github/stars/olano-ai/athena?style=flat&color=d4ff3f&labelColor=0a0a0a&logo=github)](https://github.com/olano-ai/athena/stargazers)
[![Forks](https://img.shields.io/github/forks/olano-ai/athena?style=flat&color=d4ff3f&labelColor=0a0a0a&logo=github)](https://github.com/olano-ai/athena/forks)
[![Contributors](https://img.shields.io/github/contributors/olano-ai/athena?color=d4ff3f&labelColor=0a0a0a)](https://github.com/olano-ai/athena/graphs/contributors)
[![Last commit](https://img.shields.io/github/last-commit/olano-ai/athena?color=d4ff3f&labelColor=0a0a0a)](https://github.com/olano-ai/athena/commits/main)
[![Open issues](https://img.shields.io/github/issues/olano-ai/athena?color=d4ff3f&labelColor=0a0a0a)](https://github.com/olano-ai/athena/issues)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-d4ff3f?labelColor=0a0a0a)](CONTRIBUTING.md)
[![Decisions: 80 ADRs](https://img.shields.io/badge/decisions-80%20ADRs-d4ff3f?labelColor=0a0a0a)](docs/adr/README.md)

[![Watch the demo](https://img.shields.io/badge/▶_Watch_the_demo-d4ff3f?style=for-the-badge&labelColor=0a0a0a&color=d4ff3f)](docs/images/demo.mp4)
[![Good first issues](https://img.shields.io/badge/🌱_Good_first_issues-0a0a0a?style=for-the-badge)](https://github.com/olano-ai/athena/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)
[![Star the repo](https://img.shields.io/badge/⭐_Star_Athena-0a0a0a?style=for-the-badge)](https://github.com/olano-ai/athena/stargazers)

[**30-second tour**](#-see-it-in-30-seconds) · [**Features**](#-features) · [**How it works**](#-how-it-works) · [**Quick start**](#-quick-start) · [**Roadmap**](#-roadmap) · [**Contribute**](#-contributing)

<img src="docs/images/demo-1-plan.gif" alt="Animated demo: the operations console, then a client's December concepts with a content calendar, and a concept being approved" width="880">

</div>

---

## 💡 Why Athena?

Small agencies make **hundreds of social posts a month** for clients who each have their own brand, photos, calendar and budget. General AI tools make one picture at a time and forget the brand between prompts. Athena treats content production as a **pipeline you can trust**:

| | |
|---|---|
| 🏷️ **It learns the brand once** | Website, logo, colours, fonts, tone and photos go into a brand library that every later step uses. |
| 🧭 **It plans before it spends** | Strategy, calendar and captions are approved *before* any image or video is paid for. |
| 📸 **It uses the client's own photos first** | Generation fills the gaps; text and logos are composited, never misspelt by an image model. |
| 🙋 **People stay in charge** | Nothing reaches a client or goes live without a person pressing the button. |
| 💵 **Every cent is visible** | Each AI call is metered in US dollars and checked against client, campaign and agency budgets. |

<div align="center">
<img src="docs/images/brief-to-posts.jpg" alt="Left: Athena has read a client's brief into nine fields, each with its source, plus open questions. Right: six on-brand post concepts for two fictional clients" width="960">
<br><sub>Illustration from the prototype: a brief read into fields with sources, and post concepts ready for review. Fictional clients.</sub>
</div>

<p align="right"><a href="#readme-top">back to top ↑</a></p>

## 🎬 See it in 30 seconds

<table>
<tr>
<td width="50%" valign="top"><b>1 · Read a client's brief</b><br><sub>PDF, PowerPoint, Word and email in; every field with its source, plus the questions to ask.</sub><br><img src="docs/images/demo-4-brief.gif" alt="Animated demo: Athena reads a client's brief and attachments into nine fields and three open questions"></td>
<td width="50%" valign="top"><b>2 · Review the finals, then the client's phone view</b><br><sub>An internal review first; the client sees only approved work.</sub><br><img src="docs/images/demo-2-review.gif" alt="Animated demo: the finals screen, then the client review link where a post is approved"></td>
</tr>
<tr>
<td width="50%" valign="top"><b>3 · Edit with AI, compare versions</b><br><sub>Ask for a change; see the cost before anything runs; keep the version you prefer.</sub><br><img src="docs/images/demo-5-edit-ai.gif" alt="Animated demo: asking for a new headline, applying the proposal, and comparing version 1 with version 2"></td>
<td width="50%" valign="top"><b>4 · Turn client feedback into decisions</b><br><sub>Paste the email or PDF; Athena proposes a decision per post, nothing saved until you confirm.</sub><br><img src="docs/images/demo-6-feedback.gif" alt="Animated demo: client feedback is read into proposed decisions for each post"></td>
</tr>
<tr>
<td colspan="2" align="center"><b>5 · The assistant proposes, you confirm</b><br><sub>Every change is a proposal with its price.</sub><br><img src="docs/images/demo-3-assistant.gif" alt="Animated demo: the assistant panel opens and a proposed action is confirmed" width="600"></td>
</tr>
</table>

<p align="center">▶ <a href="docs/images/demo.mp4"><b>Watch the full walkthrough (MP4, 22 seconds)</b></a> · or open <a href="design/prototype/index.html"><code>design/prototype/index.html</code></a> and click around yourself, no setup needed.</p>

## 🖼️ A month of posts at a glance

<div align="center">
<img src="docs/images/gallery.jpg" alt="Ten post concepts for two fictional clients: a bakery's croissants, kaya swirls, sourdough and a reel, and a fashion label's dresses, a carousel and a reel" width="960">
<br><sub>Post concepts from the clickable prototype, with fictional clients. Photos from <a href="https://unsplash.com">Unsplash</a>, used under the <a href="https://unsplash.com/license">Unsplash License</a>.</sub>
</div>

<p align="right"><a href="#readme-top">back to top ↑</a></p>

## ✨ Features

<table>
<tr>
<td width="50%" valign="top">
<h3>📈 Operations console</h3>
Every client on one screen: what needs a person, what is next, and the month's spend against budget.
<br><br><img src="docs/images/screenshot-console.jpg" alt="The operations console listing four fictional clients with what needs attention, next steps and spend bars">
</td>
<td width="50%" valign="top">
<h3>📄 Brief intake</h3>
Reads PDF, PowerPoint, Word and email attachments into a brief, with a source for every field and the open questions to send back.
<br><br><img src="docs/images/screenshot-brief.jpg" alt="What Athena found in a client's brief: objective, offer, audience and more, each with its source, next to three open questions">
</td>
</tr>
<tr>
<td width="50%" valign="top">
<h3>🗓️ A month of concepts</h3>
A content calendar with local moments, and concepts for single images, carousels, stories and reels, with captions written before anything is paid for.
<br><br><img src="docs/images/screenshot-concepts.jpg" alt="December concepts for a fictional bakery with a calendar strip and three concept cards">
</td>
<td width="50%" valign="top">
<h3>✅ Review gates</h3>
An internal review, then an optional client review. Variants show their quality checks, and text and logos are composited from layout templates.
<br><br><img src="docs/images/screenshot-review.jpg" alt="Finals for a fictional fashion label: two variants of a dress post with quality scores and size options">
</td>
</tr>
<tr>
<td width="50%" valign="top">
<h3>✏️ Edit with AI</h3>
Ask for a change in plain words. Athena says what it will cost first, then shows the new version next to the old one.
<br><br><img src="docs/images/screenshot-edit-ai.jpg" alt="Edit with AI: version 1 and version 2 of a post side by side, with the conversation that produced the change">
</td>
<td width="50%" valign="top">
<h3>📨 Client feedback</h3>
Feedback from email, PDF, meeting notes or the share link becomes a proposed decision for each post, with the quote it came from. Nothing is saved until you confirm.
<br><br><img src="docs/images/screenshot-feedback.jpg" alt="Proposed decisions from a client's email: approve one post, request changes on another, each with the quote it came from">
</td>
</tr>
<tr>
<td width="50%" valign="top">
<h3>💵 Spend and budgets</h3>
What each client and campaign has cost, by step and by who pays the provider. Budgets alert the team at 80%; at 100% paid work waits for an admin.
<br><br><img src="docs/images/screenshot-spend.jpg" alt="Spend and budgets table with spend per client broken down by step and funding account">
</td>
<td width="50%" valign="top">
<h3>📅 Schedule</h3>
A week of posts and reviews across every client, with captions to copy and posts to schedule once a person says so.
<br><br><img src="docs/images/screenshot-schedule.jpg" alt="The schedule: posts publishing today, and a week view of posts, review deadlines and plan runs for four fictional clients">
</td>
</tr>
<tr>
<td width="50%" valign="top">
<h3>💬 Assistant</h3>
Works through the same API as the signed-in person. Every change is a proposal with its cost; nothing happens until you confirm.
<br><br><img src="docs/images/screenshot-assistant.jpg" alt="The assistant panel explaining a concept choice and proposing two story variants with a Confirm button showing the price">
</td>
<td width="50%" valign="top">
<h3>🔁 Revision rounds</h3>
Each round keeps the client's comments and the versions that answered them; internal fixes don't count against the client.
<br><br><img src="docs/images/screenshot-rounds.jpg" alt="Revision rounds for a fictional campaign: one closed round, one open, and new client feedback waiting to be counted">
</td>
</tr>
</table>

### 📱 Built for the phone in your client's hand

<div align="center">
<img src="docs/images/phones.jpg" alt="Three phones: the operations console, a month of concepts, and the client review link with Approve and Ask for changes buttons" width="860">
<br><sub>Review screens, the client link and uploads must work at iPhone width and pass axe checks (ADR-0050).</sub>
</div>

<details>
<summary><b>And under the hood</b></summary>
<br>

| | |
|---|---|
| 🏷️ **Brand library** | Crawls a client's website and extracts logo, colours, fonts and tone into a versioned brand kit; imports their photos and clips into a media library |
| 🎨 **On-brand production** | Uses the client's photos where it can and generates the rest (OpenAI, Google Gemini, Higgsfield), composited into templates from the client's layout kit |
| 🔍 **Automated critic** | Checks every result against the brief and the brand, and retries within a strict limit |
| 🌏 **Languages** | Captions in English, Chinese, Malay or Tamil where a placement needs them |
| 📅 **Publishing** | Scheduler exports, and Meta publishing (built, waiting on Meta's app review), only after a person presses Publish or Schedule |
| 🧭 **Planning workspace** *(in progress)* | An alignment step, then directions, strategy and calendar, each with a card you can edit, version, compare and regenerate |
| 🕵️ **Competitor analysis** *(in progress)* | Studies competitors' top Instagram posts and websites and shows where the white space is |
| 🎬 **Video** *(in progress)* | Short videos from finished pictures as background jobs; multi-shot reels are next |

</details>

<p align="right"><a href="#readme-top">back to top ↑</a></p>

## 🧠 How it works

<div align="center">
<img src="docs/images/pipeline.png" alt="Pipeline: brief, brand library, plan, concepts, Gate 1 where a person approves, production, critic, Gate 2 for the team then the client, and publish" width="960">
</div>

Every step reads typed, versioned **artifacts** and writes new ones. The order of steps is a state machine stored in PostgreSQL, not decided by an LLM, so runs are resumable, auditable and cheap to repeat.

<details>
<summary><b>The same pipeline as a diagram, and the five ideas behind it</b></summary>
<br>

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
| Cost control | Hours on a timesheet | A credit card and surprises | **Every call metered in USD, checked against budgets** |
| Client approval | Email threads and screenshots | Not included | **Signed phone link, every answer tied to a version** |
| Who decides | People | The tool, one prompt at a time | **People, at every gate** |
| Audit trail | Folders | None | **Every artifact records its inputs, prompt, model and cost** |

<p align="right"><a href="#readme-top">back to top ↑</a></p>

## 🚀 Quick start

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

## 🧰 Tech stack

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

## 🗺️ Roadmap

Athena is in **Phase 3** of the [roadmap](docs/roadmap.md). The code for Phases 0 to 3b is built; no phase has passed its exit criteria yet, because those need eval runs on the golden set and pilot clients. It is young software: expect changes, and read the ADRs before building on it.

- [x] Artifacts, state machine, metered AI gateway and versioned prompts
- [x] Named accounts, with optional Google sign-in, and row-level security
- [x] Brand library from a client's website, and brief intake from PDF, PowerPoint, Word and email
- [x] The client's own photos, generation, the critic and carousels
- [x] Review gates, planner, captions, operations console, assistant and publishing files
- [x] Client review link, client feedback, revision rounds and Edit with AI
- [x] Always-on calendars, four languages and layout kits
- [ ] Planning workspace: "this step only" reruns for research and posts *(started)*
- [ ] Competitor social analysis: reel breakdowns and ad-library adapters *(started)*
- [ ] Meta publishing live *(built; waiting on Meta's app review)*
- [ ] Multi-shot reels *(short videos from pictures are built)*
- [ ] Eval runs on the golden set, then the first pilot clients
- [ ] Feedback loop and productisation

See [Where we are](docs/roadmap.md#where-we-are-checked-2026-12-24) for the detail, and the [ADR index](docs/adr/README.md#progress) for how much of each decision is built.

## 🤝 Contributing

> **Athena is built in the open, decision by decision, and there is a place for you in it.**

### Why contribute?

- 🎨 **Your work shows up on screen.** Templates, screens and captions you build are what agencies and their clients actually look at.
- 🧭 **Every decision is written down.** 80 short ADRs explain *why* the code is the way it is, so you can get your bearings in an evening.
- 🧪 **Nothing you run costs money.** Tests use fakes and recorded responses; CI never calls a paid provider.
- 🌏 **Real problems, real users.** Built for small agencies in Singapore, with four languages and phone-first review.
- 🤖 **Friendly to AI-assisted work.** [CLAUDE.md](CLAUDE.md) is a complete guide to the repository, for agents and for people.

### 🌱 Your first pull request in 15 minutes

1. **Pick an issue** below, or any [good first issue](https://github.com/olano-ai/athena/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22), and comment that you're taking it. Check it hasn't already got an open pull request.
2. **Fork and clone**, then open [`design/prototype/index.html`](design/prototype/index.html) to see the product in your browser.
3. **Make the change on a branch.** Docs and layout issues need no backend at all.
4. **Run the quick checks:** `python3 scripts/check_docs.py` for docs, or `pnpm install && pnpm run check` for everything.
5. **Open a pull request** into `main` and fill in the template. A maintainer reviews it; `ci` must be green.

| Issue | What you'll do | Area |
|---|---|---|
| [#2](https://github.com/olano-ai/athena/issues/2) | Design a new post template family | 🎨 HTML and CSS |
| [#3](https://github.com/olano-ai/athena/issues/3) | Add a Hootsuite bulk-schedule CSV format | 🐍 Python |
| [#4](https://github.com/olano-ai/athena/issues/4) | Write an eval grader for caption length | 🧪 Python |
| [#5](https://github.com/olano-ai/athena/issues/5) | Audit the concepts screen at iPhone width | 📱 TypeScript |
| [#6](https://github.com/olano-ai/athena/issues/6) | Add fix steps for an error message | 💬 TypeScript |
| [#7](https://github.com/olano-ai/athena/issues/7) | Write a short glossary | 📝 Docs |
| [#8](https://github.com/olano-ai/athena/issues/8) | Check the installation guide on a clean machine | 📝 Docs |
| [#9](https://github.com/olano-ai/athena/issues/9) | Add plain-text summaries under the diagrams | 📝 Docs |

<details>
<summary><b>🛠️ Bigger things you could build</b></summary>
<br>

| Idea | Where | Roadmap |
|---|---|---|
| A new publisher for a scheduler or platform | [`services/core/athena/publishers`](services/core/athena/publishers) | Phase 4 |
| Multi-shot reels and reel breakdowns | pipeline steps and `worker-media` | Phase 5 |
| Graders and labelled cases for the golden set | [`evals/`](evals/README.md) | Exit criteria for Phases 0–3 |
| More layout families for different industries | [`layouts/base`](layouts/base) | Phase 3b |
| A new provider, a new step or a new artifact | an [ADR](docs/adr/template.md) first: the problem, the options, your choice | Any |

</details>

Read the [contributing guide](CONTRIBUTING.md) and the short list of [rules in CLAUDE.md](CLAUDE.md#decision-making-rules-non-negotiable-unless-an-adr-supersedes-them) before your first change.

### 💛 Contributors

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

<p align="right"><a href="#readme-top">back to top ↑</a></p>

## 💬 Community

- 💡 Questions, ideas and bugs: [open an issue](https://github.com/olano-ai/athena/issues/new/choose).
- 🔒 Security problems: report them privately, as described in [SECURITY.md](SECURITY.md).
- 🤝 Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).

<div align="center">

**If Athena is useful to you, a ⭐ helps other agencies find it.**

</div>

## 🙏 Acknowledgements

- Sample photos in the prototype and screenshots come from [Unsplash](https://unsplash.com), used under the [Unsplash License](https://unsplash.com/license). The sample clients are fictional.
- Built on the shoulders of [FastAPI](https://fastapi.tiangolo.com), [Pydantic](https://docs.pydantic.dev), [PostgreSQL](https://www.postgresql.org), [Procrastinate](https://procrastinate.readthedocs.io), [Next.js](https://nextjs.org), [shadcn/ui](https://ui.shadcn.com), [TanStack Query](https://tanstack.com/query), [Playwright](https://playwright.dev), [Mermaid](https://mermaid.js.org) and [ffmpeg](https://ffmpeg.org).
- Decision records follow [MADR](https://adr.github.io/madr/). Badges by [Shields.io](https://shields.io).

## 📄 Licence

Athena is open source under the [MIT License](LICENSE). The AI and data services it calls have their own terms; you bring your own accounts and keys, and Athena never ships with any.

<p align="right"><a href="#readme-top">back to top ↑</a></p>

## Where to start

- New to Athena? Follow the [Quick start](#quick-start) section first.
- Want the product overview? Read [Features](#features) and [How it works](#how-it-works).
- Planning a contribution? Start with [CONTRIBUTING.md](CONTRIBUTING.md), then check the [architecture decisions](docs/adr/README.md) before changing a settled design.
