#!/usr/bin/env bash
set -uo pipefail

JOB_ID='9552b781-3306-4561-b86e-0ee6cb573aa5'
JOB_NAME='形态选股'
COMMAND_SHA256='30627a5b27a7d1a04cc03d04d2d4510073fdf8e9299a94b63068ae6309d73d97'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/9552b781-3306-4561-b86e-0ee6cb573aa5_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-9552b781-3306-4561-b86e-0ee6cb573aa5.XXXXXX")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
cd /Users/loyuruan/.hermes && mkdir -p logs/pattern_selector && PYTHONPATH=/Users/loyuruan/.hermes /Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python skills/SupremeFormless/stock_pool/pattern_selector.py >> logs/pattern_selector/cron.log 2>&1 && echo HERMES_CRON_OK pattern-selector
HERMES_CRON_COMMAND
chmod +x "$cmd_file"


start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))

# A1: SIGKILL 重试 — 若 exit=-9（SIGKILL），sleep 30s 后重试一次
if [ "$rc" -eq -9 ] || [ "$rc" -eq 137 ]; then
  echo "[RETRY] exit -9 (SIGKILL), retrying once in 30s" >> "$run_log"
  sleep 30
  start=$SECONDS
  /bin/bash "$cmd_file" >>"$run_log" 2>&1
  rc=$?
  elapsed=$((SECONDS - start))
fi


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
