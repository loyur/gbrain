#!/usr/bin/env bash
set -uo pipefail
export LANG="${LANG:-en_US.UTF-8}"
export LC_ALL="${LC_ALL:-en_US.UTF-8}"
export PYTHONIOENCODING="${PYTHONIOENCODING:-utf-8:replace}"

JOB_ID='tushare-ths-member-weekly'
JOB_NAME='Tushare 同花顺会员'
COMMAND_SHA256='6751b1692795ea7da02664c2241c3fb529474027f2733cd10673bdba71679496'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/tushare-ths-member-weekly_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-tushare-ths-member-weekly.XXXXXX")"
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
set -o pipefail; export LANG="${LANG:-en_US.UTF-8}" LC_ALL="${LC_ALL:-en_US.UTF-8}" PYTHONIOENCODING="${PYTHONIOENCODING:-utf-8:replace}"; cd /Users/loyuruan/.hermes/skills/SupremeFormless && export PYTHONPATH=/Users/loyuruan/.hermes && mkdir -p logs run/locks && bash scripts/run_tushare_group.sh ths_member 2>&1 | python3 -c '
import sys
data = sys.stdin.buffer.read()
# Try UTF-8 first; if Tushare API returns GBK, fall back gracefully
try:
    text = data.decode("utf-8")
except UnicodeDecodeError:
    text = data.decode("gbk", "replace")
sys.stdout.write(text)
' | tee -a logs/tushare_ths_member_weekly_crontab.log
HERMES_CRON_COMMAND
chmod +x "$cmd_file"


start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=${PIPESTATUS[0]}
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
