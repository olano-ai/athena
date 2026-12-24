# Athena web app

The review board and operations console: Next.js with shadcn/ui, exported as a static site with no Next.js server ([ADR-0049](../../docs/adr/0049-web-ui-stack.md), [ADR-0052](../../docs/adr/0052-lean-development-topology.md)). Today it has the sign-in screen and a signed-in home; the console screens follow the prototype in [design/prototype](../../design/prototype/index.html).

## Rules

- Every API call goes through [`@athena/api-client`](../../packages/api-client), never `fetch` in a component.
- API types come from [`@athena/schemas-ts`](../../packages/schemas-ts), generated from the backend's Pydantic models. After changing an API model, run `pnpm gen:schemas` from the repository root and commit the result; CI fails if it is stale.
- Styles use the tokens in [`@athena/tokens`](../../packages/tokens) (from [design/README.md](../../design/README.md)), never client brand colours.
- Screens must work at iPhone width and pass the axe checks.

## Run it on your machine

Start the core API on port 8080 first (see [services/core/README.md](../../services/core/README.md)), then from the repository root:

```bash
pnpm install
```

```bash
pnpm --filter @athena/web dev
```

Open http://localhost:3000. In development, Next.js forwards `/api` to `http://127.0.0.1:8080`; set `ATHENA_DEV_API` to point elsewhere.

## Checks

```bash
pnpm --filter @athena/web lint
```

```bash
pnpm --filter @athena/web build && pnpm --filter @athena/web e2e
```

The browser tests run against the static export with the API mocked, at desktop and iPhone 13 sizes.
