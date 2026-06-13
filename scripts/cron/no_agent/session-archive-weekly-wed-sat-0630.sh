#!/usr/bin/env bash
set -uo pipefail

JOB_ID='session-archive-weekly-wed-sat-0630'
JOB_NAME='session-archive-weekly'
COMMAND_SHA256='16505105dac016cd2f83fc317f66fbce7f8de7a500d654d4021fa2af3845d09c'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/session-archive-weekly-wed-sat-0630_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-session-archive-weekly-wed-sat-0630.XXXXXX.sh")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc 'set -euo pipefail; cd /Users/loyuruan/.hermes && mkdir -p logs/session_archive && /usr/bin/env python3 /Users/loyuruan/.hermes/scripts/compact_session.py --agents main qinglong zhuque xuanwu baihu >> logs/session_archive/session_archive_weekly_cron.log 2>&1; /usr/bin/env python3 scripts/session_archive_weekly.py --agents qinglong zhuque xuanwu baihu main >> logs/session_archive/session_archive_weekly_cron.log 2>&1 && echo HERMES_CRON_OK session-archive-weekly'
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
elapsed=$((SECONDS - start))

echo "finished_at=$(date -Iseconds)"
echo "duration_seconds=$elapsed"
if [ "$rc" -eq 0 ]; then
  echo "status=ok"
  echo "HERMES_CRON_OK $JOB_ID"
else
  echo "status=failed"
  echo "exit_code=$rc"
fi
if [ -s "$run_log" ]; then
  echo "--- output_tail ---"
  tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
else
  echo "output=(empty)"
fi
exit "$rc"
