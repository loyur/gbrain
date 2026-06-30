#!/usr/bin/env bash
set -uo pipefail

JOB_ID='68938899-964a-4275-83df-4c60337ad090'
JOB_NAME='rainevo-gbrain-dream-fallback'
COMMAND_SHA256='d224abb9c4f151ac08bd70c8aef3855963fc78db0c77554bdfc02eeb55cbb689'
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"

stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/68938899-964a-4275-83df-4c60337ad090_${stamp}.log"
cmd_file="$(mktemp "${TMPDIR:-/tmp}/hermes-cron-68938899-964a-4275-83df-4c60337ad090.XXXXXX")"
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
# ── Dream cycle ──────────────────────────────────────────────
# dream 做 sync + embed + extract(增量) + backlinks + orphans
# 注意：dream 的 extract phase 只接收上游 sync 的 changedSlugs。
# 当 sync 无变化（典型场景）时，extract _at IS NULL 的历史 backlog
# 会被跳过，详见 gbrain/src/core/cycle.ts。
# 因此需在 dream 后补一次 bounded stale sweep（下方步骤）。
#
# ── Extract --stale ──────────────────────────────────────────
# gbrain extract --stale 是 DB-source 的补偿提取，扫瞄所有
# links_extracted_at IS NULL 的页面。batch 25，预算 10 分钟（600s
# 环境变量）。不会影响 dream 的正常循环。
#
# ── 分工说明 ─────────────────────────────────────────────────
# - fallback cron (本脚本): dream + extract --stale（本次修改）
# - autopilot: sync + global maintenance（未改）
# - 独立 extract cron: 未新增（短期依赖 fallback cron 的追加步骤）
# ──────────────────────────────────────────────────────────────
/bin/zsh -lc 'set -euo pipefail; /Users/loyuruan/.hermes/skills/rainevo/scripts/bin/gbrain dream --source default && GBRAIN_EXTRACT_TIME_BUDGET_MS=600000 /Users/loyuruan/.hermes/skills/rainevo/scripts/bin/gbrain extract --stale --json && echo HERMES_CRON_OK rainevo-gbrain-dream-fallback'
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