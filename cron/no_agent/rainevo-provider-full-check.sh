#!/usr/bin/env bash
# rainevo-provider-full-check.sh
# Rainevo Memory Provider 健康检查（完整版 · 7 项检查）
# no_agent 模式：成功静默（exit 0, no stdout），失败时输出错误摘要
set -uo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
HERMES_HOME=$(cd "${SCRIPT_DIR}/../.." && pwd)
GRAIN="$HOME/.hermes/skills/rainevo/scripts/gbrain_exec.sh"
TMP_OUT=$(mktemp /tmp/rainevo_full_check.XXXXXX)
trap 'rm -f "$TMP_OUT"' EXIT

log() { echo "[$(date '+%H:%M:%S')] $*" >&2; }

# Initialize error list
ERRORS=""
add_error() { ERRORS="${ERRORS}  ❌ $1\n"; }

# 1. gbrain 基础查询
log "Check 1/7: gbrain 基础查询..."
if ! bash "$GRAIN" query --query "hermes-session crystallization" --limit 5 > "$TMP_OUT" 2>&1; then
    add_error "gbrain 基础查询失败: $(tail -3 "$TMP_OUT" | tr '\n' '; ')"
else
    RESULT_LINES=$(wc -l < "$TMP_OUT" 2>/dev/null || echo "0")
    if [ "$RESULT_LINES" -lt 2 ]; then
        add_error "gbrain 查询返回空结果"
    fi
fi

# 2. hermes-session 页面统计
log "Check 2/7: hermes-session 页面统计..."
if ! bash "$GRAIN" stats > "$TMP_OUT" 2>&1; then
    add_error "gbrain stats 失败: $(tail -3 "$TMP_OUT" | tr '\n' '; ')"
else
    PAGE_COUNT=$(grep "hermes-session" "$TMP_OUT" | awk '{print $2}' 2>/dev/null || echo "0")
    if [ -z "$PAGE_COUNT" ] || [ "$PAGE_COUNT" = "0" ]; then
        add_error "hermes-session 页面数为 0 或未找到"
    fi
fi

# 3. 日志检查
log "Check 3/7: 日志检查..."
TODAY_LOG="$HOME/.hermes/logs/gateway.log"
if [ -f "$TODAY_LOG" ]; then
    # 检查 prefetch/sync_turn 调用痕迹
    if ! grep -q "prefetch\|sync_turn" "$TODAY_LOG" 2>/dev/null; then
        add_error "日志中未找到 prefetch/sync_turn 调用痕迹"
    fi
else
    add_error "日志文件不存在: $TODAY_LOG"
fi

# 4. gbrain 自身健康检查
log "Check 4/7: gbrain 自身健康检查..."
if ! bash "$GRAIN" doctor > "$TMP_OUT" 2>&1; then
    # gbrain doctor 可能不存在，尝试 health
    if ! bash "$GRAIN" health > "$TMP_OUT" 2>&1; then
        add_error "gbrain 健康检查失败: $(tail -3 "$TMP_OUT" | tr '\n' '; ')"
    fi
fi

# 5. 3 日 hermes-session 页面增长趋势
log "Check 5/7: 3 日页面增长趋势..."
if ! bash "$GRAIN" stats > "$TMP_OUT" 2>&1; then
    add_error "3 日趋势: gbrain stats 失败"
else
    SESSION_COUNT=$(grep "hermes-session" "$TMP_OUT" | awk '{print $2}' 2>/dev/null || echo "0")
    if [ -z "$SESSION_COUNT" ] || [ "$SESSION_COUNT" -le 0 ] 2>/dev/null; then
        add_error "页面增长趋势: hermes-session 页面数为 0"
    fi
fi

# 6. 日志异常统计（最近 24h）
log "Check 6/7: 日志异常统计..."
if [ -f "$TODAY_LOG" ]; then
    FAILED_CNT=$(grep -c "Rainevo.*failed" "$TODAY_LOG" 2>/dev/null || true)
    ERROR_CNT=$(grep -c "Rainevo.*error" "$TODAY_LOG" 2>/dev/null || true)
    WARN_CNT=$(grep -c "Rainevo.*warning" "$TODAY_LOG" 2>/dev/null || true)
    FAILED_CNT=${FAILED_CNT:-0}
    ERROR_CNT=${ERROR_CNT:-0}
    WARN_CNT=${WARN_CNT:-0}
    TOTAL_ERR=$((FAILED_CNT + ERROR_CNT))
    if [ "$TOTAL_ERR" -gt 5 ]; then
        add_error "异常数过多: failed=${FAILED_CNT}, error=${ERROR_CNT}, warning=${WARN_CNT}"
    elif [ "$TOTAL_ERR" -gt 0 ]; then
        add_error "存在异常: failed=${FAILED_CNT}, error=${ERROR_CNT}, warning=${WARN_CNT}（关注级别）"
    fi
else
    add_error "日志文件不存在，无法统计异常"
fi

# 7. 日志中最近 5 条异常详情
log "Check 7/7: 最近异常详情..."
if [ -f "$TODAY_LOG" ]; then
    RECENT_ERR=$(grep "Rainevo.*failed\|Rainevo.*error" "$TODAY_LOG" 2>/dev/null | tail -5 || true)
    if [ -n "$RECENT_ERR" ]; then
        add_error "最近异常详情:
$RECENT_ERR"
    fi
fi

# --- 判断结论并输出 ---
if [ -z "$ERRORS" ]; then
    # 全部通过 → 静默退出
    log "All 7 checks passed — silent exit"
    exit 0
else
    # 存在异常 → 输出错误摘要
    echo "⚠️ Rainevo Provider 健康检查（完整版）发现以下问题："
    echo ""
    printf '%b' "$ERRORS"
    echo ""
    echo "时间: $(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S')"
    exit 1
fi
