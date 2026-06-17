#!/usr/bin/env bash
set -uo pipefail

JOB_ID='aa0a51e3-39e9-4772-9cdc-a6d77441a163'
JOB_NAME='爬虫-金斧头离峰补预处理'
COMMAND_SHA256='6dafc524beaffeb726969708bfd7828046c40b07b3f6627e0144a16ec3e2956d'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/aa0a51e3-39e9-4772-9cdc-a6d77441a163_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-aa0a51e3-39e9-4772-9cdc-a6d77441a163.XXXXXX.sh")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc "set -euo pipefail; mkdir -p /Users/loyuruan/.hermes/logs/system_crontab /Users/loyuruan/.hermes/run/crawler_cron; cd /Users/loyuruan/.hermes; echo HERMES_CRON_STARTED crawl-07-jinfutou-backfill log=/Users/loyuruan/.hermes/logs/system_crontab/crawl-07-jinfutou-backfill.log; set +e; JINFUTOU_AUTO_BACKFILL_PREPROCESS=1 JINFUTOU_AUTO_BACKFILL_LIMIT=500 SF_CRAWLER_PREPROCESS_ENABLED=1 /Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python /Users/loyuruan/.hermes/skills/SupremeFormless/data/crawlers/zsxq_jinfutou_browser_crawler.py --backfill-preprocess --limit 500 2>&1 | tee -a /Users/loyuruan/.hermes/logs/system_crontab/crawl-07-jinfutou-backfill.log; rc=${pipestatus[1]}; set -e; echo HERMES_CRAWLER_EXIT crawl-07-jinfutou-backfill rc=$rc at=$(date '+%Y-%m-%dT%H:%M:%S%z') | tee -a /Users/loyuruan/.hermes/logs/system_crontab/crawl-07-jinfutou-backfill.log; exit $rc"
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
