#!/usr/bin/env bash
set -uo pipefail

JOB_ID='huben-forward-regular'
JOB_NAME='虎贲发帖-常规轮'
COMMAND_SHA256='ad9a7c8bba5df00596a719ec5ed3a61a79ee4801f7e18c09891b2d66a220521a'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/huben-forward-regular_${stamp}.log"
# macOS mktemp requires X's at end of template; .sh suffix breaks randomization
# (observed: creates literal XXXXXX.sh, so every run collides on same name)
# 坑8a 修复：模板必须以 .XXXXXX 结尾（无 .sh 后缀），见 cron_guard::mktemp_safe
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-huben-forward-regular.XXXXXX")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

# Early output to prevent 0-byte diagnostic stalls
echo "[$(date -Iseconds)] starting huben-forward-regular (timeout 3000s)" > "$run_log"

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

# Preflight health check — use absolute path so it works regardless of
# HERMES_HOME pointing to a profile subdirectory (observed qinglong).
# CDP 常驻已退役（API 直发为主路径），跳过 CDP 端口检查。
export HUBEN_SKIP_CDP_CHECK="${HUBEN_SKIP_CDP_CHECK:-1}"
source "/Users/loyuruan/.hermes/scripts/cron/lib/huben_health_check.sh"

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc "set -o pipefail; mkdir -p /Users/loyuruan/.hermes/logs/system_crontab && FORWARD_ZSXQ_LIMIT=40 FORWARD_ZSXQ_DELAY_SECONDS=12 FORWARD_ZSXQ_JITTER_SECONDS=5 /bin/bash /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/run_forward_zsjx.sh 2>&1 | tee -a /Users/loyuruan/.hermes/logs/system_crontab/huben-forward-regular.log"
HERMES_CRON_COMMAND
chmod +x "$cmd_file"

started_at="$(date -Iseconds)"
start=$SECONDS
_HARD_TIMEOUT=3000

# Run the forward command once with gtimeout process-group kill.
_run_forward_once() {
  if command -v gtimeout >/dev/null 2>&1; then
    # Process-group kill: gtimeout's SIGTERM/SIGKILL only reaches the wrapper
    # shell, leaving the forwarder (zsh→python→node browser) running past the
    # hermes cron script_timeout. Job control (set -m) puts the child tree in
    # its own process group; after gtimeout returns we kill the whole group so
    # the hard-timeout actually terminates the forward process tree.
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
# 可能在启动期/运行中段杀进程（I-005：exit 137 / 0 字节 / 225 字节 Killed:9 家族）。
# 转发是幂等的（forwarded_to_huben mark + 幂等查询），重跑会跳过已 mark 的记录从断点
# 继续，所以重试安全。最多 1 次，不写 while 循环避免长任务叠跑。
if [ "$rc" -eq -9 ] || [ "$rc" -eq 137 ]; then
  _mem_lvl_now="$(sysctl -n kern.memorystatus_vm_pressure_level 2>/dev/null || echo 1)"
  echo "[$(date -Iseconds)] exit $rc (SIGKILL), diag: mem_pressure=$_mem_lvl_now, forward.log tail:" >> "$run_log"
  tail -5 /Users/loyuruan/.hermes/logs/system_crontab/huben-forward-regular.log 2>/dev/null | sed 's/^/  | /' >> "$run_log" || echo "  | (forward.log not found)" >> "$run_log"
  echo "[$(date -Iseconds)] retrying once in 30s — forward is idempotent" >> "$run_log"
  sleep 30
  _run_forward_once
  rc=$?
fi
# 注：regular 不做 gtimeout 124→0 normalization（与 final drain-all 语义不同）。
# regular 是有界轮（FORWARD_ZSXQ_LIMIT=25 ×30s ≈12min，hard-timeout 3000s = 4 倍余量），
# rc=124 = 真挂起，应报失败告警，不应掩盖。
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
