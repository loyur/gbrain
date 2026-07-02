#!/usr/bin/env bash
# Weekly reports/ retention cleanup (Sunday 03:30).
# Runs the retention cleaner with --apply under cron context.
# 成功静默，出错报告模式
set -uo pipefail
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="/tmp/cron_logs"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/reports_retention_cleanup_sunday_${stamp}.log"

cd "$HERMES_HOME"
HERMES_CRON=1 python3 scripts/cleanup_reports_retention.py --apply --days 30 >"$run_log" 2>&1
rc=$?

if [ "$rc" -eq 0 ]; then
  # 成功静默
  exit 0
fi

echo "【ERROR】reports-retention-cleanup-sunday failed, exit=$rc, log=$run_log"
tail -20 "$run_log"
exit "$rc"
