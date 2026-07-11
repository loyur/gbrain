#!/usr/bin/env bash
set -uo pipefail

JOB_ID='0356fe5a84e2'
JOB_NAME='housekeep-daily-merged'
COMMAND_SHA256='placeholder'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/housekeep_daily_merged_${stamp}.log"

# ============================================================
# Phase 1: Python housekeep (WAL checkpoint, DB optimize,
#          log rotation, backup pruning, cache cleanup, etc.)
# ============================================================
echo "=== Phase 1: Hermes housekeep ===" >>"$run_log" 2>&1
cd "$HERMES_HOME" || { echo "ERROR: cd to $HERMES_HOME failed" >>"$run_log"; exit 1; }
/usr/bin/env python3 "$HERMES_HOME/scripts/housekeep_hermes.py" >>"$run_log" 2>&1
HK_RC=$?
echo "housekeep exit code: $HK_RC" >>"$run_log"

# ============================================================
# Phase 2: Log cleanup — purge old no_agent subdirs + SF cleanup
# ============================================================
echo "=== Phase 2: Log cleanup ===" >>"$run_log" 2>&1

# Purge no_agent subdirectories older than 30 days
find "$HERMES_HOME/logs/cron/no_agent" -mindepth 1 -maxdepth 1 -type d -mtime +30 -exec rm -rf {} + 2>/dev/null

# SupremeFormless cleanup logs
/bin/zsh -lc "cd $HERMES_HOME/skills/SupremeFormless && /bin/bash scripts/cleanup_logs.sh >> $HERMES_HOME/logs/supremeformless/cleanup_cron.log 2>&1 && echo HERMES_CRON_OK cleanup-logs"

LC_RC=$?
echo "log cleanup exit code: $LC_RC" >>"$run_log"

# ============================================================
# Summary
# ============================================================
TOTAL_RC=0
[ "$HK_RC" -ne 0 ] && TOTAL_RC=$HK_RC
[ "$LC_RC" -ne 0 ] && TOTAL_RC=$LC_RC

if [ "$TOTAL_RC" -eq 0 ]; then
  echo "[OK] housekeep+log-cleanup completed successfully at $(date -Iseconds)" >>"$run_log"
  exit 0
fi

echo "job_id=$JOB_ID"
echo "job_name=$JOB_NAME"
echo "mode=no_agent"
echo "log=$run_log"
echo "started_at=$(date -Iseconds)"
echo "finished_at=$(date -Iseconds)"
echo "duration_seconds=0"
echo "status=failed"
echo "exit_code=$TOTAL_RC"
if [ -s "$run_log" ]; then
  echo "--- output_tail ---"
  tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
else
  echo "output=(empty)"
fi
exit 0
