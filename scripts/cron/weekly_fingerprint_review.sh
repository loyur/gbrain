#!/bin/bash
# ~/.hermes/scripts/cron/weekly_fingerprint_review.sh
# 每周五分析指纹跳过运行情况，给出是否推进 plan 的建议
# 由 cron 调度触发，输出到 stdout，cron 自动投递

set -euo pipefail

DATE=$(date '+%Y-%m-%d')
FINGERPRINT_DB="$HOME/.hermes/cron/fingerprints.json"
FINGERPRINT_SCRIPT="$HOME/.hermes/scripts/cron/lib/fingerprint.py"

echo "## 🔍 Cron 指纹跳过 — 周度运行报告（$DATE）"
echo ""

# 1. 当前指纹覆盖状态
if [ -f "$FINGERPRINT_DB" ]; then
  echo "### 当前覆盖"
  python3 "$FINGERPRINT_SCRIPT" status 2>/dev/null || echo "status 命令异常"
  echo ""
fi

# 2. 统计本周各 job 的运行记录
echo "### 最近 5 天 cron 输出摘要"
RECENT_LOGS=$(find "$HOME/.hermes/cron/output" -name "*.md" -newermt "$(date -d '5 days ago' '+%Y-%m-%d')" 2>/dev/null | head -80 || true)
SKIP_COUNT=0
EXEC_COUNT=0

if [ -n "$RECENT_LOGS" ]; then
  while IFS= read -r log; do
    if grep -q "FINGERPRINT SKIP\|fingerprint match, no change" "$log" 2>/dev/null; then
      SKIP_COUNT=$((SKIP_COUNT + 1))
    elif grep -q "START\|running\|executing\|crawl\|refine" "$log" 2>/dev/null; then
      EXEC_COUNT=$((EXEC_COUNT + 1))
    fi
  done <<< "$RECENT_LOGS"
  echo "- 跳过（fingerprint skip）: $SKIP_COUNT"
  echo "- 实际执行（crawl/refine 等）: $EXEC_COUNT"
  TOTAL=$((SKIP_COUNT + EXEC_COUNT))
  if [ "$TOTAL" -gt 0 ]; then
    SKIP_RATE=$(echo "scale=1; $SKIP_COUNT * 100 / $TOTAL" | bc 2>/dev/null || echo "N/A")
    echo "- 跳过率: ${SKIP_RATE}%"
  fi
else
  echo "- 近 5 天无 cron 输出日志"
fi
echo ""

# 3. 建议
echo "### 推进建议"

if [ -f "$FINGERPRINT_DB" ]; then
  TRACKED=$(python3 -c "
import json
with open('$FINGERPRINT_DB') as f:
    data = json.load(f)
print(len(data.keys()))
" 2>/dev/null || echo "0")
else
  TRACKED="0"
fi

if [ "$TRACKED" -ge 30 ] 2>/dev/null; then
  echo "✅ **推进 P1（指纹粒度升级）** — 已有 $TRACKED job 覆盖，跳过率可稳定测量。"
  echo "建议：周五分析达标 → 下周派青龙落地 P1"
elif [ "$TRACKED" -ge 10 ] 2>/dev/null; then
  echo "🟡 **建议推进 P0（扩大覆盖）** — 当前仅 $TRACKED job 有指纹，需扩到 31+ 全量后再评估跳过效果。"
  echo "建议：如本周跳过率 >20% → 派青龙下周执行 P0 扩大覆盖"
else
  echo "🔴 **数据不足** — 指纹覆盖 $TRACKED job，需更多运行数据。"
  echo "建议：等待自然调度积累数据后再评估"
fi
echo ""

# 4. plan 状态提示
echo "---"
echo "Plan 路径：\`~/.hermes/plans/openprose-followup-plan.md\`"
echo "P0→P5 优先级：P0(扩大覆盖) > P1(粒度升级) > P2(监控看板) > P4(CI门禁) > P3(skill_view) > P5(watch)"
