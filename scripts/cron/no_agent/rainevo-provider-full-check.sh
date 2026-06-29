#!/usr/bin/env bash
# rainevo-provider-full-check — no_agent 版
# 工作日 09:00 完整检查 Rainevo Memory Provider 健康（7 项检查 + 结论）
# 来源：原 agentTurn prompt d9ff8cf23b33，转 no_agent 消除 Broken pipe（参照 quick-check 02fc0be2）
set -uo pipefail

HERMES="$HOME/.hermes"
GRAIN_EXEC="$HERMES/skills/rainevo/scripts/gbrain_exec.sh"
LOG_DIR="$HERMES/logs"

echo "# Rainevo Provider 完整健康检查 — $(date '+%Y-%m-%d %H:%M')"
echo ""

# ---------- 1. gbrain 基础查询 ----------
echo "## 1. gbrain 基础查询"
query_ok="❌"
if query_out=$("$GRAIN_EXEC" query --query "hermes-session crystallization" --limit 5 2>/dev/null); then
    query_hits=$(echo "$query_out" | grep -c '^\[0\.' || true)
    echo "- 查询返回条数: **${query_hits:-0}**"
    if [ "${query_hits:-0}" -gt 0 ] 2>/dev/null; then
        echo "- score/slug 格式: ✅ 正常"
        echo '```'
        echo "$query_out" | head -3
        echo '```'
        query_ok="✅"
    else
        echo "- score/slug 格式: ⚠️ 无命中或格式异常"
    fi
else
    echo "- ❌ gbrain query 失败"
fi
echo ""

# ---------- 2. hermes-session 页面统计 ----------
echo "## 2. hermes-session 页面统计"
session_count=0
if session_out=$("$GRAIN_EXEC" list --type hermes-session 2>/dev/null); then
    session_count=$(echo "$session_out" | grep -c . || true)
    echo "- 页面数: **${session_count:-0}**"
else
    echo "- ❌ gbrain list 失败"
fi
echo ""

# ---------- 3. 日志检查（最近写入痕迹） ----------
echo "## 3. 日志检查"
echo "### 3.1 最近日志文件"
echo '```'
ls -lt "$LOG_DIR/" 2>/dev/null | head -5
echo '```'
echo ""
echo "### 3.2 prefetch/sync_turn 调用痕迹（最近 20 条）"
if grep_out=$(grep -h "rainevo\|RainevoMemoryProvider\|prefetch\|sync_turn" "$LOG_DIR"/*.log 2>/dev/null | tail -20); then
    if [ -n "$grep_out" ]; then
        echo '```'
        echo "$grep_out"
        echo '```'
    else
        echo "- 无 prefetch/sync_turn 痕迹"
    fi
else
    echo "- 无匹配日志"
fi
echo ""

# ---------- 4. gbrain 自身健康检查 ----------
echo "## 4. gbrain 自身健康检查 (doctor)"
doctor_ok="❌"
if doctor_out=$("$GRAIN_EXEC" doctor --fast 2>&1); then
    # 末行形如 "Brain checks:  100/100  (category penalty)"
    brain_score=$(echo "$doctor_out" | grep -oE 'Brain checks:\s*[0-9]+/[0-9]+' | grep -oE '[0-9]+/[0-9]+' | tail -1)
    warn_count=$(echo "$doctor_out" | grep -c '\[WARN\]' || true)
    echo "- Brain checks: **${brain_score:-N/A}**"
    echo "- WARN 数: **${warn_count:-0}**"
    echo '```'
    echo "$doctor_out" | grep -E '\[(OK|WARN|ERROR)\]' | head -12
    echo '```'
    # 100/100 视为健康
    if [ "${brain_score:-0/0}" = "100/100" ]; then
        doctor_ok="✅"
    fi
else
    echo "- ❌ gbrain doctor 失败"
    echo '```'
    echo "$doctor_out" | head -10
    echo '```'
fi
echo ""

# ---------- 5. 3 日写入趋势 ----------
# gbrain 无历史快照，改取 hermes-session 页面中出现过的不同日期（降序），
# 用「最近 3 个写入日期」作为增长趋势的代理指标。
echo "## 5. 最近写入日期趋势（hermes-session）"
if [ "${session_count:-0}" -gt 0 ] 2>/dev/null && [ -n "${session_out:-}" ]; then
    # list 输出第 3 列为日期（YYYY-MM-DD），取最近 3 个不同日期
    recent_dates=$(echo "$session_out" | awk '{print $3}' | sort -ru | head -3)
    latest_write=$(echo "$recent_dates" | head -1)
    echo "- 最近写入日期: **${latest_write:-N/A}**"
    echo "- 最近 3 个写入日期:"
    echo '```'
    echo "$recent_dates"
    echo '```'
    # 判断最近写入是否在 2 天内（工作日 09:00 检查，前一天的结晶应已落库）
    today=$(date '+%Y-%m-%d')
    if [ -n "${latest_write:-}" ]; then
        # 简单字符串比较：最新写入 >= 昨天
        yesterday=$(date -v-1d '+%Y-%m-%d' 2>/dev/null || date -d 'yesterday' '+%Y-%m-%d' 2>/dev/null || true)
        if [ -n "${yesterday:-}" ] && [[ "$latest_write" > "$yesterday" || "$latest_write" == "$yesterday" ]]; then
            trend="✅ 近期有增长"
        else
            trend="⚠️ 最近写入较早，可能停滞"
        fi
    else
        trend="⚠️ 无法判断"
    fi
    echo "- 趋势: **$trend**"
else
    latest_write=""
    trend="⚠️ 无 hermes-session 数据"
    echo "- 无 hermes-session 页面，无法判断趋势"
fi
echo ""

# ---------- 6. 日志异常统计（最近 24h） ----------
echo "## 6. 日志异常统计 (gateway.log)"
failed_count=0
error_count=0
warning_count=0
if [ -f "$LOG_DIR/gateway.log" ]; then
    failed_count=$(grep -c "Rainevo.*failed" "$LOG_DIR/gateway.log" 2>/dev/null) || failed_count=0
    error_count=$(grep -c "Rainevo.*error" "$LOG_DIR/gateway.log" 2>/dev/null) || error_count=0
    warning_count=$(grep -c "Rainevo.*warning" "$LOG_DIR/gateway.log" 2>/dev/null) || warning_count=0
    echo "- failed: **$failed_count**"
    echo "- error: **$error_count**"
    echo "- warning: **$warning_count**"
else
    echo "- gateway.log 不存在"
fi
echo ""

# ---------- 7. 最近 5 条异常详情 ----------
echo "## 7. 最近 5 条异常详情"
total_anomaly=$((failed_count + error_count))
if [ "$total_anomaly" -gt 0 ] 2>/dev/null; then
    echo '```'
    grep "Rainevo.*failed\|Rainevo.*error" "$LOG_DIR/gateway.log" 2>/dev/null | tail -5 || true
    echo '```'
else
    echo "- 无 failed/error 异常"
fi
echo ""

# ---------- 结论 ----------
# 标准（来自原 prompt）：
#   ✅ 正常：页面数 > 0，最近 24h 有写入，异常数 == 0，gbrain health 正常
#   ⚠️ 关注：连续 3 天无增长，或异常数 1-5
#   🚨 异常：连续失败数 > 5，或 gbrain health 异常
echo "---"
echo "**结论**"
echo "- 页面数: ${session_count:-0}"
echo "- 最近写入: ${latest_write:-N/A}"
echo "- 趋势: ${trend:-N/A}"
echo "- 异常 failed/error: ${total_anomaly:-0} (warn ${warning_count:-0})"
echo "- gbrain doctor: ${doctor_ok:-❌} (${brain_score:-N/A})"
echo "- 基础查询: ${query_ok:-❌}"
echo ""
total_anomaly_str="${total_anomaly:-0}"
if [ "${brain_score:-0/0}" != "100/100" ]; then
    verdict="🚨 异常：gbrain doctor 不健康"
elif [ "${total_anomaly_str:-0}" -gt 5 ] 2>/dev/null; then
    verdict="🚨 异常：连续失败数 > 5"
elif [ "${total_anomaly_str:-0}" -ge 1 ] 2>/dev/null; then
    verdict="⚠️ 关注：异常数 ${total_anomaly_str}"
elif [[ "${trend:-}" == *"停滞"* ]]; then
    verdict="⚠️ 关注：最近写入停滞"
elif [[ "${trend:-}" == *"无法判断"* ]]; then
    verdict="⚠️ 关注：趋势无法判断"
elif [ "${session_count:-0}" -gt 0 ] 2>/dev/null && [ "${query_ok:-}" = "✅" ]; then
    verdict="✅ 正常"
else
    verdict="⚠️ 关注：部分检查未通过"
fi
echo "**状态: ${verdict}**"
echo "**运行: $(date '+%Y-%m-%d %H:%M:%S')**"
