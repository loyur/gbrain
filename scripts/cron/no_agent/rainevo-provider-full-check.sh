#!/usr/bin/env bash
# rainevo-provider-full-check — no_agent 版
# 工作日 09:00 完整检查 Rainevo Memory Provider 健康（7 项检查 + 结论）
# 成功静默，出错报告模式
set -uo pipefail

HERMES="$HOME/.hermes"
GRAIN_EXEC="$HERMES/skills/rainevo/scripts/gbrain_exec.sh"
LOG_DIR="/tmp/cron_logs"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="$LOG_DIR/rainevo-provider-full-check_${stamp}.log"

# 将所有检查输出写入本地日志
exec > >(tee -a "$LOG_FILE") 2>&1

# ---------- 1. gbrain 基础查询 ----------
query_ok="❌"
if query_out=$("$GRAIN_EXEC" query --query "hermes-session crystallization" --limit 5 2>/dev/null); then
    query_hits=$(echo "$query_out" | grep -c '^\[0\.' || true)
    if [ "${query_hits:-0}" -gt 0 ] 2>/dev/null; then
        query_ok="✅"
    fi
fi

# ---------- 2. hermes-session 页面统计 ----------
session_count=0
session_out=""
if session_out=$("$GRAIN_EXEC" list --type hermes-session 2>/dev/null); then
    session_count=$(echo "$session_out" | grep -c . || true)
fi

# ---------- 3. gbrain 自身健康检查 ----------
doctor_ok="❌"
brain_score="N/A"
if doctor_out=$("$GRAIN_EXEC" doctor --fast 2>&1); then
    brain_score=$(echo "$doctor_out" | grep -oE 'Brain checks:\s*[0-9]+/[0-9]+' | grep -oE '[0-9]+/[0-9]+' | tail -1)
    if [ "${brain_score:-0/0}" = "100/100" ]; then
        doctor_ok="✅"
    fi
fi

# ---------- 4. 最近写入日期 ----------
latest_write=""
trend=""
if [ "${session_count:-0}" -gt 0 ] 2>/dev/null && [ -n "${session_out:-}" ]; then
    recent_dates=$(echo "$session_out" | awk '{print $3}' | sort -ru | head -3)
    latest_write=$(echo "$recent_dates" | head -1)
    today=$(date '+%Y-%m-%d')
    yesterday=$(date -v-1d '+%Y-%m-%d' 2>/dev/null || date -d 'yesterday' '+%Y-%m-%d' 2>/dev/null || true)
    if [ -n "${yesterday:-}" ] && [[ "$latest_write" > "$yesterday" || "$latest_write" == "$yesterday" ]]; then
        trend="✅ 近期有增长"
    else
        trend="⚠️ 最近写入较早，可能停滞"
    fi
fi

# ---------- 5. 日志异常统计 ----------
error_count=0
if [ -f "$HERMES/logs/gateway.log" ]; then
    error_count=$(grep -c "Rainevo.*failed\|Rainevo.*error" "$HERMES/logs/gateway.log" 2>/dev/null) || error_count=0
fi

# ---------- 结论 ----------
if [ "${brain_score:-0/0}" != "100/100" ]; then
    echo "【ERROR】rainevo-provider-full-check: gbrain doctor 不健康 (brain_score=$brain_score)"
    exit 1
elif [ "${error_count:-0}" -gt 5 ]; then
    echo "【ERROR】rainevo-provider-full-check: 异常数 ${error_count} > 5"
    exit 1
elif [[ "${trend:-}" == *"停滞"* ]]; then
    echo "【ERROR】rainevo-provider-full-check: 最近写入停滞 (latest=$latest_write)"
    exit 1
fi

# 成功静默
exit 0
