#!/usr/bin/env bash
# Pre-deploy job (infra/do/app.dev.yaml): migrate the database, then sync prompts/ into the registry.
set -euo pipefail
alembic upgrade head
python -m athena.prompts.sync
python -m athena.storage.ensure
