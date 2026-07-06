#!/usr/bin/env bash
set -uo pipefail

JOB_ID='68f17d30-5b09-471a-94bd-9087b67428e8'
JOB_NAME='每日信息汇总-08:45（玄武增量-早间）'
# Legacy command-body metadata SHA (NOT actual file integrity — see A2 修正版).
COMMAND_BODY_SHA256='41f3bb2f0c82a1e2bfc13a2c2ecfe4219eaca6898a8ee63ca0d18c6fb9adb531'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/68f17d30-5b09-471a-94bd-9087b67428e8_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-68f17d30-5b09-471a-94bd-9087b67428e8.XXXXXX")"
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
cd /Users/loyuruan/.hermes && /Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python skills/rainevo/scripts/daily_info_daily_cron.py --window morning 2>&1
HERMES_CRON_COMMAND
chmod +x "$cmd_file"

started_at="$(date -Iseconds)"
start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))

# success: stdout 留空, scheduler 按"无输出"规则静默; 本地日志 $run_log 完整保留
if [ "$rc" -eq 0 ]; then
  exit 0
fi

# failed: 投递完整摘要
echo "job_id=$JOB_ID"
echo "job_name=$JOB_NAME"
echo "mode=no_agent"
echo "log=$run_log"
echo "started_at=$started_at"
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
