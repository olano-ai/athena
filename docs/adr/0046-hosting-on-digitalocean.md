---
status: Superseded by ADR-0051
date: 2026-11-07
deciders: [cchacons]
supersedes: [ADR-0022]
related: [ADR-0002, ADR-0005, ADR-0018, ADR-0021, ADR-0023, ADR-0025, ADR-0045]
---

# ADR-0046: Hosting on DigitalOcean Singapore — one Droplet with Docker Compose, Managed PostgreSQL and Spaces (supersedes ADR-0022)

> **Implementation:** ➖ Superseded (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Superseded by [ADR-0051](0051-hosting-on-digitalocean-app-platform.md) (2026-11-07).** The owner chose DigitalOcean App Platform instead of a Droplet. Components, managed TLS and encrypted platform secrets replace Docker Compose, Caddy and the root-only `.env` file. Managed PostgreSQL and Spaces in Singapore stay.

## Context and problem statement

ADR-0022 chose Google Cloud (Cloud Run, Cloud SQL, Cloud Storage, Secret Manager, Terraform, three environments) for a SaaS with autoscaling needs. The product owner wants Athena hosted on **DigitalOcean**. For the development stage the workload is two users, a handful of runs a day, and workers that need Chromium and ffmpeg. Which DigitalOcean products, in what shape, and what changes in the ADRs that referenced GCP services?

## Decision drivers

- Owner's platform choice; simple to run for a two-person team.
- Singapore region for latency and data location (PDPA, ADR-0023).
- Workers need containers with Chromium, ffmpeg and OCR models; Postgres with LISTEN/NOTIFY for Procrastinate (ADR-0002); S3-compatible blob storage with signed URLs (ADR-0005).
- Low fixed cost while idle; a path to scale without re-architecting.
- Secrets never in images or the repository.

## Considered options

1. **One Droplet running Docker Compose** (all services), plus **DO Managed PostgreSQL**, **DO Spaces** and **DO Container Registry**; GitHub Actions deploys; Terraform for the DO resources. Growth path to App Platform or DOKS.
2. **DO App Platform from day one**: one component per service, worker components from Dockerfiles, managed database and Spaces.
3. **Stay on GCP** (ADR-0022).
4. **Vercel for the web app + DigitalOcean for the rest.**

## Decision outcome

**Chosen option 1**, because a single Compose file is the simplest thing two people can run and debug, Managed PostgreSQL and Spaces remove the stateful operations, and the same containers move to App Platform or Kubernetes later.

### Topology (region `sgp1`)

```mermaid
flowchart TB
    users["Staff browsers"] -->|HTTPS| caddy
    subgraph droplet["Droplet (Docker Compose)"]
        caddy["caddy<br/>TLS, reverse proxy"]
        web["web (Next.js)"]
        api["api (FastAPI)"]
        wdef["worker-default"]
        wbrowser["worker-browser<br/>Chromium"]
        wmedia["worker-media<br/>ffmpeg, OCR"]
        egress["egress-proxy<br/>SSRF filter"]
    end
    pg[("Managed PostgreSQL<br/>private network")]
    spaces[("Spaces<br/>S3-compatible blobs")]
    registry["Container Registry"]
    gha["GitHub Actions<br/>build, test, deploy"]
    caddy --> web --> api
    api --> pg
    api --> spaces
    wdef --> pg
    wbrowser --> pg
    wmedia --> pg
    wdef --> spaces
    wbrowser --> spaces
    wmedia --> spaces
    wbrowser --> egress --> internet["Websites / Firecrawl"]
    wdef --> providers["LLM · image · video · data providers"]
    gha --> registry --> droplet
    api -.->|OTel| grafana["Grafana Cloud<br/>traces · metrics · logs"]
```

- **Droplet**: a general-purpose 4 vCPU / 8 GB Droplet to start (Chromium and ffmpeg are the memory users), Ubuntu LTS, Docker and Compose, automatic security updates, SSH keys only, DO **Cloud Firewall** allowing 80/443 from anywhere and 22 from allow-listed IPs. Weekly Droplet snapshot.
- **Compose services**: `caddy` (automatic Let's Encrypt TLS, HTTP→HTTPS, security headers), `web`, `api`, `worker-default`, `worker-browser`, `worker-media`, `egress-proxy` (ADR-0023's SSRF filter), each from an image in the registry. Workers scale by `replicas` in Compose; per-provider concurrency stays in Postgres (ADR-0002).
- **Managed PostgreSQL** (version 16+), smallest HA-capable plan when pilots start, private networking (VPC) only, daily backups with point-in-time recovery, connection pooling for the API. Procrastinate's LISTEN/NOTIFY needs direct connections for workers; the pool is for the API.
- **Spaces** (S3-compatible) per environment: `athena-<env>-artifacts`, private, with the per-tenant prefix layout of ADR-0005 (`t/<tenant_id>/blobs/sha256/…`; the `gs://` scheme becomes `s3://`), pre-signed URLs from the API, lifecycle rules per ADR-0023. Spaces CDN off for private objects.
- **Container Registry** for images; GitHub Actions builds on push, runs the PR test lanes (ADR-0025), pushes images, then deploys over SSH with `docker compose pull && docker compose up -d`; migrations run as a one-off `api` command before `up`.
- **Secrets**: GitHub encrypted secrets are the source; deploy writes a root-only `.env` on the Droplet; containers read environment variables; nothing in images or the repository. The shared staff password hash (ADR-0045), provider keys and the Spaces keys live there. Provider credentials of clients (ADR-0028) are envelope-encrypted in Postgres with a key from the same secret store (no cloud KMS at this stage; revisit when client connections ship).
- **Environments**: `dev` (this Droplet, recorded-fixture providers by default) and `prod` (a second Droplet and database when pilot clients start). `staging` is added when the live smoke suite (ADR-0025) needs it. Separate DO projects per environment.
- **Infrastructure as code**: Terraform with the DigitalOcean provider for Droplet, firewall, VPC, database, Spaces, registry and DNS; the Compose file is the service definition. Drift check weekly.

### Growth path

- When one Droplet is the bottleneck (queue latency p95 > 5 s, ADR-0002's trigger) or when uptime needs exceed a single host: move the same images to **App Platform** (web and API as services, workers as worker components) or to **DOKS** with a Compose-to-Kubernetes conversion. The database and Spaces stay. No application change.

### Amendments to other ADRs

- ADR-0005: blob URIs are `s3://` on Spaces; everything else unchanged.
- ADR-0021: OpenTelemetry exports to a **Grafana Cloud** free tier (traces, metrics, logs) instead of Cloud Trace; Langfuse self-hosting is deferred (it needs ClickHouse); during the dev stage LLM call inspection uses the OTel traces plus the provenance tables, and Langfuse Cloud may be adopted once a data-processing agreement is checked. Sentry unchanged.
- ADR-0023: Secret Manager → GitHub secrets plus Droplet `.env`; egress proxy runs as a Compose service; Cloud Firewall replaces VPC connector rules; database encrypted at rest by DO.
- ADR-0022 is superseded in full.

### Consequences

- Good, because the whole system is one `docker compose up` for two people, with managed Postgres and object storage.
- Good, because fixed monthly cost is low and predictable (one Droplet, one database, Spaces).
- Bad, because a single Droplet is a single point of failure and has no autoscaling; acceptable for internal use, and the growth path is defined.
- Bad, because secrets management is a file on a host rather than a managed vault; mitigated by root-only permissions, SSH from allow-listed IPs, and rotation.
- Bad, because less managed observability than GCP; Grafana Cloud covers traces and dashboards, and provenance stays the durable record.
- Neutral, GCP lock-in is replaced by DigitalOcean lock-in; both are contained by containers and Terraform.

### Confirmation

- Terraform describes every DO resource; a weekly plan shows no drift.
- CI: images build and the Compose stack starts in CI with fixture providers (smoke); no secret in any image layer (scan).
- Firewall policy check: database has no public endpoint; Droplet exposes only 80, 443 and restricted 22.
- Roadmap Phase 0 exit: a two-step fixture run survives a `docker compose restart` of workers with no duplicate metered calls.

## Pros and cons of the options

### Droplet + Compose + managed data (chosen)

- Good, because simplest to operate and cheapest at this scale.
- Bad, because single host; manual scaling.

### App Platform from day one

- Good, because managed deploys, scaling and TLS per component.
- Bad, because more components to configure for two users, higher cost per component, and less control over worker memory for Chromium and ffmpeg.

### Stay on GCP

- Good, because ADR-0022 was already designed, with Cloud Run autoscaling.
- Bad, because not the owner's platform; more services than this stage needs.

### Vercel + DigitalOcean

- Good, because best Next.js developer experience.
- Bad, because two vendors and cross-vendor networking to a private API for a tool with two users.

## Challenges to the brief

None beyond the owner's platform change. ADR-0022's reasoning (one cloud boundary, Singapore region, containers) still holds; the vendor changes.

## Revisit triggers

- Queue latency or worker memory limits on one Droplet; uptime needs for pilot clients: App Platform or DOKS.
- Client connected accounts ship (ADR-0028): adopt a KMS-backed key for credential encryption.
- Data-residency or compliance demands DigitalOcean cannot meet in Singapore.

## More information

- Vendor facts (checked 2026-11-07 via secondary sources, verify before building): DigitalOcean offers the `sgp1` region with Droplets, Managed Databases for PostgreSQL (with VPC networking, daily backups and PITR), Spaces object storage with an S3-compatible API and pre-signed URLs, Container Registry, Cloud Firewalls and App Platform with Dockerfile-based worker components. Grafana Cloud has a free tier with OTLP ingestion.
