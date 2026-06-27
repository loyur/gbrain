#!/usr/bin/env bash
# skill_index_cron.sh — Hermes Skill Index 周报 wrapper
# 供 cron job 调用，判断累计运行次数决定 dry-run 还是 --apply
set -euo pipefail

HOME="${HOME:-$(cd ~ && pwd)}"
SKILLS_DIR="$HOME/.hermes/skills"
# 支持环境变量覆盖报告目录 (便于测试/多 profile)
REPORT_DIR="${SKILL_INDEX_REPORT_DIR:-$HOME/.hermes/reports/skill-index}"
STATE_FILE="$REPORT_DIR/state.json"
DISABLED_DIR="$SKILLS_DIR/.disabled"
COLLECTOR="$HOME/.hermes/scripts/skill_index_collector.py"
DIFF_FILE="$REPORT_DIR/diff-latest.md"

# ---- 0. 自检: collector 必须存在, 否则早失败 (避免 cron 静默吞错) ----
if [ ! -f "$COLLECTOR" ]; then
    echo "[skill-index] FATAL: collector not found at $COLLECTOR" >&2
    exit 1
fi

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
python3 "$COLLECTOR" --report-dir "$REPORT_DIR" $APPLY_FLAG

# ---- 3. 更新 run_count ----
echo $((run_count + 1)) > "$RUN_COUNT_FILE"

# Feishu markdown 预检适配器路径
PREFLIGHT="$HOME/.hermes/scripts/delivery/feishu_md_preflight.py"

# ---- 4. 读取 diff-latest.md 作为输出 (含 markdown 格式化 + Feishu payload preflight) ----
if [ -f "$DIFF_FILE" ]; then
    echo ""
    echo "========== DIFF REPORT =========="
    # 使用临时文件: 先输出到文件再通过 preflight 输出
    DIFF_TMP=$(mktemp /tmp/skill-index-diff.XXXXXX 2>/dev/null || mktemp /tmp/skill-index-diff.XXXXXXXX)
    python3 -c "
import sys, re
path = sys.argv[1]
with open(path, 'r', encoding='utf-8') as f:
    content = f.read()

# 1) 确保末尾换行
if not content.endswith('\n'):
    content += '\n'

# 2) 修复分隔符粘接到上一行: 若行末没有换行符而紧接 === 分隔符, 拆开
#    (collector 写 diff 时 join(lines) 不追加末尾换行,
#     导致 cat + echo \"====\" 在 shell 层粘成一行的兼容修复)
lines = content.splitlines(keepends=True)
fixed = []
for i, line in enumerate(lines):
    prev_newline = line.endswith('\n')
    stripped = line.rstrip('\n')
    # 如果本行是分隔符行 (=== 开头) 且上一行不是空行, 在前面插入空行
    if re.match(r'^={3,}', stripped) and fixed and fixed[-1].strip() != '':
        # 检查上一行末尾是否已有换行 (正常情况都应该有)
        fixed.append('\n')
    fixed.append(line)

out = ''.join(fixed)
sys.stdout.write(out)
" "$DIFF_FILE" > "$DIFF_TMP"
    # 预检适配器存在时通过它做 Feishu field validation preflight, 否则直接输出
    if [ -f "$PREFLIGHT" ]; then
        python3 "$PREFLIGHT" "$DIFF_TMP"
    else
        cat "$DIFF_TMP"
    fi
    rm -f "$DIFF_TMP"
    echo ""
    echo "================================="
else
    echo "[skill-index] No diff report generated (first run)"
fi

# ---- 5. cleanup 候选摘要 (人工审查用, 不执行任何文件操作) ----
LATEST_JSON="$REPORT_DIR/latest.json"
if [ -f "$LATEST_JSON" ]; then
    n_cleanup=$(python3 -c "
import json
try:
    r = json.load(open('$LATEST_JSON'))
    print(len(r.get('actions', {}).get('proposed_cleanup', [])))
except Exception:
    print(0)
" 2>/dev/null || echo 0)
    if [ "$n_cleanup" -gt 0 ]; then
        echo ""
        echo "========== 🗑️ CLEANUP CANDIDATES ($n_cleanup, 只标记不执行) =========="
        python3 -c "
import json
r = json.load(open('$LATEST_JSON'))
for s in r['skills']:
    if s.get('classification') == 'cleanup':
        print('  - %-32s q=%-3d path=%s' % (s['name'], s['quality_score'], s['path']))
"
        echo "==================================================================="
    fi
fi

echo "[skill-index] Done. Run #$((run_count + 1)) completed."
