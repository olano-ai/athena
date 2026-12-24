---
status: Superseded by ADR-0080
date: 2026-11-07
deciders: [cchacons]
consulted: [content planner]
related: [ADR-0005, ADR-0016, ADR-0019, ADR-0023, ADR-0032, ADR-0033, ADR-0035, ADR-0042, ADR-0044, ADR-0046]
---

# ADR-0045: Staff authentication for the development stage — one shared account now, named Google accounts before client links

> **Implementation:** ➖ Superseded (checked 2026-12-24; kept in step with the [ADR index](README.md#index))

> **Superseded by [ADR-0080](0080-named-accounts-and-first-run-setup.md) (2026-12-24).** Athena is being prepared as open source. Every person now has a named account with their own password (Google optional), a fresh deployment makes its first admin on a setup screen, and admins add people with one-time invite links. The shared account, the "working as" picker and the Google allow-list variable are gone.

> **Amended by [ADR-0054](0054-brief-first-workflow-revision-rounds-and-two-ways-of-working.md) (2026-11-07).** Client share links are wanted early, so named Google sign-in for staff moves forward in the roadmap.

> **Amended by [ADR-0052](0052-lean-development-topology.md) (2026-11-07).** Google sign-in for named accounts is handled by the API, not Auth.js, because the web app is now a static site. The allow-list (`ATHENA_STAFF_GOOGLE_ACCOUNTS`) and the session table are unchanged.

> **Amended by [ADR-0051](0051-hosting-on-digitalocean-app-platform.md) (2026-11-07).** HTTPS comes from App Platform rather than Caddy, and the password hash and OAuth client secret are App Platform `SECRET` variables rather than entries in a `.env` file on a Droplet.

## Context and problem statement

ADR-0019 chose Clerk with organisations and social login for a SaaS; ADR-0032 narrowed sign-in to agency staff through Google Workspace. During the development stage only two people, the two founders, will use Athena, working side by side, and the product owner wants the simplest secure login possible: a shared account (`odysseus`) with a shared password. Named accounts come later, with the two founders' Google accounts as the first two admins. What is the authentication model now, what replaces it, and when must the switch happen?

## Decision drivers

- Two trusted users, one small team, and a hosted dev deployment (ADR-0046) that must not be open to the internet.
- Easy to implement: no identity vendor, no invitation flows, nothing to configure beyond a secret.
- Per-person audit trail is weakened by a shared account; this must be an explicit, time-boxed trade.
- Client reviewer links (ADR-0016) and internal review stages (ADR-0042) need real identities to mean anything.
- Replaceable: the session model must not change when named accounts arrive.

## Considered options

1. **Shared staff account now, named Google accounts next.** One local username and password for the dev stage; switch to Google sign-in with an email allow-list before the first client link or third user.
2. **Google sign-in from day one** with two allow-listed emails, using Auth.js.
3. **Clerk** (the ADR-0019 choice) with Google sign-in, organisations and invitations.
4. **No login**, rely on network restriction (IP allow-list or VPN) only.

## Decision outcome

**Chosen option 1**, because it is the least work that still keeps the deployment private, and it names the moment the shared account must end.

### Now: the shared account

- One account `odysseus` in the `user` table (ADR-0019's own tables remain), role `admin` and `approver` (ADR-0042), assigned to all client workspaces.
- Password set by the product owner; stored only as an **argon2id** hash in the deployment's secret store (ADR-0046), never in the repository, the issue tracker or chat. Rotation is a secret change plus restart; rotate at least monthly and immediately if either user suspects exposure.
- **Sessions**: server-side `session` table; a random 256-bit id in a `Secure; HttpOnly; SameSite=Lax` cookie; 12 h idle expiry, 7 day absolute; logout deletes the row. The core API (ADR-0018) validates the session; the web app forwards the cookie.
- **Login hardening**: HTTPS only (Caddy, ADR-0046); rate limit 5 attempts per 15 minutes per IP and per account, then a 15 minute lockout; constant-time hash verification; login attempts logged without the password. No self-service reset.
- **Attribution**: every write records `producer = human:odysseus`. The UI offers an optional **"working as"** picker (one of the two founders) stored in the session and copied into `provenance.extra.actor_note`; it is a courtesy label, not an authenticated identity, and the docs say so.
- **Disabled while shared**: client reviewer links (ADR-0016), the `client` review stage (ADR-0042), and user management (ADR-0044) are feature-flagged off, because they presume named staff identities.

### Next: named accounts

- Trigger: before the **first client reviewer link**, before a **third staff user**, or when either user asks, whichever comes first. Also a hard deadline: the end of roadmap Phase 2.
- **Google sign-in** with an **email allow-list** held in `config/auth.yaml`, not in code. The initial admins are the two founders' Google accounts, set in the deployment (`ATHENA_STAFF_GOOGLE_ACCOUNTS`), never in the repository. Further staff are added by an admin in the console (ADR-0044). When the agency's Google Workspace domain is in use, a domain restriction replaces the allow-list (ADR-0032).
- **Decision: Auth.js** (NextAuth) with the Google provider in the web app, issuing the same server-side session the API already validates, so nothing else changes. **Clerk is not used** (the owner chose Auth.js on 2026-11-07): one agency needs no organisations, invitations or per-user vendor pricing, and the `user` and `membership` tables stay ours.
- An admin creates the **Google Cloud OAuth client** (consent screen, authorised redirect URI on the deployed domain). Its client id and secret live in the deploy secrets (ADR-0046), never in the repository.
- Cutover: create named users, migrate workspace assignments, disable `odysseus`, rotate all secrets it could have seen. Past provenance keeps `human:odysseus` with its `actor_note`.

### Consequences

- Good, because the dev deployment is private within a day of work and needs no vendor.
- Good, because the switch is defined by events, not by someone remembering.
- Bad, because during the dev stage the audit trail cannot prove which person did what; the "working as" note is a convenience only. Accepted for two co-located users and no client access.
- Bad, because a shared password can leak through either user's devices or messages; rotation and never writing it down are the mitigations.
- Neutral, the session model is the same before and after, so the API and the assistant (ADR-0035, "acts as the signed-in user") do not change.

### Confirmation

- Tests: unauthenticated requests to every API route return 401; rate limiting and lockout behave as specified; the password hash never appears in logs or responses (canary in CI).
- Startup check: client links and the client review stage cannot be enabled while any shared account is active.
- Roadmap: Phase 2 exit includes "named Google accounts enabled, shared account disabled".

## Pros and cons of the options

### Shared account now, named accounts next (chosen)

- Good, because fastest and still private; a clear end date.
- Bad, because no per-person accountability meanwhile.

### Google sign-in from day one (Auth.js)

- Good, because real identities and audit from the start, and the chosen end state anyway.
- Bad, because OAuth client setup, consent screen and allow-list management before the first useful feature; the owner asked for the simpler path now.

### Clerk with Google sign-in

- Good, because organisations, invitations, MFA and a hosted user list come ready made.
- Bad, because a vendor and per-user cost for two to a handful of staff, and organisation features this one-agency tool does not need. Rejected by the owner in favour of Auth.js.

### Network restriction only

- Good, because zero application code.
- Bad, because home and mobile IPs change, a VPN is more setup than a login form, and nothing records who acted.

## Challenges to the brief

ADR-0019 and ADR-0032 assumed a managed identity provider from the start. This ADR defers it for the development stage at the product owner's request and sets the conditions for adopting it.

## Revisit triggers

- Any of the switch triggers above.
- A security incident involving the shared credential: switch immediately.
- Staff beyond the agency (freelancers): per-person accounts with client-scoped roles (ADR-0042).
