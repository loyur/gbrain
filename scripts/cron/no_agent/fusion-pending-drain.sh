#!/usr/bin/env bash
set -uo pipefail

JOB_ID='fusion-pending-drain'
JOB_NAME='Fusion Pending Drain（每 30 分钟融合 pending 队列）'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
PENDING_FILE="/Users/loyuruan/.hermes/state/rainevo/pending_fusion_write.jsonl"

# no_agent cron 模式下 $HERMES_HOME 可能被 profile 覆盖，使用绝对路径
PYTHON="/Users/loyuruan/.hermes/venvs/hermes-runtime/bin/python"
FUSION_SCRIPT="/Users/loyuruan/.hermes/skills/rainevo/scripts/memory_consolidation/fusion_write.py"

mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/fusion-pending-drain_${stamp}.log"

# Memory pressure pre-check — soft degrade on high pressure to mitigate OOM SIGKILL.
# macOS kern.memorystatus_vm_pressure_level: 1=normal 2=warn 3=urgent 4=critical
echo "[$(date -Iseconds)] starting fusion-pending-drain" > "$run_log"
_mem_lvl="$(sysctl -n kern.memorystatus_vm_pressure_level 2>/dev/null || echo 1)"
echo "[$(date -Iseconds)] mem_pressure_level=$_mem_lvl" >> "$run_log"
# Critical memory pressure (level 4): macOS jetsam is actively killing processes.
# Running drain here guarantees SIGKILL mid-run. Defer to next cron tick instead.
if [ "$_mem_lvl" -ge 4 ] 2>/dev/null; then
  echo "[$(date -Iseconds)] SKIP drain: mem_pressure=$_mem_lvl (critical) — deferring to next run" >> "$run_log"
  exit 0
fi

# peek pending count — 去除空白后判断，空则静默退出 (no_agent 静默原则)
pending_count=$(wc -l < "$PENDING_FILE" 2>/dev/null | tr -d '[:space:]')
pending_count=${pending_count:-0}
if [ "$pending_count" -eq 0 ]; then
  exit 0
fi

# pending 非空：跑完整 fusion pipeline
start=$SECONDS

{
  echo "[${stamp}] pending_count=${pending_count}"
  echo "--- auto_confirm ---"
  "$PYTHON" "$FUSION_SCRIPT" auto_confirm
  echo "--- retry_pending ---"
  "$PYTHON" "$FUSION_SCRIPT" retry_pending
} >"$run_log" 2>&1

rc=$?
elapsed=$((SECONDS - start))

if [ "$rc" -eq 0 ]; then
  # success: stdout 留空, scheduler 按"无输出"规则静默; 本地日志 $run_log 完整保留
  exit 0
fi

# 失败：输出错误摘要
echo "job_id=$JOB_ID"
echo "job_name=$JOB_NAME"
echo "mode=no_agent"
echo "log=$run_log"
echo "started_at=$(date -Iseconds)"
echo "finished_at=$(date -Iseconds)"
echo "status=failed"
echo "exit_code=$rc"
if [ -s "$run_log" ]; then
  echo "--- output_tail ---"
  tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
else
  echo "output=(empty)"
fi
exit "$rc"
