#!/usr/bin/env bash
# rainevo-provider-quick-check — no_agent 版
# 每 6h 快速检查 Rainevo Memory Provider 健康
set -uo pipefail

HERMES="$HOME/.hermes"
GRAIN_EXEC="$HERMES/skills/rainevo/scripts/gbrain_exec.sh"
LOG_DIR="$HERMES/logs"

echo "# Rainevo Provider 快速检查 — $(date '+%Y-%m-%d %H:%M')"
echo ""

# 1. hermes-session 页面数 & 最近日期
echo "## 1. hermes-session 页面"
if session_out=$("$GRAIN_EXEC" list --type hermes-session 2>/dev/null); then
    page_count=$(echo "$session_out" | grep -c . || true)
    latest_date=$(echo "$session_out" | awk 'NR>1{print $3}' | sort -r | head -1)
    echo "- 页面数: **${page_count:-0}**"
    echo "- 最近写入: **${latest_date:-N/A}**"
else
    echo "- ❌ gbrain list 失败"
    page_count=0
    latest_date="N/A"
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
error_count=0
if [ -f "$LOG_DIR/gateway.log" ]; then
    error_count=$(grep -c "Rainevo.*failed\|Rainevo.*error\|Rainevo.*warning" "$LOG_DIR/gateway.log" 2>/dev/null) || error_count=0
    echo "- 异常数: **$error_count**"
    if [ "$error_count" -gt 0 ] 2>/dev/null; then
        echo ""
        echo "最近 5 条:"
        echo '```'
        grep "Rainevo.*failed\|Rainevo.*error" "$LOG_DIR/gateway.log" 2>/dev/null | tail -5 || true
        echo '```'
    fi
else
    echo "- gateway.log 不存在"
fi
echo ""

# 结论
echo "---"
echo "**状态**: $([ "${page_count:-0}" -ge 38 ] 2>/dev/null && echo "✅" || echo "⚠️") 页面数 ${page_count:-0} / 最近写入 ${latest_date:-N/A} / 异常数 ${error_count:-0}"
echo "**运行**: $(date '+%Y-%m-%d %H:%M:%S')"
