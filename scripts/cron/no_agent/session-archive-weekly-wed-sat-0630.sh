#!/usr/bin/env bash
set -euo pipefail

JOB_ID='session-archive-weekly-wed-sat-0630'
JOB_NAME='session-archive-weekly'
COMMAND_SHA256='b3536224134dab386f8dbba8824f48a0526406e781100ca892f3f3ecb7e7f9ee'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
export HOME="${HOME:-/Users/loyuruan}"
export HERMES_HOME
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/session-archive-weekly-wed-sat-0630_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-session-archive-weekly-wed-sat-0630.XXXXXX.sh")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
#!/usr/bin/env bash
set -euo pipefail
export HOME="${HOME:-/Users/loyuruan}"
export HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "$HERMES_HOME"
mkdir -p logs/session_archive
/Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python --version
/Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python /Users/loyuruan/.hermes/scripts/compact_session.py --agents main qinglong zhuque xuanwu baihu >> logs/session_archive/session_archive_weekly_cron.log 2>&1
/Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python scripts/session_archive_weekly.py --agents qinglong zhuque xuanwu baihu main >> logs/session_archive/session_archive_weekly_cron.log 2>&1
echo HERMES_CRON_OK session-archive-weekly
HERMES_CRON_COMMAND
chmod +x "$cmd_file"


start=$SECONDS
/bin/bash "$cmd_file" >>"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))


if [ "$rc" -eq 0 ]; then
  echo "job_id=$JOB_ID"
  echo "job_name=$JOB_NAME"
  echo "mode=no_agent"
  echo "log=$run_log"
  echo "started_at=$(date -Iseconds)"
  echo "finished_at=$(date -Iseconds)"
  echo "duration_seconds=${elapsed:-0}"
  echo "status=ok"
  echo "exit_code=0"
  echo "log_lines=$(wc -l < "$run_log" 2>/dev/null || echo 0)"
  echo "log_size_bytes=$(wc -c < "$run_log" 2>/dev/null || echo 0)"
  echo "--- output_tail ---"
  tail -n "${HERMES_CRON_TAIL_LINES:-20}" "$run_log"
  exit 0
fi

echo "job_id=$JOB_ID"
echo "job_name=$JOB_NAME"
echo "mode=no_agent"
echo "log=$run_log"
echo "started_at=$(date -Iseconds)"
echo "finished_at=$(date -Iseconds)"
echo "duration_seconds=$elapsed"
echo "status=failed"
echo "exit_code=$rc"
if [ -s "$run_log" ]; then
  echo "--- output_tail ---"
  tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
else
  echo "output=(empty)"
fi
exit "$rc"
