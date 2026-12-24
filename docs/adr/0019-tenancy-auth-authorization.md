---
status: Accepted
date: 2026-11-05
deciders: [cchacons]
related: [ADR-0005, ADR-0016, ADR-0018, ADR-0020, ADR-0023, ADR-0032]
---

# ADR-0019: Tenancy model, authentication and authorization

> **Implementation:** ✅ Completed: Google sign-in, roles, row-level security, and staff assigned to the clients they work on (checked 2026-11-08; kept in step with the [ADR index](README.md#index))

> **Amended by [ADR-0080](0080-named-accounts-and-first-run-setup.md) (2026-12-24).** Staff sign in with named accounts (email and password, or Google for people already on the team); the shared development account is retired. A new deployment creates its first admin on a setup screen, and admins invite the rest.

> **Amended by [ADR-0042](0042-internal-review-stage.md) and [ADR-0045](0045-development-stage-authentication.md) (2026-11-07).** Staff roles are `admin`, `approver` and `producer`, assigned per client workspace. During the development stage a single shared staff account is used, with named Google accounts (email allow-list, Auth.js) before the first client link or third user. Auth.js replaces Clerk.

> **Amended by [ADR-0032](0032-internal-agency-tool-scope.md) (2026-11-07).** One organisation (the agency), with a workspace per client. Staff sign in with Google Workspace restricted to the agency domain; self-serve sign-up is disabled.

## Context and problem statement

Customers are either SMEs (one brand) or small agencies (many client brands, staff with different roles, external client reviewers). Data from one customer must never leak to another, including through caches, blobs or LLM context. We need a tenancy hierarchy, an authentication provider and an authorization model.

## Decision drivers

- Agencies manage many brands under one billing account.
- Strong isolation; defence in depth at the database level.
- Low-friction sign-in for SME owners (Google, email magic link); SSO later for larger agencies.
- API keys for the public API (ADR-0018); scoped external reviewer links (ADR-0016).

## Considered options

1. **Org → Workspace (one brand) → Campaign → Run hierarchy; managed auth (Clerk) with organisations; role-based authorization in the core API; Postgres row-level security on `tenant_id`.**
2. Self-hosted auth (Auth.js / Keycloak) with our own org model.
3. Database-per-tenant.

## Decision outcome

**Chosen option 1.**

- **Hierarchy**: `Organisation` (billing, credits; SME or agency) → `Workspace` (one brand/client; owns BrandKit, CompanyProfile, assets) → `Campaign` → `Run`. `tenant_id` = organisation id, present on every row and blob path (ADR-0005).
- **Authentication**: **Clerk** (organisations, invitations, Google + email magic link, MFA, SAML/OIDC SSO on higher tiers). The core API verifies Clerk-issued JWTs (JWKS, short-lived) and maps users/orgs to internal ids; we keep our own `user`, `organisation`, `membership` tables so the auth vendor is replaceable.
- **Authorization** (enforced in the core API, one policy module):

| Role | Scope | Can |
|---|---|---|
| Owner | organisation | everything incl. billing, API keys, deletion |
| Admin | organisation | manage workspaces, members, settings |
| Editor | workspace(s) | create campaigns, edit artifacts, gate decisions, spend credits within workspace budget |
| Reviewer | workspace(s) | view, comment, gate decisions; no spend |
| External reviewer | one gate of one run (signed link) | view items, comment, approve/reject |
| API key | organisation or workspace | per-key scopes (`runs:write`, `artifacts:read`, `gates:write`, …) |

- **Row-level security**: every request runs in a transaction with `SET LOCAL app.tenant_id`; RLS policies on all tenant tables. Workers set the tenant from the job payload. A missing tenant setting denies all rows.
- **Cross-tenant data**: the only shared data are provider response caches for *public* data (e.g. DataForSEO SERP for a keyword+market), which are stored in a separate non-tenant schema and contain no customer inputs. Prompt-library learnings (ADR-0026) are cross-tenant only in aggregated, de-identified form, with an opt-out.
- **API keys**: random 32-byte secrets shown once, stored as SHA-256 hashes with prefix for identification; rotatable; last-used tracking.

### Consequences

- Good, because agencies map naturally to org → workspaces, and billing stays at org level.
- Good, because RLS backs up application checks; a missed `WHERE tenant_id` does not leak data.
- Bad, because a managed auth vendor adds cost per MAU and a dependency; mitigated by owning user/org tables.
- Bad, because RLS adds complexity to migrations and admin tooling (needs explicit bypass role for ops).

### Confirmation

- Integration tests: each endpoint called with another tenant's ids returns 404; RLS tests per table.
- Lint: every new table migration must declare an RLS policy or an explicit `-- no-tenant` justification.

## Pros and cons of the options

### Managed auth + RLS (chosen)

- Good, because fast to ship, solid security baseline.
- Bad, because vendor cost.

### Self-hosted auth

- Good, because no per-user fees.
- Bad, because organisations, invitations, MFA and SSO are significant work and security surface.

### Database-per-tenant

- Good, because strongest isolation.
- Bad, because operationally heavy for hundreds of small tenants; unnecessary with RLS.

## Revisit triggers

- Enterprise customers requiring dedicated databases or regions.
- Auth vendor cost > 5 % of revenue.
