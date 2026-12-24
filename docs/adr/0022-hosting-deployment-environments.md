---
status: Superseded by ADR-0046
date: 2026-11-07
deciders: [cchacons]
related: [ADR-0002, ADR-0004, ADR-0005, ADR-0018, ADR-0021, ADR-0023]
---

# ADR-0022: Hosting on GCP Singapore region, Cloud Run, Terraform, three environments

> **Implementation:** ➖ Superseded (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Superseded by [ADR-0046](0046-hosting-on-digitalocean.md) (2026-11-07).** Hosting moves to DigitalOcean Singapore: one Droplet with Docker Compose, Managed PostgreSQL, Spaces and Container Registry. The reasoning here (one cloud boundary, Singapore region, containers, Terraform) carries over.

## Context and problem statement

We need somewhere to run the web app, core API, workers (including headless browsers and ffmpeg), Postgres and object storage, close to Singapore users, with low ops overhead and a credible data-protection story.

## Decision drivers

- Latency and data location for the launch market (Singapore).
- Minimal ops for a small team; scale to near-zero when idle.
- Workers need Chromium (crawler, compositor), ffmpeg, OCR models — container-based compute.
- One cloud boundary for IAM, networking and secrets.

## Considered options

1. **Google Cloud, `asia-southeast1` (Singapore): Cloud Run for web, API and workers; Cloud SQL for PostgreSQL; Cloud Storage; Secret Manager; Terraform.**
2. AWS `ap-southeast-1`: ECS Fargate/App Runner, RDS, S3.
3. Vercel for Next.js + a managed Postgres (Neon/Supabase) + a container host for workers.

## Decision outcome

**Chosen option 1.**

- **Compute**: Cloud Run services — `web` (Next.js), `api` (FastAPI), `worker-default`, `worker-browser` (Chromium-heavy: crawling, compositing), `worker-media` (ffmpeg/OCR/image analysis). Workers run with CPU always allocated and min-instances ≥ 1 in prod (Procrastinate needs live connections), autoscaling on queue depth. Long jobs use Cloud Run jobs where a single task exceeds request limits.
- **Data**: Cloud SQL for PostgreSQL 16+ (HA in prod, PITR backups, private IP); Cloud Storage buckets per environment with uniform access, CMEK optional later, lifecycle rules (ADR-0005).
- **Secrets**: Secret Manager, accessed by workload identity; no secrets in env files or images.
- **Networking**: Serverless VPC connector for private DB access; **egress for crawler workers through a controlled NAT/proxy with SSRF filtering** (ADR-0023).
- **IaC & CI/CD**: Terraform for all infra; GitHub Actions builds images (Artifact Registry), runs tests/evals, deploys with Workload Identity Federation. Migrations run as a pre-deploy Cloud Run job.
- **Environments**: `dev` (shared, scaled to zero, recorded-fixture providers by default), `staging` (prod-like, real providers with low caps, golden-set nightly runs), `prod`. Separate GCP projects per environment.
- Gemini models are called via the Gemini API / Vertex AI; using Vertex in-region where feasible is a later optimisation, not a requirement.

### Consequences

- Good, because a single provider for compute, data, secrets and IAM, with a Singapore region.
- Good, because Cloud Run keeps idle cost low and handles container workloads with Chromium and ffmpeg.
- Bad, because Next.js on Cloud Run lacks some Vercel conveniences (preview deployments, edge caching out of the box); we add preview environments via GitHub Actions if needed.
- Bad, because some GCP lock-in (Cloud Run, Cloud SQL); mitigated by containers and Terraform.

### Confirmation

- All resources defined in `infra/` Terraform; drift detection weekly.
- No public IP on Cloud SQL; policy check in CI.

## Pros and cons of the options

### GCP Singapore (chosen)

- Good, because low-ops serverless containers, strong managed Postgres, Singapore region, natural fit with Gemini.
- Bad, because team familiarity may be higher with AWS.

### AWS Singapore

- Good, because broadest services and ecosystem.
- Bad, because more assembly (ECS/ALB/VPC) for the same result; no strong reason over GCP for this workload.

### Vercel + managed Postgres + worker host

- Good, because best Next.js DX.
- Bad, because three or four vendors, data spread across them, and cross-vendor networking to a private DB.

## Revisit triggers

- Expansion to a market with data-residency requirements outside Singapore — add regions.
- Cloud Run limitations for long-lived browser workers — move those workers to GKE Autopilot.
