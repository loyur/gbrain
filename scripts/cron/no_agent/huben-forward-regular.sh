#!/usr/bin/env bash
set -uo pipefail

JOB_ID='huben-forward-regular'
JOB_NAME='虎贲发帖-常规轮'
COMMAND_SHA256='ad9a7c8bba5df00596a719ec5ed3a61a79ee4801f7e18c09891b2d66a220521a'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/huben-forward-regular_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-huben-forward-regular.XXXXXX.sh")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc "set -o pipefail; mkdir -p /Users/loyuruan/.hermes/logs/system_crontab && FORWARD_ZSXQ_LIMIT=25 FORWARD_ZSXQ_DELAY_SECONDS=30 FORWARD_ZSXQ_JITTER_SECONDS=5 FORWARD_JIUYAN_LIMIT=5 FORWARD_JIUYAN_DELAY_SECONDS=60 FORWARD_JIUYAN_JITTER_SECONDS=5 /bin/bash /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/run_forward_zsjx.sh 2>&1 | tee -a /Users/loyuruan/.hermes/logs/system_crontab/huben-forward-regular.log"
HERMES_CRON_COMMAND
chmod +x "$cmd_file"

echo "job_id=$JOB_ID"
echo "job_name=$JOB_NAME"
echo "mode=no_agent"
echo "log=$run_log"
echo "started_at=$(date -Iseconds)"

start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))

echo "finished_at=$(date -Iseconds)"
echo "duration_seconds=$elapsed"
if [ "$rc" -eq 0 ]; then
  echo "status=ok"
  echo "HERMES_CRON_OK $JOB_ID"
else
  echo "status=failed"
  echo "exit_code=$rc"
fi
if [ -s "$run_log" ]; then
  echo "--- output_tail ---"
  tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
else
  echo "output=(empty)"
fi
exit "$rc"
