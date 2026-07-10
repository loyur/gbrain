#!/usr/bin/env bash
set -uo pipefail

JOB_ID="crawl-ai-daily-0500"
JOB_NAME="AI内容爬虫-每日0500"
COMMAND_SHA256=""
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/${JOB_ID}_${stamp}.log"

start=$SECONDS
cd "$HERMES_HOME"
PATH="/opt/homebrew/bin:/Users/loyuruan/.local/bin:$PATH" \
  python3 scripts/crawlers/ai_daily_crawl.py >"$run_log" 2>&1
rc=$?

if [ "$rc" -eq 0 ]; then
  exit 0
fi

echo "job_id=$JOB_ID"
echo "job_name=$JOB_NAME"
echo "mode=no_agent"
echo "command_sha256=$COMMAND_SHA256"
echo "started_at=$(date -Iseconds)"
echo "finished_at=$(date -Iseconds)"
echo "duration_seconds=$((SECONDS - start))"
echo "exit_code=$rc"
if [ -s "$run_log" ]; then
  echo "--- output_tail ---"
  cat "$run_log"
else
  echo "output=(empty)"
fi
exit 0
