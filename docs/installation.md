# Installing Athena

This guide gets Athena running on your own machine and then on your own server. For how to make and propose changes, see [CONTRIBUTING.md](../CONTRIBUTING.md).

Athena has three parts:

| Part | Where | What it is |
|---|---|---|
| Core API and step worker | [`services/core`](../services/core/README.md) | Python (FastAPI, SQLAlchemy, Procrastinate) on PostgreSQL 16. One container runs the API, the pipeline worker and a filtering egress proxy |
| Web app | [`apps/web`](../apps/web/README.md) | Next.js and shadcn/ui, exported as a static site that calls the API at `/api` |
| Prompts, layouts and config | `prompts/`, `layouts/`, `services/core/config/` | Versioned prompt files, the base layout library and the model and provider routing tables |

## Requirements

Both ways of running Athena need:

- **Git**
- **Python 3** to make the master key; any recent version will do for the quick start
- **Node.js 22** and **pnpm 10** for the web app. Run `corepack enable` once (with `sudo` if Node.js is installed system-wide); the first `pnpm` command then downloads the version the repository names, and may ask you to confirm

Then either:

- **Docker** with Compose v2 (`docker compose`), for the [quick start](#quick-start-with-docker), or
- **Python 3.12+** with [uv](https://docs.astral.sh/uv/getting-started/installation/) and **PostgreSQL 16**, to run [without Docker](#without-docker)

On Ubuntu 24.04, `apt` has Python 3.12 and PostgreSQL 16, but its Node.js is version 18, which is too old: install Node.js 22 from [nodejs.org](https://nodejs.org/en/download).

Last followed from start to finish on 2026-12-26, in a new Ubuntu 24.04 container with Python 3.12.3, uv 0.14.0, PostgreSQL 16.16, Node.js 22.24.0 and pnpm 10.28.0, and with Docker 29.10.2 and Compose 5.8.1. The macOS notes have not been tested.

Athena runs without any AI provider key: you can sign in, add clients and look around. Generating anything needs at least one provider key (see [Provider keys](#provider-keys)).

## Quick start with Docker

1. Get the code:

   ```bash
   git clone https://github.com/olano-ai/athena.git
   ```

   ```bash
   cd athena
   ```

2. Make a master key for the provider keys you will type into Settings later, and keep it in your shell:

   ```bash
   export ATHENA_SECRETS_KEY=$(python3 -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())")
   ```

   Print it with `echo $ATHENA_SECRETS_KEY` and keep the value somewhere safe, such as a password manager. Make it only once: `export` lasts until you close the terminal, so in a new terminal, export the **same value** again before step 3. Keys saved in the app cannot be read with a different one. Without any key, the app still runs, but Settings cannot store provider keys.

3. Start PostgreSQL, run the migrations and start the backend on port 8080:

   ```bash
   docker compose -f infra/docker-compose.yml up --build
   ```

   The first build downloads Chromium, fonts and ffmpeg, so it can take several minutes. The backend is ready when the log says `Uvicorn running on http://0.0.0.0:8080`. Ports 5432 and 8080 must be free: stop any PostgreSQL already running on your machine first.

4. In a second terminal, also in the `athena` folder, start the web app:

   ```bash
   pnpm install
   ```

   ```bash
   pnpm --filter @athena/web dev
   ```

5. Open http://localhost:3000. The first visit shows **Set up Athena**: create the admin account. Then add everyone else from **Settings, Team**, which makes a one-time invite link for each person ([ADR-0080](adr/0080-named-accounts-and-first-run-setup.md)).

The API's interactive docs are at http://localhost:8080/api/docs.

To stop, press Ctrl+C in both terminals. Your data stays in Docker volumes for the next start. `docker compose -f infra/docker-compose.yml down -v` deletes it, accounts and files included.

## Without Docker

Get the code as in step 1 above. Start PostgreSQL 16, then create a database user and an empty database, both called `athena`. On Linux:

```bash
sudo -u postgres psql -c "CREATE ROLE athena LOGIN PASSWORD 'athena-local-only'" -c "CREATE DATABASE athena OWNER athena"
```

With Homebrew on macOS, your own user is the database admin, so start the command with `psql postgres` instead of `sudo -u postgres psql`.

Install the backend:

```bash
cd services/core
```

```bash
uv sync
```

Set these variables. The last one is the master key from step 2 of the quick start: make it once, and use the same value every time.

```bash
export ATHENA_DATABASE_URL=postgresql://athena:athena-local-only@127.0.0.1:5432/athena
```

```bash
export ATHENA_COOKIE_SECURE=false
```

```bash
export ATHENA_SECRETS_KEY=<your master key>
```

Create the tables, load the prompts and start the API:

```bash
uv run alembic upgrade head && uv run python -m athena.prompts.sync
```

```bash
uv run uvicorn athena.api.app:app --reload --port 8080
```

Run the pipeline worker in a second terminal, in `services/core` with the same three variables set. Without it the app opens, but no step ever runs:

```bash
uv run procrastinate --app=athena.orchestration.queue.app worker
```

Steps that render layouts or join video shots also need Chromium and ffmpeg. Install ffmpeg with your system's package manager (`sudo apt install ffmpeg` or `brew install ffmpeg`), and Chromium from `services/core`:

```bash
uv run playwright install --with-deps chromium
```

On Linux, `--with-deps` also installs the system libraries Chromium needs, and asks for your `sudo` password. To check that rendering works, run `uv run python -m athena.renderers.smoke`: it prints one line for each layout template.

Then, in a third terminal in the `athena` folder (the repository root), start the web app and create the admin account as in steps 4 and 5 above.

## Configuration

Every setting is an environment variable starting with `ATHENA_`, read by [`services/core/athena/config.py`](../services/core/athena/config.py), which documents each one. Athena does not read a `.env` file: set them in your shell (without Docker) or in your host's settings.

With Docker Compose, a variable set in your shell does not reach the containers, except `ATHENA_SECRETS_KEY`. Name the others in a small override file, kept outside the repository, for example `~/athena-override.yml`:

```yaml
services:
  backend:
    environment:
      ATHENA_ANTHROPIC_API_KEY: ${ATHENA_ANTHROPIC_API_KEY:-}
```

Export the value in your shell, then start with both files:

```bash
docker compose -f infra/docker-compose.yml -f ~/athena-override.yml up --build
```

The settings you are most likely to set:

| Variable | Default | What it does |
|---|---|---|
| `ATHENA_DATABASE_URL` | a local database on port 54329 | PostgreSQL connection string |
| `ATHENA_SECRETS_KEY` | empty | 32 random bytes, url-safe base64. Encrypts provider keys saved in Settings ([ADR-0053](adr/0053-provider-credentials-and-model-choice-in-the-console.md)) and signs client review links |
| `ATHENA_COOKIE_SECURE` | `true` | Set `false` only on your own machine over plain HTTP |
| `ATHENA_PUBLIC_URL` | taken from the request | The app's public address, used for Google sign-in redirects |
| `ATHENA_LOCAL_BLOB_DIR` | `/tmp/athena-blobs` | Where files are kept when no object storage is set |
| `ATHENA_SPACES_KEY`, `ATHENA_SPACES_SECRET`, `ATHENA_SPACES_BUCKET`, `ATHENA_SPACES_REGION` | empty, `athena-dev-files`, `sgp1` | A private DigitalOcean Spaces (S3-compatible) bucket for files, so they survive a redeploy |
| `ATHENA_GOOGLE_CLIENT_ID`, `ATHENA_GOOGLE_CLIENT_SECRET` | empty | Adds **Sign in with Google** for people already on the team |
| `ATHENA_EMAIL_FROM`, `ATHENA_RESEND_API_KEY` | empty | Reminder emails; none are sent until both are set |
| `ATHENA_CLIENT_LINKS_ENABLED`, `ATHENA_PUBLIC_API_ENABLED`, `ATHENA_WEBHOOKS_ENABLED` | `false` | Client review links, the read-only public API and outbound webhooks; admins can also switch these in Settings |

Model choices, prices and provider routes live in YAML files under [`services/core/config/`](../services/core/config/), not in code. Check them against your providers before you rely on the prices shown in the app.

## Provider keys

Athena never ships with keys. Each deployment uses its own, either as environment variables or typed into **Settings** in the app, where they are encrypted with `ATHENA_SECRETS_KEY`. Settings labels a key that came from an environment variable "DigitalOcean", wherever you host. [docs/secrets.md](secrets.md) lists every key, where to get it and what it is used for.

To try the app cheaply, start with one text model key (Anthropic, Google AI Studio or OpenAI). Every paid call is metered in USD and stopped by the budgets you set in the app ([ADR-0020](adr/0020-cost-control-metering-credits.md), [ADR-0044](adr/0044-operations-console-budgets-and-cost-tracking.md)).

## Deploying your own

Athena was built to run on DigitalOcean App Platform for about $25 a month ([ADR-0051](adr/0051-hosting-on-digitalocean-app-platform.md), [ADR-0052](adr/0052-lean-development-topology.md)), but anything that runs a container, a static site and PostgreSQL 16 will do.

**On DigitalOcean App Platform:**

1. Fork this repository.
2. Copy [`infra/do/app.dev.yaml`](../infra/do/app.dev.yaml) to a new file, give the app your own name, and point every `github: { repo: … }` entry at your fork.
3. Create the app from that spec with DigitalOcean's command-line tool, [doctl](https://docs.digitalocean.com/reference/doctl/reference/apps/create/). App Platform needs access to your fork on GitHub first.

   ```bash
   doctl apps create --spec <your spec>
   ```

   Then generate the master key. This script updates an app that already exists, finding it by the `name` in the spec, and needs a DigitalOcean API token in `DIGITALOCEAN_ACCESS_TOKEN`. Use it for later changes to the spec too: it keeps the secrets already set.

   ```bash
   uv run --with pyyaml python scripts/do_apply_spec.py <your spec> --generate backend.ATHENA_SECRETS_KEY --apply
   ```

4. Set the provider keys you need as encrypted variables on the `backend` component, or type them into Settings after the first sign-in.
5. Open the app as soon as the first deploy finishes and create the admin account on the setup screen. Until someone does, anyone who opens the app can.

**Anywhere else**, run the same pieces:

- **Migrations** before each release: `scripts/migrate.sh` in the backend image (migrates, syncs prompts, makes sure the bucket exists).
- **Backend:** the image from `docker build -f services/core/Dockerfile .` (built from the repository root), listening on port 8080. It runs the API, the worker and the egress proxy together.
- **Web app:** `pnpm --filter @athena/web build` writes a static site to `apps/web/out`. Serve it so that `/api` goes to the backend on the same domain, because sign-in uses a same-site cookie.
- **HTTPS** in front of both, with `ATHENA_COOKIE_SECURE` left on.

## Running the checks

The diagram and prototype checks open a browser. Install it once, from the repository root, after `pnpm install`:

```bash
pnpm exec playwright install --with-deps chromium
```

Then:

```bash
pnpm run check
```

runs the docs, diagram, prototype and web checks. The backend's lint, type and test commands are in [services/core/README.md](../services/core/README.md#checks). Tests never call a paid provider: they run against fakes and recorded responses ([CONTRIBUTING.md](../CONTRIBUTING.md#tests-never-spend-money)).

## Glossary

Short definitions for the core terms you will meet in the code and ADRs:

| Term | Meaning |
|---|---|
| **Artifact** | A typed, versioned, immutable record produced or read by pipeline steps (such as a `Brief`, `BrandKit`, `Concept`, `Asset` or `ExportPackage`), stored with provenance ([ADR-0001](adr/0001-artifact-centric-pipeline-architecture.md)). |
| **State machine** | Athena's PostgreSQL-backed orchestrator (`pipeline_run`, `work_item` and `step_run`) that transitions runs between stages and enqueues stateless jobs on Procrastinate ([ADR-0002](adr/0002-orchestration-postgres-state-machine.md)). |
| **Gate** | A durable human approval pause in the run (concepts at Gate 1, finished assets at Gate 2). Each gate has an `internal` stage and an optional `client` stage after it, recorded per item ([ADR-0042](adr/0042-internal-review-stage.md)). |
| **Brand library** | Long-lived, versioned brand knowledge held per client workspace (`BrandKit`, `CompanyProfile`, `OfferingKit`s, audiences, competitors, claims and references), pinned by each run so campaigns stay reproducible ([ADR-0030](adr/0030-brand-library-and-offering-kits.md)). |
| **Layout kit** | A versioned set of HTML/CSS template families bound to brand tokens that the compositor renders onto plates. A base library lives in `layouts/base/` and each client pins or overrides its own kit ([ADR-0040](adr/0040-layout-kits.md)). |
| **Supplied media** | Client-provided photos or clips stored with rights attestations and used directly as first-class plates (`Asset.plate_source`) through the compositor instead of image generation ([ADR-0037](adr/0037-supplied-media-plates.md)). |
| **Funding source** | Who pays for a provider call: either the agency's own managed provider account or a client's connected account (API key or OAuth allowance), shown in estimates so no call is charged twice ([ADR-0028](adr/0028-connected-provider-accounts-and-hybrid-billing.md)). |
| **Spend and budget** | Internal USD cost metered from every provider call into `usage_event` using versioned price tables, checked against per-client-month and per-campaign `Budget` rows (replacing prepaid credits) to stop overspend ([ADR-0020](adr/0020-cost-control-metering-credits.md), [ADR-0044](adr/0044-operations-console-budgets-and-cost-tracking.md)). |

## Troubleshooting

| What you see | What to do |
|---|---|
| Sign-in works but you are signed out straight away | You are on plain HTTP with secure cookies: set `ATHENA_COOKIE_SECURE=false` locally, or use HTTPS |
| No setup screen, and you have no account | An admin already exists in that database. Print a reset link for that admin. With Docker: `docker compose -f infra/docker-compose.yml exec backend python scripts/account_link.py <email>`. Without: `uv run python scripts/account_link.py <email>` in `services/core`, with `ATHENA_DATABASE_URL` set. Put your app's address (`http://localhost:3000` locally) in front of the link |
| `address already in use` or `port is already allocated` when Compose starts | Something else is using port 5432 (often a PostgreSQL on your machine) or 8080: stop it and start again |
| `fe_sendauth: no password supplied` during the migrations | `ATHENA_DATABASE_URL` has no password in it: use the user and password you created in [Without Docker](#without-docker) |
| Pages load, but nothing you start ever finishes (without Docker) | The pipeline worker is not running: start it in its own terminal |
| Settings says keys cannot be saved | `ATHENA_SECRETS_KEY` is not set, or is not 32 bytes of url-safe base64. Often it was set in a terminal you have since closed: export the same value again and restart the backend |
| Uploaded files disappear after a redeploy | Files are on the container's disk; set the Spaces variables |
| The web app shows network errors in development | The backend is not on port 8080; start it, or set `ATHENA_DEV_API` to its address |
| A step stops with "add the key" | No provider key for that step; add one in Settings or as an environment variable |

Something else? Open an issue with the steps, what you expected and what happened (leave out keys and client data).
