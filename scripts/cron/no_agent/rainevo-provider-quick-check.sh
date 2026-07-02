#!/usr/bin/env bash
# rainevo-provider-quick-check — no_agent 版
# 每 6h 快速检查 Rainevo Memory Provider 健康
# 成功静默，出错报告模式
set -uo pipefail

HERMES="$HOME/.hermes"
GRAIN_EXEC="$HERMES/skills/rainevo/scripts/gbrain_exec.sh"
LOG_DIR="/tmp/cron_logs"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="$LOG_DIR/rainevo-provider-quick-check_${stamp}.log"

exec > >(tee -a "$LOG_FILE") 2>&1

# 1. hermes-session 页面数
page_count=0
latest_date="N/A"
if session_out=$("$GRAIN_EXEC" list --type hermes-session 2>/dev/null); then
    page_count=$(echo "$session_out" | grep -c . || true)
    latest_date=$(echo "$session_out" | awk 'NR>1{print $3}' | sort -r | head -1)
fi

# 2. 异常日志
error_count=0
if [ -f "$HERMES/logs/gateway.log" ]; then
    error_count=$(grep -c "Rainevo.*failed\|Rainevo.*error" "$HERMES/logs/gateway.log" 2>/dev/null) || error_count=0
fi

# 结论：页面数异常或错误过多才报告
if [ "${page_count:-0}" -lt 38 ] 2>/dev/null; then
    echo "【ERROR】rainevo-provider-quick-check: 页面数 $page_count < 38"
    exit 1
fi
if [ "${error_count:-0}" -gt 5 ] 2>/dev/null; then
    echo "【ERROR】rainevo-provider-quick-check: 异常数 $error_count > 5"
    exit 1
fi

# 成功静默
exit 0
