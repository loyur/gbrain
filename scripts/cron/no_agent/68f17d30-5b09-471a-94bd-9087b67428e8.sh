#!/usr/bin/env bash
set -uo pipefail

JOB_ID='68f17d30-5b09-471a-94bd-9087b67428e8'
JOB_NAME='每日信息汇总-08:45（玄武增量-早间）'
# Legacy command-body metadata SHA (NOT actual file integrity — see A2 修正版).
COMMAND_BODY_SHA256='41f3bb2f0c82a1e2bfc13a2c2ecfe4219eaca6898a8ee63ca0d18c6fb9adb531'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/68f17d30-5b09-471a-94bd-9087b67428e8_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-68f17d30-5b09-471a-94bd-9087b67428e8.XXXXXX")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
cd /Users/loyuruan/.hermes && /Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python scripts/daily_info_daily_cron.py --window morning 2>&1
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
  # success: stdout 留空, scheduler 按"无输出"规则静默; 本地日志 $run_log 完整保留
  # NOTE: 此脚本前后有 11 行公共 echo (job_id/.../log_tail), 仅改 if 块无法让成功真正静默
  exit 0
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
