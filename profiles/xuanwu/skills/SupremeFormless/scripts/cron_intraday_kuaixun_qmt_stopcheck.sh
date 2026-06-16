#!/bin/zsh
set -eu
set -o pipefail

BASE_DIR="/Users/loyuruan/.hermes/workspace/skills/SupremeFormless"
LOG_DIR="/Users/loyuruan/.hermes/workspace/logs/supremeformless"
INTRADAY_LOG="${LOG_DIR}/intraday_kuaixun_monitor/$(date +%Y%m%d).log"
QMT_LOG="${LOG_DIR}/qmt_sim_stop_check/$(date +%Y%m%d).log"

set -a
source "${BASE_DIR}/.env"
set +a

# 交易日校验：仅交易日 9:12~15:00 窗口执行
TODAY=$(date +%Y%m%d)
HOUR=$(date +%H)
MINUTE=$(date +%M)

# 9:12 之前或 15:00 及之后直接跳过
if [ $HOUR -lt 9 ] || [ $HOUR -ge 15 ]; then
  exit 0
fi
if [ $HOUR -eq 9 ] && [ $MINUTE -lt 12 ]; then
  exit 0
fi

# 交易日缓存：每天只查一次 Tushare，避免每 3 分钟重复 API 调用
TRADE_DAY_CACHE="${LOG_DIR}/.trade_day_cache"
CACHE_TODAY=$(grep "^${TODAY}=" "$TRADE_DAY_CACHE" 2>/dev/null | cut -d= -f2 || echo "")
if [ -n "$CACHE_TODAY" ]; then
  IS_OPEN="$CACHE_TODAY"
elif [ -f "$TRADE_DAY_CACHE" ] && [ "$(stat -f %m "$TRADE_DAY_CACHE" 2>/dev/null)" -gt "$(date -j -f "%Y%m%d %H%M" "${TODAY} 0912" +%s 2>/dev/null || echo 0)" ]; then
  # 缓存文件在今日 9:12 之后更新过，且无今日条目 → 非交易日
  IS_OPEN="0"
else
  IS_OPEN=$("${BASE_DIR}/venv/bin/python" -c "
import tushare as ts
try:
    pro = ts.pro_api()
    cal = pro.trade_cal(start_date='${TODAY}', end_date='${TODAY}')
    if not cal.empty and cal.iloc[0]['is_open'] == 1:
        print('1')
    else:
        print('0')
except Exception:
    print('0')
")
  mkdir -p "$(dirname "$TRADE_DAY_CACHE")"
  echo "${TODAY}=${IS_OPEN}" >> "$TRADE_DAY_CACHE"
  # 只保留最近 30 天缓存
  tail -n 30 "$TRADE_DAY_CACHE" > "${TRADE_DAY_CACHE}.tmp" && mv "${TRADE_DAY_CACHE}.tmp" "$TRADE_DAY_CACHE"
fi

if [ "$IS_OPEN" != "1" ]; then
  exit 0
fi

mkdir -p "${LOG_DIR}/intraday_kuaixun_monitor" "${LOG_DIR}/qmt_sim_stop_check"
cd "${BASE_DIR}"

"${BASE_DIR}/venv/bin/python" scripts/intraday_kuaixun_monitor.py >> "$INTRADAY_LOG" 2>&1
INTRADAY_EXIT=$?

"${BASE_DIR}/venv/bin/python" qmt/scripts/sim_stop_check.py >> "$QMT_LOG" 2>&1
QMT_EXIT=$?

if [ "$INTRADAY_EXIT" -ne 0 ] || [ "$QMT_EXIT" -ne 0 ]; then
  echo "CRON_MERGED_CHECK_FAILED intraday_exit=${INTRADAY_EXIT} qmt_exit=${QMT_EXIT}"
  exit 1
fi

echo "OPENCLAW_CRON_OK intraday-qmt-merged"
exit 0
