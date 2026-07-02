#!/usr/bin/env bash
# skill_index_cron.sh — Hermes Skill Index 周报 wrapper
# 成功静默，出错报告模式
set -euo pipefail

HOME="${HOME:-$(cd ~ && pwd)}"
SKILLS_DIR="$HOME/.hermes/skills"
REPORT_DIR="${SKILL_INDEX_REPORT_DIR:-$HOME/.hermes/reports/skill-index}"
STATE_FILE="$REPORT_DIR/state.json"
DISABLED_DIR="$SKILLS_DIR/.disabled"
COLLECTOR="$HOME/.hermes/scripts/skill_index_collector.py"
DIFF_FILE="$REPORT_DIR/diff-latest.md"
LOG_DIR="/tmp/cron_logs"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/skill-index-weekly_${stamp}.log"

# ---- 自检 ----
if [ ! -f "$COLLECTOR" ]; then
    echo "【ERROR】skill-index: collector not found at $COLLECTOR"
    exit 1
fi

# ---- 判断 run_count ----
RUN_COUNT_FILE="$REPORT_DIR/.cron_run_count"
run_count=0
if [ -f "$RUN_COUNT_FILE" ]; then
    run_count=$(cat "$RUN_COUNT_FILE" 2>/dev/null || echo 0)
fi

APPLY_FLAG=""
if [ "$run_count" -ge 3 ]; then
    APPLY_FLAG="--apply"
fi

# ---- 执行 collector ----
python3 "$COLLECTOR" --report-dir "$REPORT_DIR" $APPLY_FLAG >"$run_log" 2>&1
collector_rc=$?

# ---- 更新 run_count ----
echo $((run_count + 1)) > "$RUN_COUNT_FILE"

if [ "$collector_rc" -ne 0 ]; then
    echo "【ERROR】skill-index: collector failed, exit=$collector_rc, log=$run_log"
    tail -20 "$run_log"
    exit "$collector_rc"
fi

# ---- diff-latest 报告（有更新时才输出）----
if [ -f "$DIFF_FILE" ]; then
    diff_size=$(wc -c < "$DIFF_FILE" 2>/dev/null || echo 0)
    if [ "$diff_size" -gt 50 ]; then
        # 有实质更新时输出，但 frontmatter 风格
        echo "【RESULT】skill-index: Run #$((run_count + 1)) — 有技能变更"
        cat "$DIFF_FILE"
    fi
fi

exit 0
