#!/usr/bin/env bash
# rainevo-provider-quick-check.sh
# Rainevo Provider 快速检查（3 项核心指标）
# no_agent 模式：成功静默（exit 0, no stdout），失败时输出错误摘要
set -uo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
HERMES_HOME=$(cd "${SCRIPT_DIR}/../.." && pwd)
GRAIN="$HOME/.hermes/skills/rainevo/scripts/gbrain_exec.sh"
TMP_OUT=$(mktemp /tmp/rainevo_quick_check.XXXXXX)
trap 'rm -f "$TMP_OUT"' EXIT

log() { echo "[$(date '+%H:%M:%S')] $*" >&2; }

# Initialize error list
ERRORS=""
add_error() { ERRORS="${ERRORS}  ❌ $1\n"; }

# 1. hermes-session 页面数
log "Check 1/3: hermes-session 页面数..."
if ! bash "$GRAIN" stats 2>/dev/null | grep hermes-session > "$TMP_OUT" 2>&1; then
    add_error "hermes-session 页面数获取失败"
else
    PAGE_COUNT=$(awk '{print $2}' "$TMP_OUT" 2>/dev/null || echo "0")
    if [ -z "$PAGE_COUNT" ] || [ "$PAGE_COUNT" = "0" ]; then
        add_error "hermes-session 页面数为 0 或未找到"
    fi
fi

# 2. 最近写入
log "Check 2/3: 最近写入..."
if ! bash "$GRAIN" query --query "hermes-session crystallization" --limit 3 > "$TMP_OUT" 2>&1; then
    add_error "最近写入查询失败: $(tail -3 "$TMP_OUT" | tr '\n' '; ')"
else
    RESULT_LINES=$(wc -l < "$TMP_OUT" 2>/dev/null || echo "0")
    if [ "$RESULT_LINES" -lt 2 ]; then
        add_error "最近 24h 内无写入记录"
    fi
fi

# 3. 异常日志（最近 24h）
log "Check 3/3: 异常日志..."
TODAY_LOG="$HOME/.hermes/logs/gateway.log"
if [ -f "$TODAY_LOG" ]; then
    ANOMALY=$(grep "Rainevo.*failed\|Rainevo.*error\|Rainevo.*warning" "$TODAY_LOG" 2>/dev/null | tail -5 || true)
    if [ -n "$ANOMALY" ]; then
        # 计数
        ANOMALY_CNT=$(echo "$ANOMALY" | wc -l 2>/dev/null || echo "0")
        add_error "日志中发现 ${ANOMALY_CNT} 条异常:
${ANOMALY}"
    fi
else
    add_error "日志文件不存在: $TODAY_LOG"
fi

# --- 判断结论并输出 ---
if [ -z "$ERRORS" ]; then
    # 全部通过 → 静默退出
    log "All 3 checks passed — silent exit"
    exit 0
else
    # 存在异常 → 输出错误摘要
    echo "⚠️ Rainevo Provider 快速检查发现以下问题："
    echo ""
    printf '%b' "$ERRORS"
    echo ""
    echo "时间: $(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S')"
    exit 1
fi
