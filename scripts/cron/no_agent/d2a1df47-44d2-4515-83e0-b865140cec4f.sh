#!/usr/bin/env bash
set -uo pipefail

JOB_ID='d2a1df47-44d2-4515-83e0-b865140cec4f'
JOB_NAME='每日信息汇总-12:25（玄武增量-中午）'
COMMAND_SHA256='89465fd4d3a016031b5caa2c833fdc7e580dec1447d97b1d9dd0cdade2361662'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/d2a1df47-44d2-4515-83e0-b865140cec4f_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-d2a1df47-44d2-4515-83e0-b865140cec4f.XXXXXX.sh")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
cd /Users/loyuruan/.hermes && /usr/bin/env python3 scripts/daily_info_daily_cron.py --window midday 2>&1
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
