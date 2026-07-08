#!/usr/bin/env bash
set -uo pipefail

JOB_ID='4b40b2df3c12'
JOB_NAME='Wiki 编译窗口 09:20'
COMMAND_SHA256='edf99284f11cd38273aa55c20a97461d41557b8f0aad238ca7cc899cc057744a'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/wiki-compile-morning-0920_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-wiki-compile-0920.XXXXXX")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc 'set -euo pipefail; cd /Users/loyuruan/.hermes && mkdir -p logs && /Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python scripts/rainevo.py compile route --domains all --tiers all --json >> logs/wiki_compile_router_cron.log 2>&1 && echo HERMES_CRON_OK wiki-compile-morning-0920'
HERMES_CRON_COMMAND
chmod +x "$cmd_file"


start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))

# === A1 SIGKILL retry ===
if [ "$rc" -eq -9 ] || [ "$rc" -eq 137 ]; then
  echo "[A1-retry] $(date -Iseconds) exit -9 (SIGKILL) detected, retrying once in 30s" >>"$run_log"
  sleep 30
  start=$SECONDS
  /bin/bash "$cmd_file" >>"$run_log" 2>&1
  rc=$?
  elapsed=$((SECONDS - start))
  echo "[A1-retry] $(date -Iseconds) retry rc=$rc duration=${elapsed}s" >>"$run_log"
fi

if [ "$rc" -eq 0 ]; then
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
exit 0
