#!/usr/bin/env bash
set -uo pipefail

# Cleanup stale HuggingFace cache files before anything else
find ~/.cache/huggingface/hub/ -name "*.incomplete" -delete 2>/dev/null

JOB_ID='zsxq-jych-attachment-ingest-1630'
JOB_NAME='知识星球附件本地提取+LLM摘要'
COMMAND_SHA256='b9f6ba68f508603943aeb1aae35323a838cece2e7e6d400e77fa104da32048ad'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/zsxq-jych-attachment-ingest-1630_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-zsxq-jych-attachment-ingest-1630.XXXXXX")"
cleanup() { rm -f "$cmd_file"; }
trap cleanup EXIT

# cron_guard: 共享加固原语（内存预检 + SIGKILL 诊断），见 scripts/cron/lib/cron_guard.sh
# 详见 incidents/2026-06-17..18-I001~I005：macOS 机会性 SIGKILL 反复杀 cron 进程
# 2026-07-11 fix: 连续4天(7/8-11)被jetsam SIGKILL — loadavg=30.44, MLX whisper内存尖峰
source "${HERMES_HOME:-/Users/loyuruan/.hermes}/scripts/cron/lib/cron_guard.sh"
cron_guard::early_stamp "$run_log" "$JOB_ID"

# ── Loadavg preflight (supplement to mem_preflight) ──────────────────────────
_load1="$(sysctl -n vm.loadavg 2>/dev/null | awk '{print $2}')"
_load1="${_load1:-0}"
echo "[$(date -Iseconds)] loadavg_1min=$_load1" >> "$run_log"
if awk "BEGIN{exit !($_load1 > 8)}"; then
  echo "[$(date -Iseconds)] SKIP $JOB_ID: loadavg_1min=$_load1 (>8) — deferring to next run" >> "$run_log"
  exit 0
fi

if ! _mem_lvl="$(cron_guard::mem_preflight "$run_log" "$JOB_ID")"; then
  # critical 内存压力(level>=4): jetsam 正在杀进程，跳过本次等下个 cron tick
  exit 0
fi
# 2026-07-11 fix: lower the mem_preflight skip threshold to level>=2
# jetsam 在 pressure=2+ 时就开始杀后台进程，不等 critical
if awk "BEGIN{exit !($_mem_lvl >= 2)}"; then
  echo "[$(date -Iseconds)] SKIP $JOB_ID: mem_pressure=$_mem_lvl (>=2) — jetsam risk, deferring" >> "$run_log"
  exit 0
fi

# ── Memory-aware whisper model downgrade ──────────────────────────────
_free_pages="$(sysctl -n vm.page_free_count 2>/dev/null || echo 0)"
if [ "$_free_pages" -lt 200000 ] 2>/dev/null; then
    export ZSXQ_AUDIO_PARALLEL=1
    echo "[$(date -Iseconds)] LOW MEM (free_pages=$_free_pages): force serial transcribe" >> "$run_log"
fi

cat > "$cmd_file" <<'HERMES_CRON_COMMAND'
/bin/zsh -lc 'set -euo pipefail; mkdir -p /Users/loyuruan/.hermes/logs/system_crontab /Users/loyuruan/.hermes/logs/supremeformless/crawler_runs; cd /Users/loyuruan/.hermes; LOG_BASE=/Users/loyuruan/.hermes/logs/supremeformless/crawler_runs; DETAIL_LOG="${LOG_BASE}/zsxq_notebooklm_upload_$(date +%Y%m%d_%H%M%S).log"; ZSXQ_DISABLE_MLX_WHISPER=1 ZSXQ_NOTEBOOKLM_LIMIT=3 ZSXQ_AUDIO_PARALLEL=1 PYTHONPATH=/Users/loyuruan/.hermes /Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/run_zsxq_notebooklm_ingest.py --mode convert --limit 3 --pretty >> "$DETAIL_LOG" 2>&1; ZSXQ_DISABLE_MLX_WHISPER=1 PYTHONPATH=/Users/loyuruan/.hermes /Users/loyuruan/.hermes/skills/SupremeFormless/venv/bin/python /Users/loyuruan/.hermes/skills/SupremeFormless/scripts/crawling/run_zsxq_notebooklm_ingest.py --mode ingest --limit 10 --pretty >> "$DETAIL_LOG" 2>&1'
HERMES_CRON_COMMAND
chmod +x "$cmd_file"


# ── Runner function for cron_guard retry ──────────────────────────────────
_run_pipeline() {
  nice -n 10 /bin/bash "$cmd_file" >>"$run_log" 2>&1
}
start=$SECONDS
cron_guard::run_with_sigkill_retry "$run_log" "$JOB_ID" _run_pipeline
rc=$CRON_GUARD_FINAL_RC
elapsed=$((SECONDS - start))


if [ "$rc" -eq 0 ]; then
  # success: stdout 留空, scheduler 按"无输出"规则静默; 本地日志 $run_log 完整保留
  exit 0
fi

echo "【ERROR】${JOB_ID} (${JOB_NAME}) failed, exit=$rc, log=$run_log"
if [ -s "$run_log" ]; then
  tail -20 "$run_log"
fi
exit "$rc"
