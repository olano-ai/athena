# Athena core (Python)

The core API and the pipeline run engine. See [CONTRIBUTING.md](../../CONTRIBUTING.md) for how work is done, [docs/installation.md](../../docs/installation.md) for running the whole app, and [ADR-0004](../../docs/adr/0004-language-runtime-and-schemas.md), [ADR-0080](../../docs/adr/0080-named-accounts-and-first-run-setup.md) and [ADR-0052](../../docs/adr/0052-lean-development-topology.md) for the decisions behind it.

## What is here

| Path | What it is |
|---|---|
| `athena/api/` | FastAPI app; every route is under `/api` |
| `athena/auth/` | Named accounts (ADR-0080): argon2id passwords, invite and reset links, optional Google sign-in, server-side sessions, login throttling |
| `athena/db/` | SQLAlchemy engine and table definitions |
| `athena/orchestration/` | The run engine (ADR-0002): transition tables, the engine that applies them, the step runner with leases and heartbeats, the reaper, and the Procrastinate queue adapter |
| `athena/llm/` | The LLM gateway (ADR-0006): one typed call per step, routed by tier through `config/models.yaml`, one repair call on invalid output, fallback only on provider faults, every call metered. `quote_untrusted` wraps web content as quoted data (ADR-0023) |
| `athena/prompts/` | Prompt registry (ADR-0011): loads `prompts/` at the repository root, checks that changed prompts bump their version, and syncs them into the `prompt_version` table at deploy |
| `athena/tools/fetch.py` | SSRF-safe HTTP fetch (ADR-0023): public addresses only, the checked IP pinned, at most 5 redirects each re-checked, bodies capped |
| `athena/storage/` | Blob storage: content-addressed files in a private Spaces bucket (a local folder in development), shown through short-lived signed URLs |
| `athena/evals/` | The eval harness: suites, graders and the runner for the golden set in `evals/` at the repository root |
| `config/models.yaml` | Tier-to-model routing with prices and the date they were checked; empty until Phase 1 adds real providers |
| `athena/metering/` | The usage ledger and the client-month budget check (ADR-0020, ADR-0044) |
| `athena/artifacts.py` | Writes artifacts with provenance; artifacts are never updated |
| `athena/schemas/` | Pydantic models, the source of truth for artifacts and API payloads (type-checked strictly) |
| `migrations/` | Alembic migrations; artifacts and provenance are insert-only, enforced by a trigger |
| `scripts/account_link.py` | Prints a one-time password reset link for a person, for an admin who is locked out (ADR-0080) |
| `tests/` | pytest suite; needs a Postgres database |

## Run it on your machine

The quickest way is Docker: `docker compose -f infra/docker-compose.yml up --build` starts PostgreSQL, runs the migrations and starts the backend on port 8080, with files kept in a local volume. Without Docker:

You need [uv](https://docs.astral.sh/uv/) and PostgreSQL 16, with a database user and an empty database both called `athena`. On Linux (on macOS with Homebrew, use `psql postgres` in place of `sudo -u postgres psql`):

```bash
sudo -u postgres psql -c "CREATE ROLE athena LOGIN PASSWORD 'athena-local-only'" -c "CREATE DATABASE athena OWNER athena"
```

```bash
cd services/core
```

```bash
uv sync
```

```bash
export ATHENA_DATABASE_URL=postgresql://athena:athena-local-only@127.0.0.1:5432/athena
```

```bash
uv run alembic upgrade head
```

```bash
uv run uvicorn athena.api.app:app --reload --port 8080
```

Locally over plain HTTP, export `ATHENA_COOKIE_SECURE=false` before starting the server. On the first visit the web app shows **Set up Athena**: create the admin account there, then add everyone else from Settings, Team, which makes an invite link for each person (ADR-0080).

The API docs are then at http://127.0.0.1:8080/api/docs.

Pipeline steps run in a separate worker process:

```bash
uv run procrastinate --app=athena.orchestration.queue.app worker
```

## How the run engine works

- **State lives in our tables.** `pipeline_run` and `work_item` hold the state; `orchestration/definitions.py` holds the only legal moves, as `(state, event) -> (next state, steps to enqueue)`. Each move happens in one transaction that also appends a `run_event` and creates the `step_run` rows.
- **The queue only carries a step-run id.** Procrastinate delivers it to a worker; a lost or duplicate job does no harm, because the reaper resends lost ones and a step run can be claimed by one worker at a time.
- **A claim is a lease.** The worker moves the `step_run` from `queued` to `running`, bumps `attempt` and heartbeats. Every later write checks that attempt, so a worker that was given up for dead cannot overwrite the one that took over.
- **Paid calls are captured once.** A step names each external call with `ctx.call_key(...)`, which stays the same across retries, and records it with `ctx.meter(...)` straight after the call. The ledger ignores a key it already holds.
- **The reaper** (every 15 seconds) requeues steps whose heartbeat stopped or that ran past their timeout, gives up after `ATHENA_STEP_MAX_ATTEMPTS`, and resends queued steps whose job went missing.
- **The chaos test** (`tests/test_chaos.py`) runs real workers, kills them with SIGKILL in the middle of paid steps and restarts all of them once, then checks that every run completed and that the fake provider charged nothing twice.

## Checks

```bash
uv run ruff check . && uv run ruff format --check . && uv run pyright
```

The tests need a database of their own. Create it once, with the `athena` user from [Run it on your machine](#run-it-on-your-machine):

```bash
sudo -u postgres psql -c "CREATE DATABASE athena_test OWNER athena"
```

```bash
ATHENA_TEST_DATABASE_URL=postgresql://athena:athena-local-only@127.0.0.1:5432/athena_test uv run pytest
```

The tests drop and recreate the `public` schema of the test database, so never point them at a database you care about.
