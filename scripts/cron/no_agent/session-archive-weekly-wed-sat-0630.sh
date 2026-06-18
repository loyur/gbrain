#!/usr/bin/env bash
set -euo pipefail

JOB_ID='session-archive-weekly-wed-sat-0630'
JOB_NAME='session-archive-weekly'
COMMAND_SHA256='b3536224134dab386f8dbba8824f48a0526406e781100ca892f3f3ecb7e7f9ee'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
export HOME="${HOME:-/Users/loyuruan}"
export HERMES_HOME
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/session-archive-weekly-wed-sat-0630_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-session-archive-weekly-wed-sat-0630.XXXXXX")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

# cron_guard: 共享加固原语（内存预检 + SIGKILL 诊断），见 scripts/cron/lib/cron_guard.sh
# 详见 incidents/2026-06-17..18-I001~I005：macOS 机会性 SIGKILL 反复杀 cron 进程
source "${HERMES_HOME:-/Users/loyuruan/.hermes}/scripts/cron/lib/cron_guard.sh"
cron_guard::early_stamp "$run_log" "$JOB_ID"
if ! _mem_lvl="$(cron_guard::mem_preflight "$run_log" "$JOB_ID")"; then
  # critical 内存压力(level>=4): jetsam 正在杀进程，跳过本次等下个 cron tick
  exit 0
fi

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
#!/usr/bin/env bash
set -euo pipefail
export HOME="${HOME:-/Users/loyuruan}"
export HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "$HERMES_HOME"
mkdir -p logs/session_archive
/Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python --version
/Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python /Users/loyuruan/.hermes/scripts/compact_session.py --agents main qinglong zhuque xuanwu baihu >> logs/session_archive/session_archive_weekly_cron.log 2>&1
/Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python scripts/session_archive_weekly.py --agents qinglong zhuque xuanwu baihu main >> logs/session_archive/session_archive_weekly_cron.log 2>&1
echo HERMES_CRON_OK session-archive-weekly
HERMES_CRON_COMMAND
chmod +x "$cmd_file"


start=$SECONDS
/bin/bash "$cmd_file" >>"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))


if [ "$rc" -eq 0 ]; then
  # success: stdout 留空, scheduler 按"无输出"规则静默; 本地日志 $run_log 完整保留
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
