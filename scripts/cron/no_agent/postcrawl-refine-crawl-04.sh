#!/usr/bin/env bash
set -uo pipefail
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="$LOG_DIR/postcrawl-refine-04_${stamp}.log"

# --- FINGERPRINT SKIP ---
FP_SCRIPT="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
FP_JOB_ID="postcrawl-refine-crawl-04"
if python3 "${HERMES_HOME}/scripts/cron/lib/fingerprint.py" check --job-id "$FP_JOB_ID" --script "$FP_SCRIPT" 2>/dev/null; then
  echo "[SKIPPED] fingerprint match, no change — $(date)" >> "$LOG_FILE"
  exit 0
fi
# --- END FINGERPRINT SKIP ---

cd "$HERMES_HOME"
"$HERMES_HOME/venvs/no-agent-runtime/bin/python" \
  scripts/postcrawl_refine.py \
  --window crawl-04-post-market \
  >> "$LOG_FILE" 2>&1
rc=$?

# --- UPDATE FINGERPRINT ---
python3 "${HERMES_HOME}/scripts/cron/lib/fingerprint.py" update --job-id "$FP_JOB_ID" --script "$FP_SCRIPT" --rc "$rc" 2>/dev/null || true
# --- END FINGERPRINT ---

exit "$rc"
