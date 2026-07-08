#!/usr/bin/env bash
# wiki-self-heal-evening.sh — macwiki 自愈-晚间
# 21:00 扫描 + 修复（--mode=incremental 当前等同 full，仅当日变动语义未实现）
set -uo pipefail

JOB_ID='wiki-self-heal-evening'
JOB_NAME='Wiki自愈-晚间'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
export HOME="${HOME:-/Users/loyuruan}"
export HERMES_HOME
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/wiki-self-heal-evening_${stamp}.log"

# cron_guard: 共享加固原语（内存预检 + SIGKILL 诊断），见 scripts/cron/lib/cron_guard.sh
# 详见 incidents/2026-06-17..18-I001~I005：macOS 机会性 SIGKILL 反复杀 cron 进程
source "${HERMES_HOME}/scripts/cron/lib/cron_guard.sh"
cron_guard::early_stamp "$run_log" "$JOB_ID"
if ! _mem_lvl="$(cron_guard::mem_preflight "$run_log" "$JOB_ID")"; then
  # critical 内存压力(level>=4): jetsam 正在杀进程，跳过本次等下个 cron tick
  exit 0
fi

cd "$HERMES_HOME" || exit 2

start=$SECONDS
/usr/bin/env python3 scripts/cron/wiki_self_heal.py --mode=incremental >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))

if [ "$rc" -eq 0 ]; then
  # success: stdout 留空, scheduler 按"无输出"规则静默; 本地日志 $run_log 完整保留
  :
elif [ "$rc" -eq 1 ]; then
  # #4: 轻度通知（有修复但无 error），输出修复简报
  echo "job_id=$JOB_ID status=fixed exit_code=$rc elapsed=${elapsed}s log=$run_log"
  tail -20 "$run_log"
else
  echo "job_id=$JOB_ID status=failed exit_code=$rc elapsed=${elapsed}s log=$run_log"
fi

# #14: 日志轮转 — 删除超过 7 天的 wiki-self-heal 日志
find "$LOG_DIR" -name "wiki-self-heal-*.log" -mtime +7 -delete 2>/dev/null || true

exit "$rc"
