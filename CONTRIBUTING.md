# Working on Athena

This guide is for everyone who works in this repository: the maintainers, outside contributors, and Claude Code sessions (which also follow [CLAUDE.md](CLAUDE.md)). It explains how a change goes from an idea to `main` and a deployment, and the few rules that keep that safe.

Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md). Athena is released under the [MIT License](LICENSE); by contributing, you agree that your contribution is licensed under it too.

## Contributing from outside the team

Thank you for helping. You are welcome to fix bugs, improve the docs, add tests and build what the [roadmap](docs/roadmap.md) lists next.

1. **Start with an issue** for anything bigger than a typo, so we can agree on the approach before you spend time on it. Use the bug or feature form. **Security problems go to the Security tab, never a public issue** ([SECURITY.md](SECURITY.md)).
2. **Set Athena up on your machine** with the [installation guide](docs/installation.md), then the one-time setup below.
3. **Fork** the repository and work on a branch in your fork.
4. **Open a pull request** into `main` and fill in the template. The `ci` check runs on it; secrets are never given to pull requests from forks, so nothing paid can run.
5. **A maintainer reviews it.** We may ask for changes, and we merge once `ci` is green and the change fits the ADRs.

Good to know before you start:

- **Decisions come first.** Athena is built from Architecture Decision Records. Read [CLAUDE.md](CLAUDE.md#decision-making-rules-non-negotiable-unless-an-adr-supersedes-them) for the short list of rules, and the [ADR index](docs/adr/README.md). A change that goes against an accepted ADR needs a new ADR first (see [Decisions](#decisions-adrs) below).
- **No paid calls in tests.** Use the fakes and recorded responses ([Tests never spend money](#tests-never-spend-money)).
- **No real client data.** Use fictional businesses, `example.com` addresses and obviously fake keys.

## Where things are

| What | Where |
|---|---|
| Development app | None running at the moment: the old `athena-dev` app was deleted. [`infra/do/app.dev.yaml`](infra/do/app.dev.yaml) recreates it (see [Deployment on DigitalOcean](#deployment-on-digitalocean)) |
| Clickable prototype | [`design/prototype/index.html`](design/prototype/index.html): open it in a browser, no setup needed; fictional sample data only |
| Code and docs | https://github.com/olano-ai/athena |
| Decisions (ADRs) | [docs/adr/README.md](docs/adr/README.md) |
| Architecture diagrams | [docs/architecture/overview.md](docs/architecture/overview.md) |
| Build plan by phase | [docs/roadmap.md](docs/roadmap.md) |
| Visual direction for the UI | [design/README.md](design/README.md) |
| Hosting | DigitalOcean App Platform, app `athena-dev`, project "Athena", region Singapore |

Athena is in roadmap **Phase 3** (gates, console and pilots; see [Where we are](docs/roadmap.md)). The backend is in [`services/core`](services/core/README.md) and the web app in [`apps/web`](apps/web/README.md). To run them, follow the [installation guide](docs/installation.md).

## How a change goes live

```mermaid
flowchart LR
    branch["Create a branch"] --> commit["Commit<br/>local hooks run"]
    commit --> push["Push the branch"]
    push --> pr["Open a pull request"]
    pr --> ci{"ci check<br/>passes?"}
    ci -->|no| fix["Fix on the branch"] --> push
    ci -->|yes| merge["Merge into main"]
    merge --> deploy["App Platform deploys<br/>athena-dev automatically"]
```

The steps below are how the team works inside this repository. Outside contributors do the same from a fork.

1. **Branch.** Never work on `main`; GitHub rejects direct pushes to it. Name branches `<your-name>/<short-topic>`, for example `sam/always-on-calendar-copy`. Claude sessions use the branch they are given.
2. **Commit.** The local hooks run on every commit (see the setup below). If one fails, fix the problem and commit again. Do not bypass them with `--no-verify`.
3. **Push** the branch. Pushes also run the diagram and prototype checks.
4. **Open a pull request** into `main`. GitHub runs the `ci` check. It runs only the jobs your change can affect, in parallel. A change only to `docs/` or top-level Markdown files (README, CLAUDE.md, CONTRIBUTING.md) runs the quick checks (secrets, file hygiene, docs and ADR checks, diagrams) in about two minutes; prompts in `prompts/` count as code. A full run takes under ten minutes. Anything it does not recognise, and any change to CI, scripts or lockfiles, runs everything. A newer push cancels the run it replaces. Merges into `main` are not re-tested, because the pull request was already tested up to date. To run it by hand, use "Run workflow" on the Actions tab.
5. **Merge** once `ci` is green and the branch is up to date with `main`. GitHub blocks the merge otherwise; use the "Update branch" button if it asks.
6. **Deployment is automatic** while an `athena-dev` app is running: App Platform builds `main` and the app updates within about two minutes.

A pull request on its own deploys nothing. Only a merge into `main` changes a running deployment.

## One-time setup on your machine

You need Git, Python 3.12 or newer, [uv](https://docs.astral.sh/uv/), Node.js 22 and pnpm 10 (`corepack enable` installs the pnpm version the repository names).

```bash
git clone https://github.com/olano-ai/athena.git
```

```bash
cd athena
```

```bash
pip install pre-commit==4.3.0
```

```bash
pre-commit install
```

Install the JavaScript workspace (the web app, the shared packages and the repository checks) and the browser the checks use:

```bash
pnpm install
```

```bash
pnpm exec playwright install chromium
```

Run every check by hand at any time:

```bash
pnpm run check
```

The backend has its own setup notes in [services/core/README.md](services/core/README.md), and the web app in [apps/web/README.md](apps/web/README.md).

## What the checks do

| When | Check | What it catches |
|---|---|---|
| Commit and CI | Secrets (gitleaks) | API keys, tokens, passwords. CI scans the whole git history. |
| Commit and CI | Private keys, merge-conflict markers, YAML and JSON validity, files over 1.5 MB | Broken or dangerous files |
| Commit and CI | End of file, trailing spaces | Tidies files automatically; commit again after it fixes them |
| Commit and CI | Docs | Broken links, references to ADRs that do not exist, ADRs missing from the index or missing required sections |
| Push and CI | Diagrams | Mermaid diagrams that do not parse |
| Push and CI | Prototype | Errors, sideways scrolling and dead buttons in the prototype, at desktop and phone widths |
| Commit and CI | Python lint and format (ruff) | Style problems and common bugs in `services/core` |
| CI | Python types (pyright) and tests (pytest against PostgreSQL), backend image build | Type errors, broken behaviour, a backend that will not build |
| CI | Prompt versions | A prompt in `prompts/` changed without a version bump ([prompts/README.md](prompts/README.md)) |
| CI | Generated schemas | `packages/schemas-ts` out of step with the API's Pydantic models; run `pnpm gen:schemas` and commit |
| CI | Web app: ESLint, TypeScript, Vitest, static build, Playwright with axe at desktop and iPhone widths | Broken screens, type errors, accessibility failures, sideways scrolling on phones |

### Tests never spend money

CI and local test runs make no paid calls, so no test run can generate images or video (ADR-0020, ADR-0025):

- **Keys and network.** The test setup removes every provider key from the environment and refuses any real outbound request. Only localhost, the in-process test server and the reserved `.test` domain are allowed.
- **Fakes.** Providers are tested against fakes and recorded responses ("cassettes" in `services/core/tests/cassettes/`).
- **Refreshing a cassette** is a deliberate, paid command run by a person. For example, `uv run python scripts/record.py higgsfield` makes one draft clip for about US$0.50. Secrets are scrubbed; review the diff before committing it.
- **In the app.** Video defaults to the cheaper draft model, shows its price before anything is made, and is stopped by the client, campaign and agency budgets.

## Commits

- One logical change per commit, with a message that says what changed and why.
- Start the subject with a type: `docs:`, `docs(adr):`, `design:`, `ci:`, `feat:`, `fix:` or `chore:`. Keep it under about 72 characters, then a blank line and a short body.
- British/Singapore spelling in docs and user-facing copy ("colour", "humanise").
- No AI model names in commit messages, code or docs prose, except where configuration needs them.

Example:

```text
docs(adr): ADR-NNNN — client photo licensing

Record who may upload client photos, how rights are attested and how
long we keep them, so the media library can open to client uploads.
```

## Pull requests

- Title: what the change is, in plain words. For a new ADR: `ADR-NNNN: <title>`.
- Description: what changed, why, which ADRs it touches, and how you checked it.
- Keep pull requests small enough to review in ten minutes.
- Pull requests from outside the team need a maintainer's review before merging. Within the team, ask another maintainer to read any new or superseding ADR before merging.
- Merge with "Create a merge commit".

## Decisions (ADRs)

Write an ADR when you choose between real options that are hard to reverse or that other work depends on: a new vendor, a new artifact, a change to how runs, gates, money or data work, or anything that contradicts an existing ADR.

1. Copy [`docs/adr/template.md`](docs/adr/template.md) to `docs/adr/NNNN-short-title.md`, using the next free number.
2. Fill it in: the problem, the options you seriously considered, the choice and why, the consequences including the bad ones, how compliance is checked, and when to revisit it. Keep it readable in five minutes.
3. Add a row to the index in [docs/adr/README.md](docs/adr/README.md). The docs check fails if you forget.
4. Open a pull request. Set the status to `Accepted` with the date when you agree, then merge.
5. Accepted ADRs are not rewritten. To change one, write a new ADR that supersedes it, mark the old one `Superseded by ADR-NNNN`, and add a dated note at its top. Small additions go in as dated "Amended by" notes.

## Deployment on DigitalOcean

- **App:** `athena-dev` on App Platform, Singapore region, in the DigitalOcean project "Athena".
- **Address:** none at the moment. The previous `athena-dev` app was deleted; creating it again from the spec gives it a new `ondigitalocean.app` address, which belongs here once it exists.
- **Trigger:** every merge into `main` (`deploy_on_push`). Watch progress in the DigitalOcean console under Apps, athena-dev, Activity.
- **What it serves:** the lean development layout of [ADR-0052](docs/adr/0052-lean-development-topology.md), about $15 a month (checked 2026-11-07): the web app at `/` (a free static site), the API at `/api` and the step worker in one 1 GiB `backend` container, a `migrate` job that runs the database migrations before each deploy, an App Platform dev database, and the prototype at `/prototype/`.
- **Accounts:** a fresh deployment shows **Set up Athena** on its first visit; whoever deploys it creates the admin account straight away, then adds people in Settings, Team ([ADR-0080](docs/adr/0080-named-accounts-and-first-run-setup.md)). A locked-out admin gets a reset link from the backend console with `uv run python scripts/account_link.py <email>`.
- **Configuration:** [`infra/do/app.dev.yaml`](infra/do/app.dev.yaml) is the source of truth. Change it through a pull request, never by editing the app in the console. After the pull request merges, apply it with `uv run --with pyyaml python scripts/do_apply_spec.py infra/do/app.dev.yaml --apply` (without `--apply` it only validates and shows the monthly cost). The script keeps secret values already set on the app.
- **If a deploy fails:** the previous version stays live, and DigitalOcean emails the account owner. Fix it on a branch and merge again.
- **Production** (`athena-prod`) is created only once the agency has paying clients on Athena; until then `athena-dev` is the only environment ([ADR-0051](docs/adr/0051-hosting-on-digitalocean-app-platform.md)).

## Secrets and client data

- **Which API keys Athena needs, where to get them and where to paste them:** [docs/secrets.md](docs/secrets.md).
- Never commit keys, tokens, passwords or `.env` files. Secrets live as App Platform `SECRET` variables or in the credential form, never in the repo, an issue or chat.
- **If a secret is committed or pasted by mistake:** treat it as leaked. Revoke and replace it with the provider straight away, then tell the project owner. Deleting the commit is not enough, because git history keeps it.
- Passwords and invite links are never written into the repo, an issue or chat; send an invite link to the one person it is for ([ADR-0080](docs/adr/0080-named-accounts-and-first-run-setup.md)).
- Client data is confidential and covered by Singapore's PDPA ([ADR-0023](docs/adr/0023-security-and-data-protection.md)). The prototype uses fictional businesses on purpose. Do not put real client names, logos or photos into the repo or the public app without the client's permission.

## Working with Claude Code

- Claude sessions read [CLAUDE.md](CLAUDE.md) first and follow the same flow: a branch, commits through the hooks, a pull request, a green `ci`, then a merge.
- Ask for one clear outcome per session, for example "write the ADR for client photo licensing" or "add the brand library screen to the prototype".
- Read the pull request before you rely on it. Claude's summary is not a substitute for the diff.

## Who to ask

- **Questions and ideas:** open an issue.
- **Security problems:** the Security tab, as described in [SECURITY.md](SECURITY.md).
- **Conduct concerns:** see the [Code of Conduct](CODE_OF_CONDUCT.md).

The maintainers decide on ADRs and the roadmap.
