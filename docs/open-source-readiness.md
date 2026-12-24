# Open-source readiness

Athena lives at `olano-ai/athena` (moved from a private repository on 2026-12-24, starting from one fresh commit). This page tracks what must be true before it is made public, so that a public copy never points at the agency's own keys, accounts or people. Started 2026-12-23.

## Principles

- **No keys in the repository, ever.** Provider keys, passwords and tokens live only in App Platform secrets, GitHub Actions secrets or the credential form in Settings (ADR-0028, ADR-0051, ADR-0053). The repository names the variables; it never holds their values. [docs/secrets.md](secrets.md) lists them.
- **No real people's contact details, and no special people.** Accounts live in each deployment's database: the first admin is made on the setup screen and invites the rest (ADR-0080). The email sender (`ATHENA_EMAIL_FROM`) is set per deployment and empty by default, so no email is sent until it is set.
- **Nothing paid runs on its own.** The `evals` and `live-smoke` workflows are manual-only and read repository secrets. A fork or a public copy has none, so those runs stop at "add the secret" and spend nothing. Pull requests from forks never receive secrets.
- **Tests and fixtures use reserved names.** Use `example.com`, `*.example` or `agency.example` addresses and obviously fake keys (`sk-test-…`, `re_test_…`).

## Done

| Item | Where |
|---|---|
| Removed the two admins' personal Gmail addresses from code defaults, tests and docs | `services/core/athena/config.py`, ADR-0045, ADR-0052, roadmap, `docs/secrets.md` |
| Replaced the shared staff account, the "working as" picker and the Google allow-list with named accounts: a first-run setup screen, invite and reset links, and Google only for people already on the team. Migration 0043 retires the shared account | ADR-0080, `athena/auth/`, `athena/api/routes_auth.py`, `routes_team.py`, the sign-in, set-password and Settings, Team pages |
| Neutral sample names (Ada, Sam) in the prototype and the main test fixtures | `design/prototype/index.html`, `services/core/tests/conftest.py`, `apps/web/e2e/` |
| Removed the agency's sending domain from the default email sender. `ATHENA_EMAIL_FROM` is empty by default, and email is sent only when it and a Resend key are both set | `services/core/athena/config.py`, `athena/tools/email.py`, ADR-0016, `config/providers.yaml` |
| The crawler's User-Agent no longer names the dev app's address | `athena/tools/fetch.py` |
| `ATHENA_EMAIL_FROM` is declared, without a value, in the App Platform spec | `infra/do/app.dev.yaml` |
| Added the MIT `LICENSE`, `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1), `SECURITY.md`, an installation guide, issue and pull request templates, outside-contributor steps in CONTRIBUTING.md, and `license` fields in every package manifest (2026-12-24) | `LICENSE`, `docs/installation.md`, `.github/`, `CONTRIBUTING.md` |
| Scanned the working tree and the full git history for key-shaped strings: none found. CI also runs gitleaks over the full history on every pull request | `.github/workflows/ci.yml` |

## Still to decide or do before going public

1. **Licence.** Done 2026-12-24: MIT, copyright "The Athena contributors".
2. **Git history.** Done 2026-12-24: the project moved to `olano-ai/athena` as a single fresh commit, so the old addresses and names in earlier commits are not in this repository. The original private repository keeps the full history.
3. **The live dev app address** is in the README, CONTRIBUTING.md and CLAUDE.md. It now needs a named account to get in (ADR-0080); remove the address from public docs if you would rather not publish it.
4. **`infra/do/app.dev.yaml`** deploys this repository's `main` to the agency's App Platform app. Keep it as the agency's deployment, or move it to a template (`app.example.yaml`) and keep the real spec private.
5. **Team names.** Done 2026-12-24: code, tests, docs, ADRs, the history note and the assistant prompt (`assistant.turn` 1.9) use roles ("the owner", "the content planner") instead of the founders' names. The GitHub account name stays in the repository address and in `deciders` and `owner` fields. Old commits and pull request titles still contain the names (see item 2).
6. **`docs/history/`** holds the conversation that started the project. Read it again before publishing, or drop it.
7. **Security reports and self-hosting.** Done 2026-12-24: [SECURITY.md](../SECURITY.md) and [docs/installation.md](installation.md). When the repository goes public, switch on **private vulnerability reporting** (Settings, Code security) so the "Report a vulnerability" button works, and give the Code of Conduct a contact address if the owner's GitHub profile has none.
