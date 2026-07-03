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

# ---------- 2. state.db session 写入统计 + 最近完成日期 ----------
# Hermes 当前所有 session 存储在 ~/.hermes/state.db (SQLite)。
# 检查最近完成的 session 是否在 4 天内，以确认系统正常运作。
# 替代旧的 hermes-session gbrain 页面检查（2026-06-24 起停滞）。
session_count=0
latest_write=""
trend=""
state_db="$HERMES/state.db"
if [ -f "$state_db" ]; then
    # 查询最近完成的 session（ended_at NOT NULL）按结束时间降序取最新 5 条
    session_data=$(python3 -c "
import sqlite3, time, json
db = sqlite3.connect('$state_db')
cur = db.execute('SELECT id, title, ended_at, source FROM sessions WHERE ended_at IS NOT NULL ORDER BY ended_at DESC LIMIT 5')
rows = [{'id': r[0], 'title': r[1], 'ended_at': r[2], 'source': r[3]} for r in cur.fetchall()]
db.close()
print(json.dumps({'count': len(rows), 'sessions': rows}))
" 2>/dev/null) || session_data=""
    if [ -n "$session_data" ]; then
        session_count=$(echo "$session_data" | python3 -c "import sys,json; print(json.load(sys.stdin)['count'])" 2>/dev/null || echo 0)
        latest_ts=$(echo "$session_data" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['sessions'][0]['ended_at'] if d['sessions'] else 0)" 2>/dev/null || echo 0)
        if [ "$(echo "$latest_ts > 0" | bc 2>/dev/null)" = "1" ] 2>/dev/null; then
            today_epoch=$(date '+%s')
            days_diff=$(( (today_epoch - $(printf "%.0f" "$latest_ts")) / 86400 ))
            if [ "$days_diff" -le 4 ]; then
                trend="✅ 近期有 session 写入 (${days_diff}天前)"
            else
                trend="⚠️ 最近 session 较早 (${days_diff}天前)，可能停滞"
            fi
        fi
        # 提取最近 session 日期用于报错信息
        latest_write=$(echo "$session_data" | python3 -c "
import sys, json
d = json.load(sys.stdin)
if d['sessions']:
    ts = d['sessions'][0]['ended_at']
    from datetime import datetime, timezone, timedelta
    cst = timezone(timedelta(hours=8))
    print(datetime.fromtimestamp(ts, tz=cst).strftime('%Y-%m-%d %H:%M'))
else:
    print('no sessions')
" 2>/dev/null || echo "unknown")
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
