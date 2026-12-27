# Support

Thanks for using Athena. This guide explains how to get help and what details make a problem easier to reproduce.

## Before opening an issue

- Search the existing issues and pull requests for the same error or behaviour.
- Check the README and the documentation in the `docs` directory for setup and configuration guidance.
- Try the latest version of the project, in case the problem has already been fixed.

## Reporting a problem

Open a GitHub issue and include:

- The app, package, or service involved and the steps needed to reproduce the problem.
- Your operating system, your Node.js, pnpm, Python and uv versions, and how you installed or ran Athena. For reference, the repo expects Node.js 22 and pnpm 10.28.0, and `services/core` runs on Python 3.12 or newer with uv 0.11.32, which is the version pinned in CI, so it helps to say if yours differ.
- The behaviour you expected and what happened instead.
- Relevant logs, screenshots, or error messages, with passwords, tokens, API keys, and other secrets removed.

## Asking a question

For usage questions, open a GitHub issue with a clear title and enough context about your setup and goal. Please keep each issue focused on one question or problem.

## Security issues

Do not report security vulnerabilities in a public issue. Follow the process in `SECURITY.md` instead.

## Contributing

If you would like to propose a fix or improvement, see `CONTRIBUTING.md` and follow the `CODE_OF_CONDUCT.md`.
