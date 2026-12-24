---
status: Accepted
date: 2026-11-07
deciders: [cchacons]
supersedes: [ADR-0046]
related: [ADR-0002, ADR-0005, ADR-0018, ADR-0021, ADR-0023, ADR-0025, ADR-0045, ADR-0049]
---

# ADR-0051: Hosting on DigitalOcean App Platform in Singapore, with Managed PostgreSQL and Spaces (supersedes ADR-0046)

> **Implementation:** ⏸ Postponed by the owner (2026-11-08): `athena-dev` live and the only environment; `athena-prod` waits until the agency has paying clients on Athena (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0080](0080-named-accounts-and-first-run-setup.md) (2026-12-24).** `ATHENA_STAFF_PASSWORD_HASH` and `ATHENA_STAFF_GOOGLE_ACCOUNTS` are no longer secrets of the app; accounts live in the database.

> **Owner's decision (2026-11-08).** Athena stays on `athena-dev` only: the build is finished and the brand evals run there. `athena-prod` is created only once the agency has paying clients on Athena and can afford it, not when pilots start. Its size is decided then; a lean layout like ADR-0052's is the first option to consider before this ADR's split layout.

> **Amended by [ADR-0052](0052-lean-development-topology.md) (2026-11-07).** Development runs a lean layout of about $25 a month: a static web app, one 1 GiB `backend` container for the API and all background work, and a dev database. The component table below is the production target.

## Context and problem statement

ADR-0046 put the development stage on a single Droplet running Docker Compose, and rejected App Platform from day one as more moving parts for two users. On 2026-11-07 the product owner directed that Athena use **DigitalOcean App Platform** instead. The agency's DigitalOcean account already runs several services, workers and jobs on App Platform, so the team knows its deploy model. How do Athena's web app, API, workers and supporting pieces map onto App Platform, and what changes for secrets, networking and observability?

## Decision drivers

- The owner's platform choice, and the team's existing App Platform experience.
- No servers to patch; managed TLS, deploys, rollbacks and restarts.
- Singapore region for latency and data location (ADR-0023).
- Workers need Chromium, ffmpeg, OCR and open-source image models (ADR-0047), and long-lived Postgres connections for Procrastinate (ADR-0002).
- Secrets encrypted at rest and never in the repository.

## Considered options

1. **App Platform**: one app per environment in `sgp`, components for web, API, workers and an internal egress proxy, a pre-deploy migration job, with Managed PostgreSQL and Spaces.
2. **One Droplet with Docker Compose** (ADR-0046).
3. **DigitalOcean Kubernetes (DOKS).**
4. **Hybrid**: App Platform for web and API, a Droplet for the browser and media workers.

## Decision outcome

**Chosen option 1**, the owner's choice, because it removes server operations entirely and matches how the agency already deploys.

### Components (one app per environment: `athena-dev`, later `athena-prod`)

| Component | App Platform type | Notes |
|---|---|---|
| `web` | service, public | Next.js (ADR-0049), Dockerfile build |
| `api` | service, public under `/api` and the webhook paths | FastAPI; health check; streamed responses for SSE and the assistant |
| `worker-default` | worker | LLM steps, research loop, orchestrator transitions, publishers, Procrastinate periodic jobs (reaper, reconciler, reminders) |
| `worker-browser` | worker | Chromium crawler and HTML/CSS compositor; the largest instance size |
| `worker-media` | worker | ffmpeg, OCR, cut-out and upscale models (ADR-0047) |
| `egress-proxy` | service, internal port only | SSRF-filtering proxy for crawler traffic (ADR-0023) |
| `migrate` | job, pre-deploy | Alembic migrations before each release |
| `prototype` | static site | the clickable prototype, until the web app replaces it |

- The **app spec in `infra/do/app.<env>.yaml` is the source of truth.** Changes go through a pull request and are applied from the repo; the console is for reading, not editing.
- Builds come from the GitHub repository with `deploy_on_push`: `athena-dev` follows `main`. Production will follow release tags, decided when `athena-prod` is created.
- Instance sizes are set per component in the spec, starting with the smallest that fits. Workers scale by instance count; per-provider concurrency stays in Postgres (ADR-0002).
- **Docker Compose remains for local development only**, using the same Dockerfiles.

### Data

- **Managed PostgreSQL** (16 or later) in `sgp1`, with the app as its only trusted source: no public access. The API uses the connection pool; workers use direct connections, because Procrastinate needs LISTEN/NOTIFY.
- **Spaces** in `sgp1`, one private bucket per environment, with ADR-0005's per-tenant layout and pre-signed URLs.

### Secrets, TLS and network

- Secret values are App Platform environment variables of type `SECRET`, encrypted at rest. They are set once through the console or API and never committed. The spec names them; it never holds plain values. This replaces ADR-0046's root-only `.env` file.
- TLS is automatic on the default `ondigitalocean.app` domain, and on a custom domain once the agency adds one. Caddy is no longer needed.
- The crawler reaches the internet only through `egress-proxy`. App Platform has no per-component egress firewall that we know of, so the rule is enforced in code: the crawler's HTTP client refuses direct connections, and the SSRF suite (ADR-0023) runs against the deployed path.
- Dedicated egress IP addresses, a paid add-on, are bought only if a provider requires allow-listing.

### Observability (amends ADR-0021)

- App Platform's own logs, deploy history and alerts cover deploy failures, crashes and restarts.
- OpenTelemetry from the code still goes to Grafana Cloud. Provenance in Postgres stays the durable record.

### The prototype today

`athena-dev` currently contains only the `prototype` static site, built from `design/prototype`. It is public on its default domain because App Platform static sites have no login. It holds fictional sample data only and asks search engines not to index it. The shared login (ADR-0045) arrives with the `web` and `api` components in Phase 0.

### Consequences

- Good, because there are no servers to patch, and TLS, deploys, rollbacks and restarts are managed.
- Good, because the team already runs this platform, so deploy habits carry over.
- Good, because secrets are encrypted platform variables rather than a file on a host.
- Bad, because cost grows per component, so a full stack costs more than one Droplet; sizes and counts are watched in the operations console's spend view.
- Bad, because there is less control than on a host: no persistent disk, fixed instance sizes for Chromium and the image models, and no network-level egress rules, so SSRF protection depends on code discipline and tests.
- Bad, because GPU work is unavailable on App Platform; if the open-source image models need a GPU, they move to a separate GPU host by a new ADR.
- Neutral, local development keeps Docker Compose, so developers run the same containers.

### Confirmation

- The live app spec matches `infra/do/app.<env>.yaml`; a weekly check compares them and reports drift.
- CI scans the spec files and fails if a secret value appears in them.
- The database's trusted sources list contains only the app.
- The SSRF suite passes against the deployed crawler path.
- Roadmap Phase 0 exit: a two-step fixture run survives a redeploy of the worker components with no duplicate metered calls.

## Pros and cons of the options

### App Platform (chosen)

- Good, because managed, familiar and simple to reason about.
- Bad, because higher cost per component, less control and no egress rules.

### One Droplet with Docker Compose

- Good, because the cheapest and with full control.
- Bad, because the agency would patch and secure a server, and one host is a single point of failure.

### DOKS

- Good, because the most control and room to grow.
- Bad, because Kubernetes is far more operations than a two-person team needs.

### Hybrid

- Good, because heavy workers would get host-level control.
- Bad, because two deployment models from the start.

## Challenges to the brief

None. ADR-0046's reasoning for DigitalOcean in Singapore stands; only the compute model changes.

## Revisit triggers

- Worker memory or CPU limits block Chromium, ffmpeg or the image models: move those workers to a Droplet or GPU host by a new ADR.
- App Platform cost for the full stack exceeds what one or two Droplets would cost by more than 2x at steady use.
- A security review requires network-level egress control for the crawler.

## More information

- Facts checked 2026-11-07 against the agency's DigitalOcean account through the API. App Platform offers the `sgp` region, and supports services, workers, pre-deploy jobs and static sites built from GitHub. The account allows three free static sites and uses one. Other platform details come from earlier knowledge; verify them against DigitalOcean's documentation before building the full app. These include `SECRET` environment variables, internal-only service ports, trusted sources for Managed PostgreSQL, and dedicated egress IPs.
