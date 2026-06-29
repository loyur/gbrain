#!/usr/bin/env bash
# rainevo-provider-quick-check — no_agent 版
# 每 6h 快速检查 Rainevo Memory Provider 健康
set -euo pipefail

HERMES="$HOME/.hermes"
GRAIN_EXEC="$HERMES/skills/rainevo/scripts/gbrain_exec.sh"
LOG_DIR="$HERMES/logs"

echo "# Rainevo Provider 快速检查 — $(date '+%Y-%m-%d %H:%M')"
echo ""

# 1. hermes-session 页面数 & 最近日期
echo "## 1. hermes-session 页面"
if session_out=$("$GRAIN_EXEC" list --type hermes-session 2>/dev/null); then
    page_count=$(echo "$session_out" | wc -l | tr -d ' ')
    latest_date=$(echo "$session_out" | awk '{print $2}' | sort -r | head -1)
    echo "- 页面数: **$page_count**"
    echo "- 最近写入: **$latest_date**"
else
    echo "- ❌ gbrain list 失败"
fi
echo ""

# 2. 最近写入日志
echo "## 2. 日志目录"
if [ -d "$LOG_DIR/rainevo" ]; then
    echo '```'
    ls -lt "$LOG_DIR/rainevo/" 2>/dev/null | head -5
    echo '```'
else
    echo "- 目录为空"
fi
echo ""

# 3. 异常日志（24h）
echo "## 3. 异常日志 (24h)"
if [ -f "$LOG_DIR/gateway.log" ]; then
    error_count=$(grep -c "Rainevo.*failed\|Rainevo.*error\|Rainevo.*warning" "$LOG_DIR/gateway.log" 2>/dev/null || echo "0")
    echo "- 异常数: **$error_count**"
    if [ "$error_count" -gt 0 ] 2>/dev/null; then
        echo ""
        echo "最近 5 条:"
        echo '```'
        grep "Rainevo.*failed\|Rainevo.*error" "$LOG_DIR/gateway.log" 2>/dev/null | tail -5
        echo '```'
    fi
else
    echo "- gateway.log 不存在"
fi
echo ""

# 结论
echo "---"
echo "**状态**: $([ "${page_count:-0}" -ge 38 ] 2>/dev/null && echo "✅" || echo "⚠️") 页面数 $page_count / 最近写入 $latest_date / 异常数 ${error_count:-0}"
echo "**运行**: $(date '+%Y-%m-%d %H:%M:%S')"
