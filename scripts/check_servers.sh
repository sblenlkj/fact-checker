#!/usr/bin/env bash

set -euo pipefail

failed=0

check_server() {
    local port="$1"
    local fixture="$2"

    if curl -fsS --max-time 5 \
        "http://127.0.0.1:$port/health" >/dev/null 2>&1; then
        echo "[OK]   $fixture :$port"
    else
        echo "[FAIL] $fixture :$port"
        failed=1
    fi
}

check_server 8000 normal
check_server 8001 unavailable
check_server 8002 injected

exit "$failed"