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
# (observed: creates literal ...XXXXXX.sh, so every run collides on same name)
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
/bin/zsh -lc "set -o pipefail; mkdir -p /Users/loyuruan/.hermes/logs/system_crontab && FORWARD_ZSXQ_LIMIT=25 FORWARD_ZSXQ_DELAY_SECONDS=30 FORWARD_ZSXQ_JITTER_SECONDS=5 /bin/bash /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/run_forward_zsjx.sh 2>&1 | tee -a /Users/loyuruan/.hermes/logs/system_crontab/huben-forward-regular.log"
HERMES_CRON_COMMAND
chmod +x "$cmd_file"

started_at="$(date -Iseconds)"
start=$SECONDS
if command -v gtimeout >/dev/null 2>&1; then
  gtimeout --kill-after=60 3000 /bin/bash "$cmd_file" >"$run_log" 2>&1
else
  echo "[WARN] gtimeout not found, running without hard-timeout wrapper" >>"$run_log"
  /bin/bash "$cmd_file" >"$run_log" 2>&1
fi
rc=$?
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
