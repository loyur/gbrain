#!/usr/bin/env bash
# preflight_per_round_check.sh
# 派工前 preflight 检查：验证当前 Brief 是否包含「本轮假设」和「本轮不碰」字段
#
# 用法:
#   bash scripts/preflight_per_round_check.sh [--brief <brief-file>]
#   bash scripts/preflight_per_round_check.sh --stdin   # 从 stdin 读取
#
# 如果不指定 --brief 且不传 --stdin，默认从 /tmp/qingshe_brief.md 读取
#
# 返回:
#   0 = PASS（两个字段都存在）
#   1 = FAIL（缺失至少一个字段）
#
# 被 auto-evolution dispatcher / 大象派工前调用，确保每轮有明确的主假设和边界。

set -euo pipefail

BRIEF_SOURCE=""
FROM_STDIN=false

while [[ $# -gt 0 ]]; do
    case "$1" in
        --brief)
            if [[ $# -lt 2 ]]; then
                echo "preflight FAIL: --brief 需要文件路径参数" >&2
                exit 1
            fi
            BRIEF_SOURCE="$2"
            shift 2
            ;;
        --stdin)
            FROM_STDIN=true
            shift
            ;;
        -h|--help)
            echo "用法: bash scripts/preflight_per_round_check.sh [--brief <brief-file> | --stdin]"
            echo ""
            echo "检查当前 Brief 是否包含必需字段:"
            echo "  - 「本轮假设」(当前轮的任务假设)"
            echo "  - 「本轮不碰」(本轮被排除的范围)"
            echo ""
            echo "示例:"
            echo "  bash scripts/preflight_per_round_check.sh"
            echo "  bash scripts/preflight_per_round_check.sh --brief /tmp/my_brief.md"
            echo "  cat /tmp/brief.md | bash scripts/preflight_per_round_check.sh --stdin"
            exit 0
            ;;
        *)
            echo "preflight FAIL: 未知参数: $1" >&2
            echo "用法: bash scripts/preflight_per_round_check.sh [--brief <brief-file> | --stdin]" >&2
            exit 1
            ;;
    esac
done

# === 读取 Brief 内容 ===
BRIEF_CONTENT=""

if [[ "$FROM_STDIN" == true ]]; then
    # 从 stdin 读取
    BRIEF_CONTENT="$(cat)"
elif [[ -n "$BRIEF_SOURCE" ]]; then
    # 从指定文件读取
    if [[ ! -f "$BRIEF_SOURCE" ]]; then
        echo "preflight FAIL: 文件不存在: $BRIEF_SOURCE" >&2
        exit 1
    fi
    BRIEF_CONTENT="$(cat "$BRIEF_SOURCE")"
else
    # 使用默认路径
    DEFAULT_BRIEF="/tmp/qingshe_brief.md"
    if [[ -f "$DEFAULT_BRIEF" ]]; then
        BRIEF_CONTENT="$(cat "$DEFAULT_BRIEF")"
    else
        # 尝试当前工作目录下的 brief.md
        if [[ -f "./brief.md" ]]; then
            BRIEF_CONTENT="$(cat "./brief.md")"
        else
            echo "preflight FAIL: 未找到 Brief 文件。请用 --brief 指定或写入 /tmp/qingshe_brief.md" >&2
            exit 1
        fi
    fi
fi

# === 检查「本轮假设」字段 ===
HAS_HYPOTHESIS=false
HAS_EXCLUDE=false

# 匹配以下格式（大小写不敏感，可含中文/英文字符，可带冒号或空格）
#   ## 本轮假设
#   ## 本轮假设：
#   ## 本轮 hypothesis
#   #### 本轮假设（XXX）
#   本轮假设:
#   本轮假设：
if echo "$BRIEF_CONTENT" | grep -qiE '(^|\n)#{1,6}\s*本轮假设|本轮假设[：:]|本轮 hypothesis'; then
    HAS_HYPOTHESIS=true
fi

# 匹配「本轮不碰」字段
#   ## 本轮不碰
#   ## 本轮不碰：
#   #### 本轮不碰（XXX）
#   本轮不碰:
#   本轮不碰：
if echo "$BRIEF_CONTENT" | grep -qiE '(^|\n)#{1,6}\s*本轮不碰|本轮不碰[：:]|本轮 exclude|本轮 out.of.scope'; then
    HAS_EXCLUDE=true
fi

# === 输出结果 ===
PASS=true
REASONS=""

if [[ "$HAS_HYPOTHESIS" == false ]]; then
    PASS=false
    REASONS="${REASONS}缺失「本轮假设」字段；"
fi

if [[ "$HAS_EXCLUDE" == false ]]; then
    PASS=false
    REASONS="${REASONS}缺失「本轮不碰」字段；"
fi

if [[ "$PASS" == true ]]; then
    echo "preflight PASS: Brief 包含本轮假设 + 本轮不碰"
    exit 0
else
    echo "preflight FAIL: ${REASONS}" >&2
    echo "每轮 Brief 必须显式写明以下字段：" >&2
    echo "  - 「本轮假设」— 本轮主假设是什么" >&2
    echo "  - 「本轮不碰」— 本轮不做什么、不改什么" >&2
    echo "" >&2
    echo "参考格式：" >&2
    echo "  ## 本轮假设" >&2
    echo "  <假设内容>" >&2
    echo "" >&2
    echo "  ## 本轮不碰" >&2
    echo "  <排除范围>" >&2
    exit 1
fi
