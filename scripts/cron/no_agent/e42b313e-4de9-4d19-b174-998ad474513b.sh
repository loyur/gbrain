#!/usr/bin/env bash
set -uo pipefail

JOB_ID='e42b313e-4de9-4d19-b174-998ad474513b'
JOB_NAME='rainevo-maintain'
COMMAND_SHA256='1576f0ca939607fdee8c80236384a4f7898bd61ad5e4260b973af4862886bad5'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/e42b313e-4de9-4d19-b174-998ad474513b_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-e42b313e-4de9-4d19-b174-998ad474513b.XXXXXX")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

# cron_guard: 共享加固原语（内存预检 + SIGKILL 诊断），见 scripts/cron/lib/cron_guard.sh
# 详见 incidents/2026-06-17..18-I001~I005：macOS 机会性 SIGKILL 反复杀 cron 进程
source "${HERMES_HOME:-/Users/loyuruan/.hermes}/scripts/cron/lib/cron_guard.sh"
cron_guard::early_stamp "$run_log" "$JOB_ID"
if ! _mem_lvl="$(cron_guard::mem_preflight "$run_log" "$JOB_ID")"; then
  # critical 内存压力(level>=4): jetsam 正在杀进程，跳过本次等下个 cron tick
  exit 0
fi

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc 'set -euo pipefail; cd /Users/loyuruan/.hermes && [ -x /Users/loyuruan/.hermes/skills/rainevo/cron/maintain.sh ] && /Users/loyuruan/.hermes/skills/rainevo/cron/maintain.sh > /Users/loyuruan/.hermes/logs/rainevo_maintain_cron.log 2>&1; # ---- dialog_sediment: 23:00 轮次额外步骤 ----; current_hour=$(date +%H); if [ "$current_hour" = "23" ]; then echo "[$(date -Iseconds)] rainevo-maintain: 23:00 window — running dialog_sediment..." >> /Users/loyuruan/.hermes/logs/rainevo_maintain_cron.log 2>&1; export HOME="${HOME:-/Users/loyuruan}"; export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"; source /Users/loyuruan/.hermes/.env 2>/dev/null || true; export PYTHONPATH="/Users/loyuruan/.hermes:${PYTHONPATH:-}"; /Users/loyuruan/.hermes/venvs/no-agent-runtime/bin/python /Users/loyuruan/.hermes/scripts/cron/dialog_sediment.py 2>>/Users/loyuruan/.hermes/logs/cron/dialog_sediment_stderr.log && echo "[$(date -Iseconds)] rainevo-maintain: dialog_sediment OK" >> /Users/loyuruan/.hermes/logs/rainevo_maintain_cron.log 2>&1 || echo "[$(date -Iseconds)] rainevo-maintain: dialog_sediment FAILED (non-fatal)" >> /Users/loyuruan/.hermes/logs/rainevo_maintain_cron.log 2>&1; else echo "[$(date -Iseconds)] rainevo-maintain: hour=$current_hour, skipping dialog_sediment (only 23:00)" >> /Users/loyuruan/.hermes/logs/rainevo_maintain_cron.log 2>&1; fi'
HERMES_CRON_COMMAND
chmod +x "$cmd_file"


start=$SECONDS
/bin/bash "$cmd_file" >"$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))


if [ "$rc" -eq 0 ]; then
  # success: stdout 留空, scheduler 按"无输出"规则静默; 本地日志 $run_log 完整保留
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
exit 0
