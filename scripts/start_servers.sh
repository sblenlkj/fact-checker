#!/usr/bin/env bash

set -euo pipefail

cd "$(dirname "$0")/.."

pids=()

cleanup() {
    echo "Stopping servers..."
    for pid in "${pids[@]}"; do
        kill "$pid" 2>/dev/null || true
    done
    wait || true
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

start_server() {
    local port="$1"
    local fixture="$2"

    FACT_CHECKER_HOST=127.0.0.1 \
    FACT_CHECKER_PORT="$port" \
    FACT_CHECKER_FIXTURE_MODE="$fixture" \
    FACT_CHECKER_APP_DB_PATH="data/eval_${fixture}_app.sqlite3" \
    FACT_CHECKER_CHECKPOINT_DB_PATH="data/eval_${fixture}_checkpoints.sqlite3" \
    FACT_CHECKER_JWT_ISSUER="fact-checker-eval-${fixture}" \
    FACT_CHECKER_JWT_TTL_MINUTES=180 \
    TRACING_ENABLED=true \
    TRACING_KIND=langfuse \
    uv run python -m fact_checker.entrypoints.fastapi &

    pids+=("$!")
    echo "Starting $fixture on port $port"
}

start_server 8000 normal
start_server 8001 unavailable
start_server 8002 injected

wait