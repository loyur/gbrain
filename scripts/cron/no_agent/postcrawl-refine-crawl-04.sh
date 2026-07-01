#!/usr/bin/env bash
set -uo pipefail
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="$LOG_DIR/postcrawl-refine-04_${stamp}.log"


cd "$HERMES_HOME"
"$HERMES_HOME/venvs/no-agent-runtime/bin/python" \
  scripts/postcrawl_refine.py \
  --window crawl-04-post-market \
  >> "$LOG_FILE" 2>&1
rc=$?


exit "$rc"
