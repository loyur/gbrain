#!/usr/bin/env bash
# SupremeFormless - 盈亏归因报告生成脚本
# 调用 Python 模块，生成当日持仓归因报告（已了结盈亏 + 待回补 carry）
#
# 用法：
#   bash run_pnl_attribution.sh                        # 默认当天，无特殊参数
#   bash run_pnl_attribution.sh 2026-04-05             # 指定日期
#   bash run_pnl_attribution.sh --date 2026-04-05      # 显式日期参数
#   bash run_pnl_attribution.sh --print-report         # 只打印报告到 stdout
#   bash run_pnl_attribution.sh --print-report --quiet-status  # 静默模式，只打印报告

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
WORKSPACE_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"

# 默认值
PRINT_REPORT=false
QUIET_STATUS=false
TARGET_DATE=""

# 解析参数
while [[ $# -gt 0 ]]; do
    case "$1" in
        --print-report)
            PRINT_REPORT=true
            shift
            ;;
        --quiet-status)
            QUIET_STATUS=true
            shift
            ;;
        --date)
            TARGET_DATE="$2"
            shift 2
            ;;
        --)
            shift
            break
            ;;
        *)
            # 第一个非选项参数视为日期
            if [[ -z "$TARGET_DATE" ]]; then
                TARGET_DATE="$1"
            fi
            shift
            ;;
    esac
done

# 如果未指定日期，使用当天
if [[ -z "$TARGET_DATE" ]]; then
    TARGET_DATE="$(date +%Y-%m-%d)"
fi

cd "$WORKSPACE_ROOT"

# 使用 shared Python venv 的 Python
PYTHON_BIN="/Users/loyuruan/.hermes/workspace/skills/SupremeFormless/venv/bin/python"

# 构建 Python 参数
PYTHON_ARGS=("$TARGET_DATE")
if $PRINT_REPORT; then
    PYTHON_ARGS+=("--print-report")
fi
if $QUIET_STATUS; then
    PYTHON_ARGS+=("--quiet-status")
fi

exec "$PYTHON_BIN" "$SCRIPT_DIR/_run_pnl_attribution.py" "${PYTHON_ARGS[@]}"
