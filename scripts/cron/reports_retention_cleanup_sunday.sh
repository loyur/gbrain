#!/usr/bin/env bash
# Weekly reports/ retention cleanup (Sunday 03:30).
# Runs the retention cleaner with --apply under cron context.
set -uo pipefail
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
cd "$HERMES_HOME"
HERMES_CRON=1 python3 scripts/cleanup_reports_retention.py --apply --days 30
