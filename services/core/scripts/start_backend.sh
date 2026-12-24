#!/usr/bin/env bash
# The one development container (ADR-0052): the egress proxy, the API and the step worker side by side.
# If any process exits, stop the others and exit non-zero, so App Platform restarts the container.
set -euo pipefail

# Fetches of untrusted URLs go through the filtering egress proxy on loopback (ADR-0023).
export ATHENA_EGRESS_PORT="${ATHENA_EGRESS_PORT:-8899}"
export ATHENA_EGRESS_PROXY="http://127.0.0.1:${ATHENA_EGRESS_PORT}"
python -m athena.egress.proxy &
egress=$!

procrastinate --app=athena.orchestration.queue.app worker &
worker=$!
uvicorn athena.api.app:app --host 0.0.0.0 --port 8080 --proxy-headers --forwarded-allow-ips '*' &
api=$!

trap 'kill -TERM "$egress" "$worker" "$api" 2>/dev/null; wait' TERM INT
wait -n "$egress" "$worker" "$api"
status=$?
echo "a backend process exited with status $status; stopping the container" >&2
kill -TERM "$egress" "$worker" "$api" 2>/dev/null || true
wait || true
exit 1
