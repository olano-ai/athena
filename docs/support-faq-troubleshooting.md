# Support FAQ and troubleshooting

This guide collects common questions and first checks for athena. It complements the README, CONTRIBUTING.md, and the documentation in this folder.

## Getting support

Search existing issues before opening a new one. Include the athena version or commit, your operating system, Node.js and pnpm versions, the command you ran, and the exact error text. For agent behaviour problems, add a short prompt, the expected result, and the actual result with customer data, API keys, and private campaign material removed.

For security concerns, follow SECURITY.md instead of posting details publicly.

## FAQ

### What does athena do?

Athena is a marketing agent that helps with research, strategy, content, creative work, and measurement across channels.

### Which tools does the repository use?

The workspace uses pnpm, as shown by `pnpm-workspace.yaml` and `pnpm-lock.yaml`. Use the package manager and scripts documented in the README and `package.json`.

### Where should prompts, layouts, and evaluations live?

Use the existing top-level folders: `prompts` for prompt material, `layouts` for layout work, `evals` for evaluation material, and `docs` for documentation. Follow nearby examples when adding files.

### Can I use real customer or campaign data in a bug report?

No. Replace it with a small synthetic example that shows the same problem. Never include API keys, access tokens, or private analytics exports.

## Troubleshooting

### Install fails

Confirm Node.js and pnpm versions, remove only generated dependency folders if the install is corrupted, then install again from the repository root. Include the first error line in a report, not only the final summary.

### A workspace package cannot be found

Run commands from the repository root unless the README says otherwise. Check that the package name matches `pnpm-workspace.yaml` and that dependencies were installed after the latest pull.

### Agent output is empty or off brief

Check the prompt, input files, and model or provider configuration. Try a smaller synthetic brief to isolate whether the problem is data size, missing context, or a provider error.

### Tests or evaluations fail

Re-run the single failing test or evaluation, note whether it also fails on a clean checkout, and include the command plus the first failure. Do not update snapshots or expected outputs until you understand the change.

### A generated asset looks wrong

Check source dimensions, layout constraints, and brand inputs. Save a redacted example and note the prompt and settings used so the result can be reproduced.
