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
  # 解析摘要：从输出中提取 confirmed / completed / rejected 等关键数字
  confirmed=$(grep -oE '[0-9]+ confirmed' "$run_log" 2>/dev/null | awk '{s+=$1} END{print s+0}')
  completed=$(grep -oE '[0-9]+ completed' "$run_log" 2>/dev/null | awk '{s+=$1} END{print s+0}')
  rejected=$(grep -oE '[0-9]+ rejected' "$run_log" 2>/dev/null | awk '{s+=$1} END{print s+0}')
  retried=$(grep -oE '[0-9]+ retried' "$run_log" 2>/dev/null | awk '{s+=$1} END{print s+0}')

  # 输出简明摘要（no_agent 投递通道）
  echo "confirmed=${confirmed} rejected=${rejected} completed=${completed} retried=${retried} duration=${elapsed}s"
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
