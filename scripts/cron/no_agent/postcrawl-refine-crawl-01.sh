#!/usr/bin/env bash
set -uo pipefail
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
LOG_DIR="$HERMES_HOME/logs/cron/no_agent"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"

# ── Phase 1: 爬虫预处理兜底（合并自 job 983573625640, 原 03:40） ──────────
# LLM 驱动的 news_data 批量预处理（GLM-5-turbo, 最多 200 条, 30min timeout）
# 非致命：失败仅记录日志，不阻断后续提炼
preprocess_log="$LOG_DIR/preprocess-batch_${stamp}.log"
PREPROCESS_SCRIPT="$HERMES_HOME/skills/SupremeFormless/scripts/crawling/run_preprocess_batch.sh"

if [[ -x "$PREPROCESS_SCRIPT" ]]; then
  echo "=== preprocess_batch $(date) ===" > "$preprocess_log"
  timeout 1800 "$PREPROCESS_SCRIPT" --max-items 200 >> "$preprocess_log" 2>&1 || true
  preprocess_rc=$?
  if [ "$preprocess_rc" -ne 0 ]; then
    echo "【WARN】preprocess_batch 非致命失败 (exit=$preprocess_rc), log=$preprocess_log"
    tail -n 20 "$preprocess_log" 2>/dev/null
  fi
else
  echo "【WARN】preprocess script not found: $PREPROCESS_SCRIPT, skipping"
fi

# ── Phase 2: 午夜提炼（原 postcrawl-refine-crawl-01, 03:50） ─────────────
run_log="$LOG_DIR/postcrawl-refine-01_${stamp}.log"

start=$SECONDS
cd "$HERMES_HOME"
"$HERMES_HOME/venvs/no-agent-runtime/bin/python" \
  scripts/rainevo.py compile refine \
  --window crawl-01-midnight \
  > "$run_log" 2>&1
rc=$?
elapsed=$((SECONDS - start))

if [ "$rc" -eq 0 ]; then
  # success: stdout 留空, scheduler 按"无输出"规则静默; 本地日志 $run_log 完整保留
  exit 0
fi

echo "job_name=postcrawl-refine-crawl-01"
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
