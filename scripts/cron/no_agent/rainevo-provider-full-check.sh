#!/usr/bin/env bash
# rainevo-provider-full-check — no_agent 版
# 工作日 06:00 完整检查 Rainevo Memory Provider 健康（多项检查 + 结论）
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

# ---------- 1. gbrain 基础查询（功能验证：有返回即可，不依赖内容排序）----------
# 注意：gbrain query 做语义搜索，按相关性排序而非日期。
# 这里仅验证"查询功能正常"（有返回结果），不用于判断写入时效性。
query_ok="❌"
if query_out=$("$GRAIN_EXEC" query --query "hermes-session crystallization" --limit 5 2>/dev/null); then
    query_hits=$(echo "$query_out" | grep -c '^\[0\.' || true)
    if [ "${query_hits:-0}" -gt 0 ] 2>/dev/null; then
        query_ok="✅"
    fi
fi

# ---------- 2. hermes-session 页面统计 + 最近写入日期 ----------
# 用 gbrain list --type hermes-session --limit 20 按日期降序取最新页面。
# 输出格式: path<TAB>type<TAB>date<TAB>title  →  awk '{print $3}' 提取日期列。
# 停滞阈值=4天：hermes-session 的 capture 是 weekly cron（周三/周六），
# 4 天阈值既覆盖长周末（周一检查上周六写入），又能在真正停滞时及时报警。
session_count=0
session_out=""
latest_write=""
trend=""
if session_out=$("$GRAIN_EXEC" list --type hermes-session --limit 20 2>/dev/null); then
    session_count=$(echo "$session_out" | grep -c . || true)
    if [ "${session_count:-0}" -gt 0 ] 2>/dev/null; then
        # 提取日期列并按降序排列取最新
        latest_write=$(echo "$session_out" | awk '{print $3}' | sort -ru | head -1)
        if [ -n "${latest_write:-}" ]; then
            # 计算距今天数（macOS BSD date 和 GNU date 兼容）
            today_epoch=$(date '+%s')
            latest_epoch=$(date -j -f '%Y-%m-%d' "$latest_write" '+%s' 2>/dev/null || \
                           date -d "$latest_write" '+%s' 2>/dev/null || true)
            if [ -n "${latest_epoch:-}" ] && [ -n "${today_epoch:-}" ]; then
                days_diff=$(( (today_epoch - latest_epoch) / 86400 ))
                if [ "$days_diff" -le 4 ]; then
                    trend="✅ 近期有增长 (${days_diff}天前)"
                else
                    trend="⚠️ 最近写入较早 (${days_diff}天前)，可能停滞"
                fi
            fi
        fi
    fi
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

# ---------- 4. 日志异常统计 ----------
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
