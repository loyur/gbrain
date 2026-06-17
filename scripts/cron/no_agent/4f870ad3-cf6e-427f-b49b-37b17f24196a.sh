#!/usr/bin/env bash
set -uo pipefail

JOB_ID='4f870ad3-cf6e-427f-b49b-37b17f24196a'
JOB_NAME='Wiki 增量路由编译窗口 01:20'
COMMAND_SHA256='edf99284f11cd38273aa55c20a97461d41557b8f0aad238ca7cc899cc057744a'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/4f870ad3-cf6e-427f-b49b-37b17f24196a_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-4f870ad3-cf6e-427f-b49b-37b17f24196a.XXXXXX.sh")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc 'set -euo pipefail; cd /Users/loyuruan/.hermes && mkdir -p logs && /Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python scripts/wiki_compile_router.py --domains all --tiers all --json >> logs/wiki_compile_router_cron.log 2>&1 && echo HERMES_CRON_OK wiki-compile-low-0120'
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
