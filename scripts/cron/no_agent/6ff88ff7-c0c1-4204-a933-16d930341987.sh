#!/usr/bin/env bash
set -uo pipefail

JOB_ID='6ff88ff7-c0c1-4204-a933-16d930341987'
JOB_NAME='QMT模拟盘-收盘持仓报送'
COMMAND_SHA256='0251541bf517d4c3ca5b694dd6a635826b2c4d60e750e7dcabf32428fb80d0ad'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/6ff88ff7-c0c1-4204-a933-16d930341987_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-6ff88ff7-c0c1-4204-a933-16d930341987.XXXXXX.sh")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python /Users/loyuruan/.hermes/skills/SupremeFormless/qmt/scripts/sim_position_report.py --time afternoon 2>&1; echo "EXIT_CODE=$?"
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
