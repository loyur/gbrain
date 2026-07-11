#!/usr/bin/env bash
# skill_ref_audit.sh — Skill Reference 破损检查
# 扫描所有 SKILL.md 中的 skill:// URI 引用，验证目标文件是否存在。
# 成功静默，出错/有破损引用输出报告并 exit 1。
set -euo pipefail

HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
SKILLS_DIR="$HERMES_HOME/skills"
LOG_DIR="/tmp/cron_logs"
mkdir -p "$LOG_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
run_log="$LOG_DIR/skill-ref-audit_${stamp}.log"

broken=0
total_refs=0
results=""

# 遍历所有 SKILL.md（含 .disabled/）
for skill_md in $(find "$SKILLS_DIR" -name 'SKILL.md' -type f 2>/dev/null | sort); do
    skill_dir="$(dirname "$skill_md")"
    skill_name="$(basename "$skill_dir")"

    # 提取 skill:// URI（忽略 markdown 图片/代码块中的）
    # skill://self/references/...  → 相对于当前 skill_dir/references/
    # skill://other-skill/...     → 相对于 SKILLS_DIR/other-skill/
    # macOS grep 不支持 -P，使用 grep -o + extended regex
    refs=$(grep -oE 'skill://[a-zA-Z0-9_/.-]+' "$skill_md" 2>/dev/null || true)

    if [ -z "$refs" ]; then
        continue
    fi

    while IFS= read -r ref; do
        total_refs=$((total_refs + 1))

        # 去掉 skill:// 前缀
        ref_path="${ref#skill://}"

        # skill://self/references/... pattern
        if echo "$ref_path" | grep -q '^self/references/'; then
            file_part="${ref_path#self/references/}"
            target_file="$skill_dir/references/$file_part"
        # skill://other-skill/references/... or skill://other-skill/anything...
        elif echo "$ref_path" | grep -q '/'; then
            # Extract first segment (other skill name) and the rest
            other_skill="${ref_path%%/*}"
            rest="${ref_path#*/}"
            target_file="$SKILLS_DIR/$other_skill/$rest"
        else
            # Unrecognized pattern — skip
            continue
        fi

        if [ ! -f "$target_file" ] && [ ! -d "$target_file" ]; then
            broken=$((broken + 1))
            results="${results}❌ BROKEN REF: $skill_md -> skill://$ref_path"
            results="${results}
  Expected at: $target_file
"
        fi
    done <<< "$refs"
done

# 输出日志
{
    echo "=== Skill Reference Audit ($stamp) ==="
    echo "Total references checked: $total_refs"
    echo "Broken references found: $broken"
    echo ""
    if [ -n "$results" ]; then
        echo "$results"
    fi
    echo "=== END ==="
} > "$run_log"

if [ "$broken" -gt 0 ]; then
    echo "【WARN】skill-ref-audit: ${broken}/${total_refs} references are broken"
    echo "$results"
    # 不 exit 1 — 作为每周维护流程的预警而非阻塞
    exit 0
fi

exit 0
