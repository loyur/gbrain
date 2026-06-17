#!/usr/bin/env bash
set -uo pipefail

JOB_ID='hindsight-verified-score-calc-1700'
JOB_NAME='回望-verified_score批量计算'
COMMAND_SHA256='2c91dd7cf9b1c2bd8d10fe556526ec1fc8074a031fec4d3c32feac15169a8629'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/hindsight-verified-score-calc-1700_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-hindsight-verified-score-calc-1700.XXXXXX.sh")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
cd /Users/loyuruan/.hermes && mkdir -p logs/supremeformless && PYTHONPATH=/Users/loyuruan/.hermes /Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python -m skills.SupremeFormless.analysis.hindsight.score_calculator --min-validation-count 1 >> logs/supremeformless/hindsight_score_calculator.log 2>&1; echo "EXIT_CODE=$?"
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
