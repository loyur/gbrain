#!/usr/bin/env bash
set -uo pipefail

JOB_ID='459a5d6c-69ac-4b03-81b9-8ca6101a52c3'
JOB_NAME='日志清理'
COMMAND_SHA256='b2670eb5d9295f635add87c7481733b197d719eb0b9dcd39d869fbbe349c0a13'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/459a5d6c-69ac-4b03-81b9-8ca6101a52c3_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-459a5d6c-69ac-4b03-81b9-8ca6101a52c3.XXXXXX")"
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
# Purge no_agent subdirectories older than 30 days
find /Users/loyuruan/.hermes/logs/cron/no_agent -mindepth 1 -maxdepth 1 -type d -mtime +30 -exec rm -rf {} + 2>/dev/null
/bin/zsh -lc "cd /Users/loyuruan/.hermes/skills/SupremeFormless && /bin/bash scripts/cleanup_logs.sh >> /Users/loyuruan/.hermes/logs/supremeformless/cleanup_cron.log 2>&1 && echo HERMES_CRON_OK cleanup-logs"
HERMES_CRON_COMMAND
chmod +x "$cmd_file"


start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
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
