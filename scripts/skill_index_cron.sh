#!/usr/bin/env bash
# skill_index_cron.sh — Hermes Skill Index 周报 wrapper
# 供 cron job 调用，判断累计运行次数决定 dry-run 还是 --apply
set -euo pipefail

HOME="${HOME:-$(cd ~ && pwd)}"
SKILLS_DIR="$HOME/.hermes/skills"
REPORT_DIR="$HOME/.hermes/reports/skill-index"
STATE_FILE="$REPORT_DIR/state.json"
DISABLED_DIR="$SKILLS_DIR/.disabled"
COLLECTOR="$HOME/.hermes/scripts/skill_index_collector.py"
DIFF_FILE="$REPORT_DIR/diff-latest.md"

# ---- 1. 判断 run_count，决定运行模式 ----
# state.json 中 last_run 的更新次数 = collector 已执行的次数
# 简化判断：读取 state.json 里的 skills 数量，如果不存在或为空则视为第 0 次
# 更精确做法：利用 collector 自身的 state 记录
# 由于 collector 每次 run 都会更新 state.json，我们检查 last_run 是否存在
APPLY_FLAG=""
if [ -f "$STATE_FILE" ]; then
    # 提取 state.json 中 run_count（如果有的话，否则用 heuristic）
    # collector v1 不记录 run_count，所以用 heuristic：看是否有 >= 3 个 skill 的 consecutive_unused >= 3
    # 但更简单的做法：直接检查 last_run 存在次数
    # 由于 cron 是 weekly，state.json 会在每次运行后更新
    # 我们用一个简单的 run_count 文件来追踪
    :
fi

# 使用独立的 run_count 追踪文件
RUN_COUNT_FILE="$REPORT_DIR/.cron_run_count"
run_count=0
if [ -f "$RUN_COUNT_FILE" ]; then
    run_count=$(cat "$RUN_COUNT_FILE" 2>/dev/null || echo 0)
fi

echo "[skill-index] Run #$((run_count + 1)) at $(date -u +%Y-%m-%dT%H:%M:%S+00:00)"

if [ "$run_count" -ge 3 ]; then
    APPLY_FLAG="--apply"
    echo "[skill-index] Mode: APPLY (run_count=$run_count >= 3)"
else
    APPLY_FLAG=""
    echo "[skill-index] Mode: DRY-RUN (run_count=$run_count < 3)"
fi

# ---- 2. 执行 collector ----
echo "[skill-index] Running collector..."
python3 "$COLLECTOR" $APPLY_FLAG

# ---- 3. 更新 run_count ----
echo $((run_count + 1)) > "$RUN_COUNT_FILE"

# ---- 4. 读取 diff-latest.md 作为输出 ----
if [ -f "$DIFF_FILE" ]; then
    echo ""
    echo "========== DIFF REPORT =========="
    cat "$DIFF_FILE"
    echo "================================="
else
    echo "[skill-index] No diff report generated (first run)"
fi

echo "[skill-index] Done. Run #$((run_count + 1)) completed."
