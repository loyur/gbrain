#!/usr/bin/env bash
# Unified Upgrader Weekly — 每周六 07:00 Asia/Shanghai
# Mode (B): 全自动 apply + 安全网
# 成功静默，出错报告模式
set -uo pipefail

JOB_ID='unified-upgrader-weekly'
JOB_NAME='Unified Upgrader Weekly (B-auto)'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="/tmp/cron_logs"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/unified-upgrader-weekly_${stamp}.log"

cd "$HERMES_HOME"
python3 skills/unified-upgrader/cli.py run --all >"$run_log" 2>&1
rc=$?

if [ "$rc" -eq 0 ]; then
  # 成功静默
  exit 0
fi

echo "【ERROR】${JOB_ID} (${JOB_NAME}) failed, exit=$rc, log=$run_log"
tail -20 "$run_log"
exit "$rc"
