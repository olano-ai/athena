---
status: Accepted
date: 2026-12-24
deciders: [cchacons]
consulted: []
informed: []
supersedes: [ADR-0045]
related: [ADR-0016, ADR-0019, ADR-0032, ADR-0033, ADR-0035, ADR-0042, ADR-0044, ADR-0052, ADR-0053]
---

# ADR-0080: Named accounts with email and password, optional Google, invite links and a first-run setup screen (supersedes 0045)

> **Implementation:** ✅ Completed: per-person argon2id passwords, the setup screen while no active admin exists, one-time invite and reset links, Google sign-in only for people already on the team, Settings, Team to add people, change roles and switch accounts off, the shared account retired by migration 0043, and `scripts/account_link.py` for a locked-out admin (checked 2026-12-24; kept in step with the [ADR index](README.md#index))

## Context and problem statement

ADR-0045 gave the development stage one shared staff account, with a "working as" name picker and a Google allow-list of the two founders' addresses set in the deployment. Athena is now being prepared as open source. Anyone who deploys it must be able to sign in without our people, our addresses or a password hash made by hand, and the code must not treat any particular person specially. How does a fresh deployment get its first admin, and how does everyone else sign in?

## Decision drivers

- Generic: no names, addresses or accounts in code, defaults or migrations; nothing to configure before the first sign-in.
- One account per person, so the audit trail, the client review stage (ADR-0042) and the client link (ADR-0016) mean something.
- Works with no identity vendor and no email service: an admin can hand a link over in any channel.
- Small: keep the existing server-side sessions, the rate limit and the roles (ADR-0032, ADR-0033).
- A locked-out deployment can be recovered by the operator without touching the database by hand.

## Considered options

1. **Email and password per person, Google optional; first-run setup screen; invite and reset links made by an admin.**
2. **Google sign-in only**, with the first admin's address in an environment variable.
3. **First admin from environment variables** (`ATHENA_ADMIN_EMAIL` and a password hash), others invited.
4. **An identity vendor** (Clerk, Auth0) with its own invitations and resets.

## Decision outcome

**Chosen option 1**, because it needs nothing configured before the first sign-in, works on any deployment, and keeps sign-in inside the API we already own.

- **Accounts.** Each person is an `app_user` row: email (the username, stored lower case), display name, role (`admin`, `approver`, `producer`), active flag and an argon2id `password_hash` (null until they choose one). The shared `odysseus` account is deleted by migration 0043, or switched off where its history is still referenced.
- **First run.** While no active admin exists, `GET /api/auth/methods` says `setup_needed`, and the sign-in page shows **Set up Athena** instead: name, email and a password of at least 10 characters. `POST /api/auth/setup` makes that person an admin and signs them in. It is serialised with a Postgres advisory lock and refuses (409) once an active admin exists, so a second visitor cannot become admin too. **Whoever deploys Athena must open it straight away and create the admin.**
- **Adding people.** An admin adds a person in Settings, Team (email, name, role). Athena returns a one-time **invite link** (`/set-password/?token=…`), shown once for the admin to send. The person opens it, chooses a password and is signed in. The same button makes a **reset link** for someone who already has a password. Only the SHA-256 of a token is stored (`account_link`); a link expires after `ATHENA_ACCOUNT_LINK_DAYS` (default 7), works once, and a newer link for the same person ends the older ones. Setting a password ends that person's other sessions. There is no self-service "forgot password": the admin makes a reset link.
- **Google.** When `ATHENA_GOOGLE_CLIENT_ID` and `ATHENA_GOOGLE_CLIENT_SECRET` are set, the sign-in page also offers Google. It signs in only an active person whose email is already on the team; a stranger is refused and audited. There is no allow-list variable.
- **Changes and the last admin.** An admin renames a person, changes their role or switches their account off (`PATCH /api/team/{id}`); switching off ends their sessions. Any change that would leave no active admin is refused. The signed-in admin cannot switch themselves off from the page.
- **Attribution.** A session's actor note is the person's first name, so audit rows read `email (First name)`; `Me.working_as` carries the first name for greetings. The "working as" picker is gone.
- **Recovery.** `uv run python scripts/account_link.py <email>` in the backend console prints a reset link for an active person.
- **Client links.** No longer held back by the login; they stay off until an admin switches them on (ADR-0042).
- Removed: `ATHENA_STAFF_PASSWORD_HASH`, `ATHENA_STAFF_GOOGLE_ACCOUNTS`, `scripts/hash_password.py`, `scripts/disable_shared_account.py` and `PUT /api/auth/working-as`.

### Consequences

- Good, because a new deployment needs no secret or address before its first sign-in, and nothing in the code names a real person.
- Good, because every action is tied to one person, which unblocks the client review stage and client links.
- Good, because invites and resets need no email provider; the admin sends the link however they like.
- Bad, because a deployment is open to "first visitor becomes admin" until someone completes setup. Mitigated by doing it right after the first deploy and by the lock; an operator who misses it can delete the stray account in the database.
- Bad, because a link pasted into a chat is a credential for up to 7 days. Mitigated by one use, expiry, hashing at rest and a newer link ending older ones.
- Bad, because there is no self-service password reset; with one admin locked out, the operator runs the script.
- Neutral, sessions, the rate limit, roles and per-client assignment (ADR-0032) are unchanged.

### Confirmation

- `services/core/tests/test_auth.py`: login by email, wrong password and lockout, setup only while no admin exists (and 409 after), invite → set password → sign in once, reset ends old sessions, switching off ends sessions, the last admin cannot be removed, the shared account is gone.
- `services/core/tests/test_google_sign_in.py`: Google admits only active team members.
- `apps/web/e2e/sign-in.spec.ts` and `settings.spec.ts`: the setup screen, the invite page, a used link, adding a person and the one-time link, on desktop and iPhone widths with axe.

## Pros and cons of the options

### Email and password, Google optional, setup screen, invite links (chosen)

- Good, because it works on any deployment with nothing set up first.
- Good, because the invite link doubles as the reset link.
- Bad, because we own password storage (argon2id, rate limits, no plaintext anywhere).

### Google sign-in only

- Good, because no passwords to store.
- Bad, because every deployment must create a Google OAuth client before anyone can sign in, and the first admin's address goes into configuration.

### First admin from environment variables

- Good, because there is no window where the first visitor becomes admin.
- Bad, because the operator must make a password hash by hand, which was the hardest step of ADR-0045's setup, and the address lives in deployment config.

### An identity vendor

- Good, because invitations, resets and MFA come built in.
- Bad, because every deployment then needs a vendor account and keys, and the user tables stop being ours (the reason ADR-0045 rejected Clerk).

## Challenges to the brief

None. ADR-0045 planned named accounts; this ADR names how they arrive and drops the founders' addresses.

## Revisit triggers

- A deployment is taken over through the setup window: switch to option 3 for that deployment, or require a setup code printed in the logs.
- Staff ask for self-service password reset: add it once an email sender (ADR-0016's Resend) is configured.
- A client or the agency asks for multi-factor sign-in: add TOTP or rely on Google's.
- More than one agency shares a deployment: revisit with ADR-0019's tenancy.
