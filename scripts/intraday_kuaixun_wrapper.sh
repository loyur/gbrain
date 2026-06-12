#!/bin/zsh
# 盘中快讯监控 + 止盈止损检查包装脚本 — 由 launchd 每 5 分钟调用
# 委托 cron_intraday_kuaixun_qmt_stopcheck.sh（内含交易日校验）

set -eu
set -o pipefail

TODAY=$(date +%Y%m%d 2>/dev/null || date -j +%Y%m%d)
HOUR=$(date +%H 2>/dev/null || date -j +%H)
DOW=$(date +%w 2>/dev/null || date -j +%w)

# 周末跳过
if [ "$DOW" = "0" ] || [ "$DOW" = "6" ]; then
    exit 0
fi

# 9:00 之前或 15:00 及之后跳过
if [ "$HOUR" -lt 9 ] || [ "$HOUR" -ge 15 ]; then
    exit 0
fi

# 委托原始脚本（它自己有交易日和时段校验）
LOG_DIR="$HOME/.hermes/logs/supremeformless/intraday_kuaixun_monitor"
mkdir -p "$LOG_DIR"
~/.hermes/skills/SupremeFormless/scripts/cron_intraday_kuaixun_qmt_stopcheck.sh >> "${LOG_DIR}/${TODAY}.log" 2>&1
