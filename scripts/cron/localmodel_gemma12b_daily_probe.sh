#!/usr/bin/env bash
set -euo pipefail

ROOT="${HERMES_WORKSPACE:-/Users/loyuruan/.hermes}"
LOG_DIR="$ROOT/logs"
mkdir -p "$LOG_DIR"
cd "$ROOT"

python3 scripts/localmodel_gemma12b_daily_probe.py "$@" \
  >>"$LOG_DIR/localmodel_gemma12b_daily_probe.log" 2>&1
