#!/usr/bin/env bash
set -uo pipefail

JOB_ID='f9cef12c-191f-4fcd-afd8-626b83d6fa72'
JOB_NAME='QMT模拟盘-午间持仓报送'
COMMAND_SHA256='5220bef628e1c1fb1c17843e0c775224724f021bc564b013bbb51f3b69888d1d'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/f9cef12c-191f-4fcd-afd8-626b83d6fa72_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-f9cef12c-191f-4fcd-afd8-626b83d6fa72.XXXXXX.sh")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python /Users/loyuruan/.hermes/skills/SupremeFormless/qmt/scripts/sim_position_report.py --time morning 2>&1; echo "EXIT_CODE=$?"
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
