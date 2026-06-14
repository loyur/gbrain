#!/usr/bin/env bash
set -uo pipefail

# Unified Upgrader Weekly — 每周六 07:00 Asia/Shanghai
# no-agent cron wrapper: calls cli.py, collects exit code, saves report
#
# Usage (manual):
#   bash scripts/cron/unified-upgrader-weekly.sh
#
# Via Hermes cron:
#   Registered as no-agent job "unified-upgrader-weekly" in cron/jobs.json

JOB_ID='unified-upgrader-weekly'
JOB_NAME='Unified Upgrader Weekly'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/unified-upgrader"
REPORT_DIR="$HERMES_HOME/reports/unified-upgrader"
STATE_DIR="$HERMES_HOME/state/unified-upgrader"

mkdir -p "$LOG_DIR" "$REPORT_DIR" "$STATE_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
today="$(date +%Y-%m-%d)"
run_log="$LOG_DIR/${stamp}.log"
report_json="$REPORT_DIR/${today}.json"

cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-unified-upgrader.XXXXXX.sh")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
cd /Users/loyuruan/.hermes

# Phase 1: check (always run — establishes baseline + detects updates)
python3 skills/unified-upgrader/cli.py \
  --run-mode check \
  --output "reports/unified-upgrader/$(date +%Y-%m-%d).json"

CHECK_RC=$?

# Phase 2: auto-update (only auto_update=true components)
# First run after baseline is established; subsequent runs apply updates.
# The cli.py auto-update mode:
#   - Only processes components with auto_update=true
#   - Runs update_cmd + smoke_cmd for each
#   - Rolls back on smoke failure
python3 skills/unified-upgrader/cli.py \
  --run-mode auto-update \
  --output "reports/unified-upgrader/$(date +%Y-%m-%d)-auto-update.json"

UPDATE_RC=$?

# Exit code: non-zero only if check itself failed
# (update failures are reported but don't fail the job — they're in the report)
if [ $CHECK_RC -ne 0 ]; then
  echo "ERROR: check phase failed (rc=$CHECK_RC)"
  exit $CHECK_RC
fi

echo "[SILENT] OK: check=ok update_rc=$UPDATE_RC"
exit 0
HERMES_CRON_COMMAND
chmod +x "$cmd_file"

echo "job_id=$JOB_ID"
echo "job_name=$JOB_NAME"
echo "mode=no_agent"
echo "log=$run_log"
echo "started_at=$(date -Iseconds)"

start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
duration=$((SECONDS - start))

echo "finished_at=$(date -Iseconds)"
echo "duration_s=$duration"
echo "exit_code=$rc"

# Save last-run state
cat > "$STATE_DIR/last-run.json" <<EOF
{
  "job_id": "$JOB_ID",
  "timestamp": "$(date -Iseconds)",
  "exit_code": $rc,
  "duration_s": $duration,
  "log": "$run_log",
  "report": "$report_json"
}
EOF

exit $rc
