#!/usr/bin/env bash
set -uo pipefail

JOB_ID='fusion-memory-l1-reindex'
JOB_NAME='Memory L1 索引每日重建'
COMMAND_SHA256='02fa115c57bedef85c4fbba5874132b291538dd55cf606ba16c08fa169bb15d1'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/fusion-memory-l1-reindex_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-fusion-memory-l1-reindex.XXXXXX.sh")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc 'cd /Users/loyuruan/.hermes && /Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python skills/rainevo/scripts/memory_consolidation/memory_l1_search.py --reindex 2>&1'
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
