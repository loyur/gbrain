#!/usr/bin/env bash
set -uo pipefail

JOB_ID="retail-sentiment-a-share-1700"
JOB_NAME="A股散户情绪爬虫-晚间"
COMMAND_SHA256="713b49a11507b112a599f3bcd11d33a20c4a9d2339586e6519e1493a7d868c35"
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/${JOB_ID}_${stamp}.log"


start=$SECONDS
cd "$HERMES_HOME"
# 路径自检：避免 cd 偏移或脚本缺失时静默退出（2026-06-16 12:10 故障根因）
[ -f scripts/crawlers/retail_sentiment_a_share.py ] || { echo "缺少爬虫脚本: scripts/crawlers/retail_sentiment_a_share.py"; exit 2; }
PATH="/opt/homebrew/bin:/Users/loyuruan/.local/bin:$PATH" python3 scripts/crawlers/retail_sentiment_a_share.py --window evening >"$run_log" 2>&1
rc=$?

if [ "$rc" -eq 0 ]; then
  echo "job_id=$JOB_ID"
  echo "job_name=$JOB_NAME"
  echo "mode=no_agent"
  echo "log=$run_log"
  echo "started_at=$(date -Iseconds)"
  echo "finished_at=$(date -Iseconds)"
  echo "duration_seconds=${elapsed:-0}"
  echo "status=ok"
  echo "exit_code=0"
  echo "log_lines=$(wc -l < "$run_log" 2>/dev/null || echo 0)"
  echo "log_size_bytes=$(wc -c < "$run_log" 2>/dev/null || echo 0)"
  echo "--- output_tail ---"
  tail -n "${HERMES_CRON_TAIL_LINES:-20}" "$run_log"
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
