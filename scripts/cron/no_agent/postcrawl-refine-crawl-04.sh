#!/usr/bin/env bash
set -uo pipefail
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="/tmp/cron_logs"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="$LOG_DIR/postcrawl-refine-04_${stamp}.log"

cd "$HERMES_HOME"
"$HERMES_HOME/venvs/no-agent-runtime/bin/python" \
  skills/rainevo/scripts/postcrawl_refine.py \
  --window crawl-04-post-market \
  >> "$LOG_FILE" 2>&1
rc=$?

if [ "$rc" -eq 0 ]; then
  # 成功静默
  exit 0
fi

echo "【ERROR】postcrawl-refine-crawl-04 失败 (exit=$rc), log=$LOG_FILE"
tail -20 "$LOG_FILE" 2>/dev/null || true
exit "$rc"
