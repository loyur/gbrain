#!/usr/bin/env bash
set -uo pipefail

JOB_ID="github-ai-hotspots-1520"
JOB_NAME="GitHub AI热点爬虫"
COMMAND_SHA256="a1e8b8ac684f36635722da9be9e72a3d5c550be78981a09c70337eeb9e06422f"
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/${JOB_ID}_${stamp}.log"


start=$SECONDS
cd "$HERMES_HOME"
PATH="/opt/homebrew/bin:/Users/loyuruan/.local/bin:$PATH" python3 scripts/crawlers/github_ai_hotspots.py >"$run_log" 2>&1
rc=$?

if [ "$rc" -eq 0 ]; then
  # success: stdout 留空, scheduler 按"无输出"规则静默; 本地日志 $run_log 完整保留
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
exit "$rc"
