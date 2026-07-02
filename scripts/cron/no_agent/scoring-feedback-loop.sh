#!/usr/bin/env bash
set -uo pipefail

JOB_ID='scoring-feedback-loop'
JOB_NAME='评分反馈闭环(统一评分验证)'
COMMAND_SHA256='e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'  # placeholder, scheduler computes this
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/scoring-feedback-loop_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-scoring-feedback-loop.XXXXXX")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

# cron_guard: 共享加固原语（内存预检 + SIGKILL 诊断）
source "${HERMES_HOME:-/Users/loyuruan/.hermes}/scripts/cron/lib/cron_guard.sh"
cron_guard::early_stamp "$run_log" "$JOB_ID"
if ! _mem_lvl="$(cron_guard::mem_preflight "$run_log" "$JOB_ID")"; then
  # critical 内存压力(level>=4): jetsam 正在杀进程，跳过本次
  exit 0
fi

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
cd /Users/loyuruan/.hermes && PYTHONPATH=/Users/loyuruan/.hermes /Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python -m skills.SupremeFormless.scripts.hindsight_scoring_feedback_cron 2>&1
echo "SCR_EXIT=$?"
HERMES_CRON_COMMAND
chmod +x "$cmd_file"


start=$SECONDS
output=$(/bin/bash "$cmd_file" 2>&1)
rc=$?
elapsed=$((SECONDS - start))
scr_exit="$(echo "$output" | grep '^SCR_EXIT=' | tail -1 | cut -d= -f2)"
output="$(echo "$output" | grep -v '^SCR_EXIT=')"

if [ "$rc" -eq 0 ] && [ "${scr_exit:-0}" -eq 0 ]; then
  # 成功：输出写入本地日志，stdout 为空
  echo "$output" >> "$run_log"
  exit 0
fi

# 失败：输出错误摘要
echo "$output" >> "$run_log"
echo "【ERROR】${JOB_ID} (${JOB_NAME}) failed, exit=$rc, subprocess_exit=${scr_exit:-?}, log=$run_log"
exit "$rc"
