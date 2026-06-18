#!/usr/bin/env bash
set -uo pipefail

JOB_ID='zsxq-notebooklm-md-ingest-2200'
JOB_NAME='知识星球 NotebookLM Markdown 编译入库'
COMMAND_SHA256='551dd186e3b489567eda5b0fe0979fcab3fe24485768dab93e98b2aca954f7aa'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/zsxq-notebooklm-md-ingest-2200_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-zsxq-notebooklm-md-ingest-2200.XXXXXX")"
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
/bin/zsh -lc 'set -euo pipefail; mkdir -p /Users/loyuruan/.hermes/logs/system_crontab /Users/loyuruan/.hermes/logs/supremeformless/crawler_runs; cd /Users/loyuruan/.hermes; LOG_BASE=/Users/loyuruan/.hermes/logs/supremeformless/crawler_runs; PYTHONPATH=/Users/loyuruan/.hermes NOTEBOOKLM_HOME=/Users/loyuruan/.notebooklm NOTEBOOKLM_BACKEND=${NOTEBOOKLM_BACKEND:-cli} NOTEBOOKLM_PY_PROFILE=${NOTEBOOKLM_PY_PROFILE:-hermes} NOTEBOOKLM_RESPONSE_WAIT_MS=${NOTEBOOKLM_RESPONSE_WAIT_MS:-120000} /Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/run_zsxq_notebooklm_ingest.py --mode finalize --limit 12 --compile --pretty >> "${LOG_BASE}/zsxq_notebooklm_finalize_$(date +%Y%m%d_%H%M%S).log" 2>&1'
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
exit "$rc"
