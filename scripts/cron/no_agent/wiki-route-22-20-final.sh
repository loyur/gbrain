#!/usr/bin/env bash
set -uo pipefail

JOB_ID='wiki-route-22-20-final'
JOB_NAME='Wiki 编译-全等级路由 窗口 22:20'
COMMAND_SHA256='1b5929bf28325f77334936492ffbda46d1f3d314c40ddee49bae4c5a3b28f9bc'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/wiki-route-22-20-final_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-wiki-route-22-20-final.XXXXXX.sh")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc 'set -euo pipefail; cd /Users/loyuruan/.hermes && mkdir -p logs && /usr/bin/env python3 scripts/wiki_compile_router.py --domains all --tiers all --json >> logs/wiki_compile_router_cron.log 2>&1 && echo HERMES_CRON_OK wiki-compile-all-tiers'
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
