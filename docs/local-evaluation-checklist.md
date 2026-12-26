# Local evaluation checklist

Use this checklist before comparing Athena evaluation results between runs.

## Before the run

- Record the Git commit and confirm the working tree has no unrelated changes.
- Install workspace dependencies with pnpm.
- Copy any required example environment files and replace placeholder values locally.
- Confirm the app or service under `apps` or `services` starts without errors.
- Note the model, prompt version, dataset, and random seed where they apply.

## During and after the run

- Use the scripts documented in the relevant `package.json` or evaluation guide.
- Save the full command and the first error if the run fails.
- Compare results only with runs that used the same dataset and configuration.
- Remove API keys, customer data, and private prompts before sharing logs or outputs.
