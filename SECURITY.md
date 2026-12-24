# Security policy

Athena stores provider keys, client media and client data, so we take reports seriously and thank everyone who sends one.

## Reporting a vulnerability

**Please do not open a public issue, discussion or pull request for a security problem.**

Report it privately through GitHub: open the repository's **Security** tab and choose **Report a vulnerability**. Only the maintainers can see the report.

Include what you can of:

- what is affected (a route, a screen, a script, a workflow) and the commit or version you tested;
- the steps to reproduce it, or a short proof of concept;
- what an attacker could do with it.

Never include real keys, passwords, invite links or client data in a report. If you came across any while testing, say so and we will rotate them.

## What happens next

- We acknowledge the report within **5 working days**.
- We confirm or rule out the problem, agree a fix date with you, and keep you informed.
- We publish a GitHub security advisory once a fix is on `main`, crediting you unless you would rather not be named.

## Supported versions

Athena has no releases yet. Fixes go to the `main` branch only; run your deployment from a recent `main`.

## In scope

- The core API and workers in `services/core`, the web app in `apps/web` and the shared packages in `packages/`.
- Sign-in, sessions, invite and reset links, roles and the client review link ([ADR-0080](docs/adr/0080-named-accounts-and-first-run-setup.md), [ADR-0042](docs/adr/0042-internal-review-stage.md)).
- How provider credentials are encrypted and kept out of logs and LLM context ([ADR-0028](docs/adr/0028-connected-provider-accounts-and-hybrid-billing.md), [ADR-0053](docs/adr/0053-provider-credentials-and-model-choice-in-the-console.md)).
- Prompt injection from crawled pages, competitor posts or uploaded files that makes the assistant or a step act on its own ([ADR-0023](docs/adr/0023-security-and-data-protection.md)).
- The CI workflows and scripts in this repository.

## Out of scope

- Someone else's deployment: report it to whoever runs it.
- Vulnerabilities in third-party providers (OpenAI, Google, Higgsfield and others); report those to the provider.
- Findings that need a compromised admin account, physical access, or a modified client.
- Volumetric denial of service and automated scanner output without a working impact.

## Keeping your own deployment safe

- Set `ATHENA_SECRETS_KEY` once and keep it secret; it encrypts every provider key stored in the database.
- Keep `ATHENA_COOKIE_SECURE` on (the default) anywhere that is not your own machine.
- Create the first admin on the setup screen straight after the first deploy: until then, anyone who opens the app can create it.
- See [docs/secrets.md](docs/secrets.md) for every key and [docs/installation.md](docs/installation.md) for the rest of the configuration.
