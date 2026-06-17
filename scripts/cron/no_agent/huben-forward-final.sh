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

# Early output to prevent 0-byte diagnostic stalls.
# Fresh-verified 2026-06-18: run_log uses a fresh timestamp per invocation, so `>`
# and `tee -a` are equivalent for a non-pre-existing file — both leave 0 bytes if
# SIGKILLed before write flushes. The 06-17 23:00 0-byte root cause was jetsam
# SIGKILL during startup under memory pressure, NOT `>` truncation. Keeping `>`.
echo "[$(date -Iseconds)] starting huben-forward-final (timeout 12600s)" > "$run_log"

# Preflight health check — use absolute path so it works regardless of
# HERMES_HOME pointing to a profile subdirectory (observed qinglong).
# CDP 常驻已退役（API 直发为主路径），跳过 CDP 端口检查。
export HUBEN_SKIP_CDP_CHECK="${HUBEN_SKIP_CDP_CHECK:-1}"
source "/Users/loyuruan/.hermes/scripts/cron/lib/huben_health_check.sh"

# Memory pressure pre-check — soft degrade on high pressure to mitigate OOM SIGKILL.
# macOS kern.memorystatus_vm_pressure_level: 1=normal 2=warn 3=urgent 4=critical
_mem_lvl="$(sysctl -n kern.memorystatus_vm_pressure_level 2>/dev/null || echo 1)"
echo "[$(date -Iseconds)] mem_pressure_level=$_mem_lvl" >> "$run_log"
# Critical memory pressure (level 4): macOS jetsam is actively killing processes.
# Running forward here guarantees SIGKILL mid-run. Defer to next cron tick instead.
if [ "$_mem_lvl" -ge 4 ] 2>/dev/null; then
  echo "[$(date -Iseconds)] SKIP forward: mem_pressure=$_mem_lvl (critical) — deferring to next run" >> "$run_log"
  exit 0
fi
if [ "$_mem_lvl" -ge 3 ] 2>/dev/null; then
  echo "[$(date -Iseconds)] WARN high memory pressure (level=$_mem_lvl), soft-degrade: capping FORWARD_ZSXQ_LIMIT=80" >> "$run_log"
  export FORWARD_ZSXQ_LIMIT=80
fi

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc 'set -o pipefail; mkdir -p /Users/loyuruan/.hermes/logs/system_crontab; LOG=/Users/loyuruan/.hermes/logs/system_crontab/huben-forward-final.log; FORWARD_DRAIN_ALL=1 FORWARD_SOFT_TIMEOUT=9000 FORWARD_HARD_TIMEOUT=12600 FORWARD_ZSXQ_DELAY_SECONDS=45 FORWARD_ZSXQ_JITTER_SECONDS=5 /bin/bash /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/run_forward_zsjx.sh > "$LOG" 2>&1; RC=$?; echo "转发日志: $LOG"; echo "---最后20行---"; tail -20 "$LOG" 2>/dev/null | head -20; echo "---"; echo "HERMES_CRON_EXIT huben-forward-final rc=$RC"; exit $RC'
HERMES_CRON_COMMAND
chmod +x "$cmd_file"

started_at="$(date -Iseconds)"
start=$SECONDS
_HARD_TIMEOUT=12600

# Run the forward command once with gtimeout process-group kill.
_run_forward_once() {
  if command -v gtimeout >/dev/null 2>&1; then
    # Process-group kill: gtimeout's SIGTERM/SIGKILL only reaches the wrapper
    # shell, leaving the forwarder (zsh→python→node browser) running past the
    # hermes cron script_timeout (14400s). Job control (set -m) puts the child
    # tree in its own process group; after gtimeout returns we kill the whole
    # group so the hard-timeout actually terminates the forward process tree.
    set -m
    gtimeout --kill-after=60 "$_HARD_TIMEOUT" /bin/bash "$cmd_file" >>"$run_log" 2>&1 &
    local _grp=$!
    wait "$_grp" 2>/dev/null
    local _rc=$?
    kill -KILL -"$_grp" 2>/dev/null || true
    set +m
    return "$_rc"
  else
    echo "[WARN] gtimeout not found, running without hard-timeout wrapper" >>"$run_log"
    /bin/bash "$cmd_file" >>"$run_log" 2>&1
    return $?
  fi
}

_run_forward_once
rc=$?

# A1: SIGKILL 外层重试 — macOS launchd/RunningBoard 偶发 SIGKILL 或瞬时内存压力
# 可能在运行中段杀进程（family B：非零字节 run_log、forward.log 戛然而止无 traceback）。
# 转发是幂等的（forwarded_to_huben mark + 幂等查询），重跑会跳过已 mark 的记录从断点
# 继续，所以重试安全。最多 1 次，不写 while 循环避免长任务叠跑。
if [ "$rc" -eq -9 ] || [ "$rc" -eq 137 ]; then
  _mem_lvl_now="$(sysctl -n kern.memorystatus_vm_pressure_level 2>/dev/null || echo 1)"
  echo "[$(date -Iseconds)] exit $rc (SIGKILL), diag: mem_pressure=$_mem_lvl_now, forward.log tail:" >> "$run_log"
  tail -5 /Users/loyuruan/.hermes/logs/system_crontab/huben-forward-final.log 2>/dev/null | sed 's/^/  | /' >> "$run_log" || echo "  | (forward.log not found)" >> "$run_log"
  echo "[$(date -Iseconds)] retrying once in 30s — forward is idempotent" >> "$run_log"
  sleep 30
  _run_forward_once
  rc=$?
fi
# gtimeout rc=124 = hard-timeout reached. For final drain-all, partial forward
# within the budget is the designed behavior (remaining items are picked up by
# regular rounds), so normalize to success rather than reporting cron failure.
if [ "${rc:-0}" -eq 124 ]; then
  echo "[$(date -Iseconds)] hard-timeout ${_HARD_TIMEOUT}s reached, partial forward completed (rc 124->0)" >> "$run_log"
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
  # success: stdout 留空, scheduler 按"无输出"规则静默; 本地日志 $run_log 完整保留
  exit 0
fi
exit "$rc"
