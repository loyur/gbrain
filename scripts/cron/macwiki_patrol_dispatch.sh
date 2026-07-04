#!/bin/bash
# macwiki_patrol_dispatch.sh — 每日 macwiki 巡检派工脚本
# 由 cron 调度，早晚各一次 (09:00 / 21:00)
# 派玄武（xuanwu profile）执行巡检并输出报告
#
# 成功静默策略：
# - 脚本本身不输出（hermes chat 的输出直接作为 cron 的 stdout）
# - 玄武报告一切正常时输出"一切正常 ✅"（轻量证明）
# - 玄武发现异常时输出完整报告（cron 自动投递）

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
HERMES_HOME="$HOME/.hermes"
BRIEF_FILE="/tmp/macwiki_patrol_brief_for_xuanwu.md"

# 确保 brief 文件存在
if [ ! -f "$BRIEF_FILE" ]; then
    echo "[ERROR] Brief not found: $BRIEF_FILE"
    exit 1
fi

# 源 .env 确保 API key 可用
if [ -f "$HERMES_HOME/.env" ]; then
    set -a
    source "$HERMES_HOME/.env"
    set +a
fi

# 派玄武执行巡检
# 使用 --yolo 跳过确认
cd "$HERMES_HOME"
exec hermes --profile xuanwu chat -q "$(cat "$BRIEF_FILE")" --yolo
