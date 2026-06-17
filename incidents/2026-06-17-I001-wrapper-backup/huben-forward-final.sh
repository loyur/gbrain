#!/usr/bin/env bash
set -uo pipefail

JOB_ID='huben-forward-final'
JOB_NAME='虎贲发帖-末轮补发'
COMMAND_SHA256='cc265e17a0946a5e45d39ae935b01bf1ef21fbc2a95a3880e70e00a644bc8926'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/huben-forward-final_${stamp}.log"
# macOS mktemp requires X's at end of template; .sh suffix breaks randomization
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-huben-forward-final.XXXXXX")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

# Early output to prevent 0-byte diagnostic stalls
echo "[$(date -Iseconds)] starting huben-forward-final (timeout 12600s)" > "$run_log"

# Preflight health check — use absolute path so it works regardless of
# HERMES_HOME pointing to a profile subdirectory (observed qinglong).
# CDP 常驻已退役（API 直发为主路径），跳过 CDP 端口检查。
export HUBEN_SKIP_CDP_CHECK="${HUBEN_SKIP_CDP_CHECK:-1}"
source "/Users/loyuruan/.hermes/scripts/cron/lib/huben_health_check.sh"

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc 'set -o pipefail; mkdir -p /Users/loyuruan/.hermes/logs/system_crontab; LOG=/Users/loyuruan/.hermes/logs/system_crontab/huben-forward-final.log; FORWARD_DRAIN_ALL=1 FORWARD_SOFT_TIMEOUT=9000 FORWARD_HARD_TIMEOUT=12600 FORWARD_ZSXQ_DELAY_SECONDS=45 FORWARD_ZSXQ_JITTER_SECONDS=5 /bin/bash /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/run_forward_zsjx.sh > "$LOG" 2>&1; RC=$?; echo "转发日志: $LOG"; echo "---最后20行---"; tail -20 "$LOG" 2>/dev/null | head -20; echo "---"; echo "HERMES_CRON_EXIT huben-forward-final rc=$RC"; exit $RC'
HERMES_CRON_COMMAND
chmod +x "$cmd_file"

started_at="$(date -Iseconds)"
start=$SECONDS
_HARD_TIMEOUT=12600
if command -v gtimeout >/dev/null 2>&1; then
  # Process-group kill: gtimeout's SIGTERM/SIGKILL only reaches the wrapper
  # shell, leaving the forwarder (zsh→python→node browser) running past the
  # hermes cron script_timeout (14400s). Job control (set -m) puts the child
  # tree in its own process group; after gtimeout returns we kill the whole
  # group so the hard-timeout actually terminates the forward process tree.
  set -m
  gtimeout --kill-after=60 "$_HARD_TIMEOUT" /bin/bash "$cmd_file" >"$run_log" 2>&1 &
  _grp=$!
  wait "$_grp" 2>/dev/null
  rc=$?
  kill -KILL -"$_grp" 2>/dev/null || true
  set +m
else
  echo "[WARN] gtimeout not found, running without hard-timeout wrapper" >>"$run_log"
  /bin/bash "$cmd_file" >"$run_log" 2>&1
  rc=$?
fi
# gtimeout rc=124 = hard-timeout reached. For final drain-all, partial forward
# within the budget is the designed behavior (remaining items are picked up by
# regular rounds), so normalize to success rather than reporting cron failure.
if [ "${rc:-0}" -eq 124 ]; then
  echo "[$(date -Iseconds)] hard-timeout ${_HARD_TIMEOUT}s reached, partial forward completed (rc 124->0)" >>"$run_log"
  rc=0
fi
elapsed=$((SECONDS - start))

# 成功静默（无输出=不推送），失败才报错
if [ "$rc" -ne 0 ]; then
  echo "job_id=$JOB_ID"
  echo "job_name=$JOB_NAME"
  echo "mode=no_agent"
  echo "log=$run_log"
  echo "started_at=$started_at"
  echo "finished_at=$(date -Iseconds)"
  echo "duration_seconds=$elapsed"
  echo "status=failed"
  echo "exit_code=$rc"
  if [ -s "$run_log" ]; then
    echo "--- output_tail ---"
    tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
  fi
fi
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
  tail -n "${HERMES_CRON_TAIL_LINES:-80}" "$run_log"
fi
exit "$rc"
