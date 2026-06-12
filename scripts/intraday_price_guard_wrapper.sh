#!/bin/zsh
# 盘中行情刷新包装脚本 — 由 launchd 每 3 分钟调用
# 内部判断交易日 + 交易时段，非交易时段直接退出

set -eu
set -o pipefail

BASE_DIR="$HOME/.hermes/skills/SupremeFormless"
LOG_DIR="$HOME/.hermes/logs/supremeformless/intraday_price_guard"
PYTHON="$BASE_DIR/venv/bin/python"
SCRIPT="$BASE_DIR/scripts/intraday_price_guard.py"

TODAY=$(date +%Y%m%d 2>/dev/null || date -j +%Y%m%d)
HOUR=$(date +%H 2>/dev/null || date -j +%H)
MINUTE=$(date +%M 2>/dev/null || date -j +%M)
DOW=$(date +%w 2>/dev/null || date -j +%w)

# 周末跳过
if [ "$DOW" = "0" ] || [ "$DOW" = "6" ]; then
    exit 0
fi

# 9:00 之前或 15:00 及之后跳过
if [ "$HOUR" -lt 9 ] || [ "$HOUR" -ge 15 ]; then
    exit 0
fi

# 午休 11:30-12:59 跳过
if [ "$HOUR" = "11" ] && [ "$MINUTE" -ge 30 ]; then
    exit 0
fi
if [ "$HOUR" = "12" ]; then
    exit 0
fi

mkdir -p "$LOG_DIR"
"$PYTHON" "$SCRIPT" >> "${LOG_DIR}/${TODAY}.log" 2>&1
