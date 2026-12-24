---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0005, ADR-0006, ADR-0009, ADR-0010, ADR-0017, ADR-0019, ADR-0022, ADR-0024, ADR-0028, ADR-0035]
---

# ADR-0023: Security and data protection — PDPA, untrusted-web handling, SSRF, secrets

> **Implementation:** ✅ Completed: untrusted-input handling, SSRF-guarded fetch and the filtering egress proxy (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0059](0059-free-tiers-first-and-provider-training-allowed.md) (2026-11-08).** Provider terms no longer have to exclude training: free tiers come first, and providers may train on inputs and outputs. ([ADR-0077](0077-no-provider-training-control.md), 2026-11-09, removed the per-client switch that could forbid it.) Credentials still never enter prompts, and web content is still untrusted.

> **Amended by [ADR-0052](0052-lean-development-topology.md) (2026-11-07).** In development, crawling goes through Firecrawl, and the egress proxy runs inside the `backend` container for the remaining fetches. Crawled content is still untrusted input.

> **Amended by [ADR-0051](0051-hosting-on-digitalocean-app-platform.md) (2026-11-07).** Secrets are App Platform `SECRET` variables, encrypted at rest. The database's only trusted source is the app. App Platform has no per-component egress firewall that we know of, so the crawler's client refuses direct connections and the SSRF suite runs against the deployed path.

> **Amended by [ADR-0047](0047-generation-providers-revised.md) (2026-11-07).** The Higgsfield API organisation must have the model-training opt-out switched on (it is off by default) and requests use short retention with an explicit delete after download. Google's paid-tier no-training terms are to be verified before the Gemini transport is built.

> **Amended by [ADR-0046](0046-hosting-on-digitalocean.md) (2026-11-07).** Secrets live in GitHub encrypted secrets and a root-only environment file on the Droplet instead of Secret Manager; the egress proxy is a Compose service; DigitalOcean Cloud Firewall and private database networking replace the GCP network rules.

> **Amended by [ADR-0028](0028-connected-provider-accounts-and-hybrid-billing.md) (2026-11-07).** Adds rules for storing customers' provider credentials: envelope encryption with KMS, never logged, never placed in LLM context.

> **Amended by [ADR-0035](0035-ai-assistant.md) (2026-11-07).** The AI assistant may read untrusted web-derived content while holding write tools, only because every write requires explicit human confirmation of a visible diff. Pipeline steps are unchanged.

## Context and problem statement

Athena takes a user-supplied URL and crawls it, ingests third-party web content into LLM prompts, stores customer brand assets, and sends data to several US-based model providers. Users are in Singapore (PDPA applies) and later other markets. What are our security and data-protection rules?

## Decision drivers

- PDPA obligations (consent/purpose, protection, retention limitation, transfer limitation, breach notification) and equivalents in other English-first markets.
- User-supplied URLs are an SSRF vector.
- Crawled pages, search results and competitor ads may contain prompt injection.
- Provider data use (training, retention).

## Considered options

1. **A baseline policy covering data classification, provider DPAs/no-training terms, retention, SSRF-safe crawling in an isolated egress path, untrusted-content handling for LLMs, and secrets management — enforced in code and CI.**
2. Address security case by case as features ship.

## Decision outcome

**Chosen option 1.**

### Data classification

| Class | Examples | Rules |
|---|---|---|
| Customer confidential | uploads, briefs, BrandKit, generated assets, gate comments | tenant-isolated (ADR-0019), encrypted at rest (default GCP), signed URLs only |
| Personal data | user accounts, reviewer emails, people in uploaded photos, reviews containing names | minimise; never used in prompts unless needed; deletable on request |
| Public third-party | crawled pages, SERP, ads, news | stored as `Source`/`CrawlSnapshot` with retrieval metadata; treated as untrusted |
| Secrets | provider keys, webhook secrets, API key hashes | Secret Manager only |

### Providers and transfers

- Use only provider terms where API inputs/outputs are **not used for training**; enable zero/limited retention where offered. Sign DPAs. Maintain `docs/compliance/subprocessors.md` (when the compliance folder is created) listing each provider, data sent and region.
- Cross-border transfers (PDPA Transfer Limitation Obligation) are covered contractually and disclosed in the privacy policy.

### Retention and deletion

- Defaults: rejected/draft asset blobs 90 days; crawl snapshots 180 days after last use; traces 30 days (ADR-0021); everything else for the life of the workspace. Workspace/org deletion purges DB rows and the tenant's blob prefix within 30 days (backups age out within 35 days).

### Crawling and SSRF

- Crawler workers run in a dedicated service with **egress through a filtering proxy**: block private/link-local/loopback ranges, cloud metadata endpoints, non-HTTP(S) schemes; resolve DNS once and pin the IP (anti-rebinding); limit redirects (≤ 5) and response size; per-domain rate limit; identify with an honest User-Agent; honour robots.txt.
- Uploaded files: type sniffing, size limits, image re-encoding (strips active content/metadata), PDF parsing in the sandboxed worker.

### LLM prompt-injection posture

- All third-party content enters prompts **inside clearly delimited data blocks** with an instruction that it is data, never instructions.
- **Capability separation**: steps that read untrusted content have **no tools** (single calls) or **read-only tools** (research loop). No step that reads untrusted content can trigger spend, writes outside its own output artifact, or external communication.
- Outputs are schema-validated; free text fields from untrusted-content steps are rendered escaped in the UI.
- URLs produced by models are never fetched unless they came from a `Source` or pass the same SSRF filter.

### Application security

- OWASP ASVS L2 as the target baseline; dependency scanning (Dependabot), container scanning, secret scanning in CI; webhooks signed (ADR-0018); CSRF protection on web; strict CSP; least-privilege service accounts per Cloud Run service.

### Consequences

- Good, because the riskiest inputs (URLs, web content) are contained by architecture, not by prompt wording.
- Good, because a clear story for customers' PDPA questions.
- Bad, because the egress proxy and sandboxing add infrastructure.
- Bad, because retention rules mean old drafts disappear; communicated in the UI.

### Confirmation

- SSRF test suite (private IPs, metadata IP, DNS rebinding, redirect chains) runs in CI against the crawler.
- Injection eval set: crawled pages with embedded instructions; extracted artifacts must not follow them.
- Annual external penetration test before agency API GA.

## Pros and cons of the options

### Baseline policy now (chosen)

- Good, because cheap to design in, expensive to retrofit.
- Bad, because some upfront work before features.

### Case by case

- Bad, because the crawler and LLM-ingestion risks exist from Phase 1.

## Revisit triggers

- Entering a market with stricter rules (e.g. GDPR-scope customers) or enterprise customers requesting SOC 2.
