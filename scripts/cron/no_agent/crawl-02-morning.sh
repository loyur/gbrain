#!/usr/bin/env bash
set -uo pipefail

JOB_ID='crawl-02-morning'
JOB_NAME='爬虫-早间'
COMMAND_SHA256='fdc115a9d91a64cc488192cbd19c4c816e55372d7298725175c371413c9e37e5'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/crawl-02-morning_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-crawl-02-morning.XXXXXX.sh")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc "mkdir -p /Users/loyuruan/.hermes/logs/system_crontab /Users/loyuruan/.hermes/run/crawler_cron && CRAWLER_SOURCES='zsxq jiuyan sina_finance eastmoney_report eastmoney_news fxbaogao jinfutou_zsxq' RUN_XUEQIU_STAGE=0 CRAWLER_TIMEOUT_SEC=180 CRAWLER_TIMEOUT_ZSXQ_SEC=420 CRAWLER_BROWSER_TIMEOUT_SEC=300 CRAWLER_SHELL_TIMEOUT_SEC=600 CRAWLER_FORWARD_TIMEOUT_SEC=300 CRAWLER_TIMEOUT_JINFUTOU_ZSXQ_SEC=900 CRAWLER_TIMEOUT_JIUYAN_SEC=360 /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/run_all_cron_launcher.sh crawl-02-morning"
HERMES_CRON_COMMAND
chmod +x "$cmd_file"


start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))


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
echo "log=$run_log"
echo "started_at=$(date -Iseconds)"
echo "finished_at=$(date -Iseconds)"
echo "duration_seconds=$elapsed"
echo "status=failed"
echo "exit_code=$rc"
if [ -s "$run_log" ]; then
  echo "--- output_tail ---"
  tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
else
  echo "output=(empty)"
fi
exit "$rc"
